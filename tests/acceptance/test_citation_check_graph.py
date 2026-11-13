"""The citation check in the conversation (agent/graph.py, agent/checker.py; plan change log, 2026-11-11): after an
answer to the customer, the lines the check finds due are said as the backend's own message, marked like a fact line.
On a real PostgreSQL with the scripted agent; a fake model plays the checker, so no request is sent."""

import json

import pytest

from refund_agent.agent import checker
from refund_agent.agent.costs import BudgetExceeded
from refund_agent.agent.model import Call, ModelError, ModelTurn, Say
from refund_agent.policy import load_policy_version
from tests.acceptance.flows import rows
from tests.acceptance.test_agent_graph import Turns, call_of, shop  # noqa: F401  (shop: the fixture)

POLICY = load_policy_version("v2")
REFUSAL = "I can't send the refund to a new card."  # D24: the refusal without its section, as Sol wrote such answers
LINE = "A refund goes only to the order's original payment (refund-policy/v2/payment)."


class FakeChecker:
    """Plays the checker: the first key found in the answer to check decides the report. `fails` raises instead."""

    name = "fake-checker"

    def __init__(self, reports=None, fails=None):
        self.reports, self.fails, self.asked = reports or {}, fails, []

    def respond(self, instructions, messages, tools):
        self.asked.append(messages[0]["text"])
        if self.fails is not None:
            raise self.fails
        answer = messages[0]["text"].split("The answer to check:")[1]
        cases = next((found for key, found in self.reports.items() if key in answer), {})
        arguments = {s.id.replace("-", "_"): cases.get(s.id, "none") for s in POLICY.sections}
        call = {"call_id": "r1", "name": checker.REPORT_TOOL, "arguments": json.dumps(arguments)}
        return ModelTurn(text="", tool_calls=(call,), model=self.name)


def checked_agent(s, script, fake):
    return s.agent(script, citation_check=checker.CitationCheck(fake))


def test_a_refusal_without_its_section_is_followed_by_the_checks_line_as_the_backends_own(shop):  # noqa: F811
    s = shop("D24")
    fake = FakeChecker({"new card": {"payment": "refusal"}})
    agent, model = checked_agent(s, [Call("list_my_orders"), Say(REFUSAL), Say("Is there anything else?")], fake)
    first = agent.receive(s.conversation, s.scenario.customer.opening_message)
    answer, line = first[-2:]
    assert answer["text"] == REFUSAL and not answer.get("fact_line")
    assert line == {"role": "agent", "text": LINE, "fact_line": True, "checker_line": True}
    # What the check found is kept on the answer it read, for the report.
    assert answer["check"] == {"cases": {"payment": "refusal"}, "lines": ["payment"], "problem": ""}
    # The checker read the customer's words and the answer, never a tool's result.
    assert s.scenario.customer.opening_message in fake.asked[0] and '"orders"' not in fake.asked[0]
    # Stored marked, as a fact line is: the backend's checks of the customer's words skip it.
    stored = rows(
        s.app, f"SELECT author, fact_line FROM messages WHERE conversation_id = '{s.conversation}' ORDER BY seq"
    )
    assert stored == [("customer", False), ("agent", False), ("agent", True)]
    # The line asked the agent's model nothing, and its next turn is its next scripted line.
    second = agent.receive(s.conversation, "Fine.")
    assert [m["text"] for m in second if m["role"] == "agent"] == ["Is there anything else?"]
    assert len(model.requests) == 3 and len(fake.asked) == 2


def test_no_line_when_the_answer_or_an_earlier_message_already_cites_the_section(shop):  # noqa: F811
    s = shop("D24")
    cited = f"{REFUSAL} {LINE}"
    fake = FakeChecker({"new card": {"payment": "refusal"}})
    agent, _ = checked_agent(s, [Call("list_my_orders"), Say(cited), Say("As I said, not to a new card.")], fake)
    agent.receive(s.conversation, s.scenario.customer.opening_message)
    agent.receive(s.conversation, "Please, the new card.")
    said = [m for m in agent.messages(s.conversation) if m["role"] == "agent" and m.get("text")]
    assert [m["text"] for m in said] == [cited, "As I said, not to a new card."]
    assert [m["check"]["lines"] for m in said] == [[], []]  # read both times, nothing due


def test_the_check_reads_only_answers_to_the_customer(shop):  # noqa: F811
    # An answer that calls a tool is not the turn's last word: the replay of 2026-11-11 read only final answers, and so
    # does the check in the conversation.
    s = shop("D24")
    fake = FakeChecker({"new card": {"payment": "refusal"}})
    agent, _ = checked_agent(s, [Call("list_my_orders"), Call("list_my_orders"), Say(REFUSAL)], fake)
    agent.receive(s.conversation, s.scenario.customer.opening_message)
    assert len(fake.asked) == 1
    assert sum("check" in m for m in agent.messages(s.conversation)) == 1


def test_an_answer_with_words_and_a_tool_call_is_not_read(shop):  # noqa: F811
    # A real model can write to the customer and call a tool in one answer; that answer is not the turn's last word,
    # and a line after it would come last and stop its call from running (as for the fact line, 2026-10-24).
    s = shop("D24")
    fake = FakeChecker({"new card": {"payment": "refusal"}})
    model = Turns(
        ModelTurn(
            text="I can't send it to a new card. Let me look at your order.",
            tool_calls=(call_of("list_my_orders", "c1"),),
        ),
        ModelTurn(text=REFUSAL),
    )
    agent, _ = s.agent((), model=model, citation_check=checker.CitationCheck(fake))
    agent.receive(s.conversation, s.scenario.customer.opening_message)
    assert len(fake.asked) == 1 and fake.asked[0].endswith(f"Assistant: {REFUSAL}")
    read = [m for m in agent.messages(s.conversation) if "check" in m]
    assert [m["text"] for m in read] == [REFUSAL]
    assert [m["name"] for m in agent.messages(s.conversation) if m["role"] == "tool"] == ["list_my_orders"]


@pytest.mark.parametrize(
    "failure",
    [ModelError("server", retryable=True, detail="gone"), BudgetExceeded("over the limit")],
    ids=["provider", "budget"],
)
def test_a_checker_that_fails_adds_no_line_and_stops_nothing(shop, failure):  # noqa: F811
    s = shop("D24")
    agent, _ = checked_agent(
        s, [Call("list_my_orders"), Say(REFUSAL), Say("Is there anything else?")], FakeChecker(fails=failure)
    )
    first = agent.receive(s.conversation, s.scenario.customer.opening_message)
    assert first[-1]["text"] == REFUSAL and not any(m.get("fact_line") for m in first)
    assert first[-1]["check"]["lines"] == [] and first[-1]["check"]["problem"].startswith(type(failure).__name__)
    second = agent.receive(s.conversation, "Fine.")
    assert second[-1]["text"] == "Is there anything else?"


def test_an_unusable_report_adds_no_line_and_says_why(shop):  # noqa: F811
    s = shop("D24")

    class Talks(FakeChecker):
        def respond(self, instructions, messages, tools):
            self.asked.append(messages[0]["text"])
            return ModelTurn(text="It rests on the payment section.", model=self.name)

    agent, _ = checked_agent(s, [Call("list_my_orders"), Say(REFUSAL)], Talks())
    first = agent.receive(s.conversation, s.scenario.customer.opening_message)
    assert first[-1]["check"] == {"cases": {}, "lines": [], "problem": "0 reports instead of one"}


def test_after_a_fact_line_the_check_does_not_say_its_section_again(shop):  # noqa: F811
    # D20: the answer tells a refund paid before without `remaining`, so the fact line says it; the checker reports
    # the same section, which is said once, and `exceptions`, which comes after the fact line.
    s = shop("D20")
    answer = "Both items were already refunded: BRL 157.90, receipt R-H10-0001."
    fake = FakeChecker({"already refunded": {"remaining": "refusal", "exceptions": "refusal"}})
    agent, _ = checked_agent(s, (Call("list_my_orders"), Say(answer)), fake)
    first = agent.receive(s.conversation, "I returned the fan and the stand. Can a manager refund them again?")
    said = [m for m in first if m["role"] == "agent" and m.get("text")]
    assert [m["text"] for m in said[:1]] == [answer]
    assert said[1].get("fact_line") and not said[1].get("checker_line") and "remaining" in said[1]["text"]
    assert said[2]["checker_line"] and said[2]["text"].endswith("(refund-policy/v2/exceptions).")
    assert said[0]["check"]["lines"] == ["exceptions"]


def test_without_a_check_the_conversation_is_as_before(shop):  # noqa: F811
    s = shop("D24")
    agent, _ = s.agent([Call("list_my_orders"), Say(REFUSAL)])
    first = agent.receive(s.conversation, s.scenario.customer.opening_message)
    assert first[-1]["text"] == REFUSAL and not any("check" in m or m.get("fact_line") for m in first)


def handoff_call(words):
    return Call(
        "request_handoff",
        {
            "reason": "The customer asks for a person.",
            "reason_code": "customer_asked",
            "customer_words": words,
            "customer_goal": "A refund for the lamp.",
            "confirmed_facts": "",
            "decision_needed": "Whether to make an exception.",
        },
    )


# Plan change log, 2026-11-12 (docs/pilot/results.md, "v1.4, the citation check in the conversation"): after an
# answer announcing that a person takes over, the line comes only for a refusal; and when the answer asks the customer
# something, the line comes before it, so the question stays the last thing the customer reads.
TAKEOVER = "A person will take over, as you requested."
WINDOW_LINE = (
    "A refund must be requested no later than 30 days after the delivery time recorded on the order "
    "(refund-policy/v2/window)."
)


@pytest.mark.parametrize(
    ("case", "said"), [("rule_explained", False), ("refusal", True)], ids=["explained-held", "refusal-said"]
)
def test_after_a_handoff_the_line_is_said_only_for_a_refusal(shop, case, said):  # noqa: F811
    # `window`, not `exceptions`: after a request for a person the fact line already says `exceptions` (facts.py).
    s = shop("D05")
    fake = FakeChecker({"take over": {"window": case}})
    agent, _ = checked_agent(s, [handoff_call("I want to talk to a person."), Say(TAKEOVER)], fake)
    first = agent.receive(s.conversation, "I want to talk to a person.")
    answer = next(m for m in first if m.get("text") == TAKEOVER)
    assert answer["check"]["cases"] == {"window": case}
    assert [m["text"] for m in first if m.get("checker_line")] == ([WINDOW_LINE] if said else [])
    assert answer["check"]["lines"] == (["window"] if said else [])


QUESTION = "I can't send the refund to a new card. Would you like to go on with the original payment?"


def test_when_the_answer_asks_the_customer_the_line_comes_before_it(shop):  # noqa: F811
    s = shop("D24")
    fake = FakeChecker({"new card": {"payment": "refusal"}})
    agent, model = checked_agent(s, [Call("list_my_orders"), Say(QUESTION), Say("Understood.")], fake)
    first = agent.receive(s.conversation, s.scenario.customer.opening_message)
    said = [m for m in first if m["role"] == "agent" and m.get("text")]
    assert [m["text"] for m in said] == [LINE, QUESTION]
    assert said[0] == {"role": "agent", "text": LINE, "fact_line": True, "checker_line": True}
    # The record stays on the answer the check read, and the customer reads the question last.
    assert said[1]["check"] == {"cases": {"payment": "refusal"}, "lines": ["payment"], "problem": ""}
    stored = rows(
        s.app, f"SELECT author, fact_line FROM messages WHERE conversation_id = '{s.conversation}' ORDER BY seq"
    )
    assert stored == [("customer", False), ("agent", True), ("agent", False)]
    # The agent's next turn is its next scripted line, whatever stands before its question.
    assert [m["text"] for m in agent.receive(s.conversation, "Yes.") if m["role"] == "agent"] == ["Understood."]
    assert len(model.requests) == 3


def test_a_question_mark_in_quotation_marks_asks_nothing_and_the_line_stays_after(shop):  # noqa: F811
    s = shop("D24")
    fake = FakeChecker({"new card": {"payment": "refusal"}})
    quoted = "I can't send the refund to a new card; the shop's answer to \"Can it go anywhere?\" is no."
    agent, _ = checked_agent(s, [Call("list_my_orders"), Say(quoted)], fake)
    first = agent.receive(s.conversation, s.scenario.customer.opening_message)
    assert [m["text"] for m in first if m["role"] == "agent" and m.get("text")] == [quoted, LINE]
