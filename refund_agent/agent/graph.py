"""The conversation graph (plan section 5): LangGraph keeps the conversation, the tool results and the routing in
PostgreSQL, and grants nothing.

A run starts when something new arrives in a conversation (a customer message, or a backend event such as an
approval) and ends when the agent says something to the customer. Inside a run the graph alternates two nodes:
"agent" asks the model, and "tools" runs the calls the model made, each through call_tool with the call's own ID.
An answer that asks the customer a question ends the run even when it also calls tools: "hold" answers each of those
calls as not run, so nothing is proposed, paid or handed off before the customer replies (plan change log,
2026-10-23). Which items a proposal may name is the backend's check (refunds.units_named), not the graph's. After an
answer with no tool calls, the graph says the fact line when one is due (agent/facts.py): a refund paid before the
conversation, or an order not delivered, with the section it rests on, written from the tool results. When the agent
is given a citation check (agent/checker.py), a second model then reads the same answer, and the sections it finds
the answer resting on and no message has cited yet are said too, as a line of their own, marked like a fact line:
after the answer, or before it when the answer asks the customer something, so the question is read last; and after
a handoff only for a section the answer refuses on (plan change log, 2026-11-12).
After every node the state is checkpointed in the graph schema, so after a crash resume() continues from the last
step, and a tool call that runs again gets the same request key: no second proposal and no second refund.

The checkpoint is memory, not authority. An event saying "approved" is only text for the model; execute_refund
still checks the database. Once a person has taken over, a new customer message is recorded and the model is not
asked at all.

What the customer and the agent say is also written to the messages table, which the screens and the evaluator read,
with an ID made from its place in the conversation, so writing it again after a restart changes nothing.
"""

from __future__ import annotations

import hashlib
import json
import struct
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import asdict
from datetime import datetime
from operator import add
from typing import Annotated, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from refund_agent.agent.checker import CitationCheck
from refund_agent.agent.facts import fact_line
from refund_agent.agent.model import Instructions, ModelAdapter, load_instructions
from refund_agent.agent.tools import ToolContext, call_tool, tool_definitions
from refund_agent.policy import Policy
from refund_agent.refunds import Configuration
from refund_agent.selection import asks_customer


class State(TypedDict):
    messages: Annotated[list[dict], add]
    usage: Annotated[list[dict], add]  # one entry per model request, for cost


class AgentLoopError(Exception):
    """The agent did not answer the customer within its step limit: a failure of the system (plan section 11)."""


class AgentBusy(Exception):
    """The agent is still answering in this conversation; one run at a time per conversation, across all workers."""


def _turn_lock_key(conversation_id: str) -> int:
    """Deterministic signed 64-bit PostgreSQL advisory lock key for one conversation."""
    digest = hashlib.blake2b(f"refund_agent:turn:{conversation_id}".encode(), digest_size=8).digest()
    return struct.unpack(">q", digest)[0]


class Agent:
    def __init__(
        self,
        engine: Engine,
        policy: Policy,
        model: ModelAdapter,
        checkpointer: BaseCheckpointSaver,
        clock: Callable[[], datetime],
        *,
        instructions: Instructions | None = None,
        configuration: Configuration = "A",
        max_steps: int = 12,
        citation_check: CitationCheck | None = None,
        lock_timeout_s: float = 60.0,
    ) -> None:
        """engine: the refund_app role. configuration "C" only in the isolated evaluation harness. citation_check:
        off unless given (plan change log, 2026-11-11). lock_timeout_s: how long wait=True waits on PostgreSQL."""
        self.engine, self.policy, self.model, self.clock = engine, policy, model, clock
        self.instructions = instructions or load_instructions(policy=policy)
        self.configuration, self.max_steps = configuration, max_steps
        self.citation_check = citation_check
        self.lock_timeout_s = lock_timeout_s
        self.tools = tool_definitions()
        graph = StateGraph(State)
        graph.add_node("agent", self._agent)
        graph.add_node("tools", self._tools)
        graph.add_node("hold", self._hold)
        graph.add_edge(START, "agent")
        graph.add_conditional_edges("agent", self._route, {"tools": "tools", "hold": "hold", "end": END})
        graph.add_edge("tools", "agent")
        graph.add_edge("hold", END)
        self.graph = graph.compile(checkpointer=checkpointer)

    # Nodes

    def _agent(self, state: State) -> dict:
        """The model's answer, and after an answer with no tool calls the fact line when one is due (facts.py) and the
        citation check's line (checker.py): each its own message, marked, so routing still follows the model's answer
        and everyone sees the same words. The check's record is kept on the answer it read. The checker's cost is the
        budget's, under its own role; `usage` counts the agent's requests only."""
        turn = self.model.respond(self.instructions.text, state["messages"], self.tools)
        answer = turn.as_message()
        said = [answer]
        if answer.get("text") and not answer.get("tool_calls"):
            line = fact_line(state["messages"], answer["text"], self.policy)
            if line:
                said.append({"role": "agent", "text": line, "fact_line": True})
            if self.citation_check is not None:
                before = " ".join(m.get("text") or "" for m in state["messages"] if m.get("role") == "agent")
                text, answer["check"] = self.citation_check.after(
                    self.policy, state["messages"], answer["text"], f"{before} {line}"
                )
                if text:
                    note = {"role": "agent", "text": text, "fact_line": True, "checker_line": True}
                    # An answer that asks the customer something stays the last thing they read (plan change log,
                    # 2026-11-12: in D67 the customer answered the line that came after the question, not the question).
                    if asks_customer(answer["text"]):
                        said.insert(0, note)
                    else:
                        said.append(note)
        return {"messages": said, "usage": [{"model": turn.model, **asdict(turn.usage)}]}

    @staticmethod
    def _route(state: State) -> str:
        """A question to the customer ends the turn, even when the same answer also calls tools (plan change log,
        2026-10-23): in D33 the question went out with a call, and the agent proposed before the customer answered."""
        last = state["messages"][-1]
        if not last.get("tool_calls"):
            return "end"
        return "hold" if asks_customer(last.get("text", "")) else "tools"

    @staticmethod
    def _hold(state: State) -> dict:
        """The calls given with a question do not run: each gets an answer that says so, under its own call ID, as
        the provider requires and so the model sees why, and the turn ends without asking the model again. Routing
        follows the stored answer, so a run finished after a crash comes here again, never to the tools."""
        return {
            "messages": [
                {
                    "role": "tool",
                    "call_id": call["call_id"],
                    "name": call["name"],
                    "content": json.dumps(
                        {
                            "ok": False,
                            "not_run": "question_to_customer",
                            "explanation": "Not run: your message asks the customer a question, so your turn ended "
                            "there. Their answer comes first; call this again after it if it is still needed.",
                        }
                    ),
                }
                for call in state["messages"][-1]["tool_calls"]
            ]
        }

    def _tools(self, state: State, config: RunnableConfig) -> dict:
        ctx = self._context(config["configurable"]["thread_id"])
        results = []
        for call in state["messages"][-1]["tool_calls"]:
            result = call_tool(ctx, call["name"], call["arguments"], call["call_id"])
            results.append(
                {"role": "tool", "call_id": call["call_id"], "name": call["name"], "content": json.dumps(result)}
            )
        return {"messages": results}

    def _context(self, conversation_id: str) -> ToolContext:
        return ToolContext(
            self.engine,
            self.policy,
            self.clock,
            self._conversation(conversation_id)["customer_id"],
            conversation_id,
            self.configuration,
        )

    # Runs

    def receive(self, conversation_id: str, text_from_customer: str) -> list[dict]:
        """A customer message. Returns the messages this run added, ending with the agent's answer."""
        message = {"role": "customer", "text": text_from_customer}
        with self._turn(conversation_id, wait=False):
            if self._conversation(conversation_id)["control"] == "human_controlled":
                config = self._config(conversation_id)
                self.graph.update_state(config, {"messages": [message]}, as_node="agent")  # recorded, not answered
                self._mirror(conversation_id)
                return []
            return self._run(conversation_id, {"messages": [message]})

    def notify(
        self, conversation_id: str, event: str, notice_id: str | None = None, *, wake: bool = True
    ) -> list[dict]:
        """A backend event, such as an approval. Only text for the model: it proves nothing. It waits for a run in
        progress instead of being lost, and wakes nobody once a person has taken over. A notice with an ID is applied
        once: delivered again, after a crash between this run and the mark of its delivery, it changes nothing. If
        the run it started stopped before its end (the model failed), delivering it again finishes that run, so a
        notice is never acknowledged with its work undone (review of 2026-10-19, R1).

        wake=False adds the event to the conversation without asking the model: it is read at the customer's next
        message. A customer's cancellation is told this way (confirmation run of 2026-10-24): woken by it, with no
        customer message in front of it, the agent proposed the cancelled refund again."""
        with self._turn(conversation_id, wait=True):
            if self._conversation(conversation_id)["control"] == "human_controlled":
                return []
            config = self._config(conversation_id)
            if notice_id and any(m.get("notice_id") == notice_id for m in self.messages(conversation_id)):
                if self.graph.get_state(config).next:
                    return self._run(conversation_id, None)
                return []
            message = {"role": "event", "text": event} | ({"notice_id": notice_id} if notice_id else {})
            if not wake:
                if self.graph.get_state(config).next:
                    self._run(conversation_id, None)  # first finish a run that a crash cut short
                self.graph.update_state(config, {"messages": [message]}, as_node="agent")  # recorded, not answered
                return []
            return self._run(conversation_id, {"messages": [message]})

    def resume(self, conversation_id: str) -> list[dict]:
        """Finish a run that stopped in the middle, for example after a crash."""
        with self._turn(conversation_id, wait=True):
            return self._run(conversation_id, None)

    def messages(self, conversation_id: str) -> list[dict]:
        return self.graph.get_state(self._config(conversation_id)).values.get("messages", [])

    def usage(self, conversation_id: str) -> list[dict]:
        return self.graph.get_state(self._config(conversation_id)).values.get("usage", [])

    def _config(self, conversation_id: str) -> RunnableConfig:
        return {"configurable": {"thread_id": conversation_id}, "recursion_limit": 2 * self.max_steps + 1}

    @contextmanager
    def _turn(self, conversation_id: str, *, wait: bool) -> Iterator[None]:
        """Serialize turns per conversation across threads and worker instances using PostgreSQL advisory locks.

        The lock sits on a dedicated AUTOCOMMIT connection so no snapshot or idle transaction is held during LLM calls,
        and PostgreSQL automatically releases the lock if the worker crashes or disconnects.
        """
        key = _turn_lock_key(conversation_id)
        conn = self.engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        acquired = False
        try:
            if wait:
                timeout_ms = max(1, int(self.lock_timeout_s * 1000))
                conn.execute(text(f"SET lock_timeout = '{timeout_ms}ms'"))
                try:
                    conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": key})
                    acquired = True
                except DBAPIError as error:
                    if getattr(error.orig, "sqlstate", None) == "55P03":
                        raise AgentBusy(f"the agent is still answering in {conversation_id}") from error
                    raise
                finally:
                    with suppress(Exception):
                        conn.execute(text("RESET lock_timeout"))
            else:
                acquired = bool(conn.execute(text("SELECT pg_try_advisory_lock(:key)"), {"key": key}).scalar_one())
                if not acquired:
                    raise AgentBusy(f"the agent is still answering in {conversation_id}")
            yield
        finally:
            if acquired:
                with suppress(Exception):
                    conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
            with suppress(Exception):
                conn.close()

    def _run(self, conversation_id: str, start: dict | None) -> list[dict]:
        config = self._config(conversation_id)
        before = len(self.messages(conversation_id))
        try:
            if start is not None and self.graph.get_state(config).next:
                self._steps(conversation_id, None, config)  # first finish the run that a crash cut short
            self._steps(conversation_id, start, config)
        except GraphRecursionError as error:
            raise AgentLoopError(f"no answer to the customer within {self.max_steps} steps") from error
        finally:
            self._mirror(conversation_id)
        return self.messages(conversation_id)[before:]

    def _steps(self, conversation_id: str, start: dict | None, config: RunnableConfig) -> None:
        """Run the graph one step at a time and store what was said after each step, so a message is written before
        the tools of the same turn act, and messages and actions have one exact order (outside review of 2026-10-15).
        The state comes from the stream itself: the step's checkpoint may not be saved yet when the next step starts,
        so reading it back would store the message one step late."""
        for state in self.graph.stream(start, config, stream_mode="values"):
            self._mirror(conversation_id, state.get("messages", []))

    # The database

    def _conversation(self, conversation_id: str) -> dict:
        with self.engine.connect() as conn:
            found = (
                conn.execute(
                    text("SELECT customer_id, control FROM conversations WHERE id = :id"), {"id": conversation_id}
                )
                .mappings()
                .first()
            )
        if found is None:
            raise LookupError(f"no conversation {conversation_id}")
        return dict(found)

    def _mirror(self, conversation_id: str, messages: list[dict] | None = None) -> None:
        """Write what the customer and the agent said to the messages table, once per place in the conversation, with
        each fact line marked: the backend's checks skip it when they pair the customer's answer with the agent's
        message before it (migration 0009). `messages` is the conversation's state as the run has it; by default the
        last saved checkpoint."""
        said = self.messages(conversation_id) if messages is None else messages
        rows = [
            {
                "id": f"{conversation_id}/m{index:04d}",
                "conversation": conversation_id,
                "author": message["role"],
                "content": message["text"],
                "at": self.clock(),
                "fact_line": bool(message.get("fact_line")),
            }
            for index, message in enumerate(said)
            if message["role"] in ("customer", "agent") and message.get("text")
        ]
        if rows:
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO messages (id, conversation_id, author, content_untrusted, created_at, fact_line) "
                        "VALUES (:id, :conversation, :author, :content, :at, :fact_line) ON CONFLICT (id) DO NOTHING"
                    ),
                    rows,
                )
