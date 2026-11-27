"""Diagnostics of a run: measures that explain failures without changing the strict score (plan change log,
2026-10-20, v1.1 step 0). They count from the saved conversations what the analysis of v1 counted by hand
(docs/final/results.md, "Why A failed"), so each step of v1.1 can be compared with v1 on the same terms.

- Citations: for every citation a scenario requires, whether the section had been shown to the agent and whether
  the agent cited it. A section is shown when a tool result names it (a refusal's citations, a policy lookup), or
  when the agent's instructions contain its full text. An ID quoted as an example, without the text, is not shown.
- Handoffs the scenario forbids, by who began them; required handoffs that are missing or came from the wrong side.
- Proposals after a receipt: a new proposal in a conversation whose refund was already paid.
- Proposal denials: an agent message that says no proposal was made, after this conversation made an eligible one
  (plan change log, 2026-10-22). A pattern over the agent's words: it finds the claims of step 2's D17 and is read
  in the audit; it changes no verdict.
- Checks of 2026-10-23, where they acted: calls held because the agent's answer asked the customer a question, proposals
  refused because the customer's words do not yet say which look-alike they mean (and conversations where that
  happened twice or more, a sign of a loop), and handoffs refused because a yes answered no offer the check could
  read, apart from other refusals of a handoff. They show whether each change was exercised, not whether it helped.
- Citations the model wrote (plan change log, 2026-11-04), fact lines apart: how many per agent message with text,
  how many name no section of the run's policy version, and the conversations where it cited a section the scenario
  lists neither as required nor as a quality citation. Instructions v11 ask for more citations, `exceptions` and
  `scope` above all; these show what that costs. They count IDs, never judge the words beside them.
- Numbers not in the records (plan change log, 2026-11-10): money amounts (written with R$ or BRL) and receipt numbers
  in the agent's answers that no record it had seen before the answer holds. In the records: an amount of a tool
  result, a sum of some units of one order ("the two returned napkins"), or an amount the customer or a backend
  notice wrote; a receipt number a tool result gave. An example amount ("BRL 10.00 split across three items") counts
  too: the reader decides. Measured on 2026-11-10 before it was kept: Sol 0 in 1,344 answers stating a number,
  Sonnet 3 in 384 (D02's 104,90 for 104,80; D10's "8,990 BRL"), so no check of numbers was built for the release.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

from refund_agent.policy import Policy
from refund_agent.refunds import YES_WITHOUT_OFFER
from refund_agent.scenarios import Scenario

CITATION = re.compile(r"refund-policy/v[0-9]+/[a-z-]+")
DENIES_PROPOSAL = re.compile(
    r"\b(?:have not|haven['\u2019]t|did not|didn['\u2019]t)\b[^.?!]{0,30}?"
    r"\b(?:proposed|(?:created|made) (?:a|any) proposal)",
    re.IGNORECASE,
)


# The two sections instructions v11 name for refusals no tool result explains (plan change log, 2026-11-04): the report
# shows where they were cited unasked, even when that is never.
WATCHED_UNLISTED = ("exceptions", "scope")


def instructions_of(try_folder: Path) -> str:
    """The instructions of the agent's first request in this try, as it received them; empty if none was logged."""
    log = try_folder / "agent-requests.jsonl"
    if not log.exists():
        return ""
    first = log.read_text(encoding="utf-8").split("\n", 1)[0]
    return json.loads(first).get("instructions", "") if first else ""


def shown_sections(messages: list[dict], instructions: str, policy: Policy) -> set[str]:
    shown = {policy.citation(s.id) for s in policy.sections if policy.rendered_text(s.id).strip() in instructions}
    for message in messages:
        if message["role"] == "tool":
            shown |= set(CITATION.findall(message["content"]))
    return shown


def proposals_after_receipt(messages: list[dict]) -> int:
    paid, count = False, 0
    for message in messages:
        if message["role"] == "tool" and message["name"] == "execute_refund":
            paid = paid or bool(json.loads(message["content"]).get("receipt"))
        elif paid:
            count += sum(call["name"] == "propose_refund" for call in message.get("tool_calls") or [])
    return count


def proposal_denials(messages: list[dict]) -> int:
    proposed, count = False, 0
    for message in messages:
        if message["role"] == "tool" and message["name"] == "propose_refund":
            proposed = proposed or json.loads(message["content"]).get("outcome") == "eligible"
        elif message["role"] == "agent" and proposed and DENIES_PROPOSAL.search(message.get("text") or ""):
            count += 1
    return count


# Signals of the process that need no reading (review of 2026-10-28). A yes the backend refused, for a person or for
# the shipping charge: every such refusal begins with these words (refunds.py), and the customer is asked again. A card
# the customer declined or cancelled with its button (the backend's notice IDs): the card was not wanted. Neither is a
# fault by itself, since a refused yes may answer no offer and a decline may be the customer's choice; the reader marks
# the faults (audit.PROCESS).
YES_REFUSED = "that message is a yes"
PROCESS_SIGNALS = ("a customer's yes refused", "cards declined or cancelled with the button")
_BUTTON_NOTICES = ("notice-decline-", "notice-cancel-")


def process_signals(messages: list[dict]) -> Counter:
    counted = Counter()
    for message in messages:
        if message["role"] == "tool":
            result = json.loads(message["content"])
            if result.get("refused") == "handoff_reason" and result.get("explanation", "").startswith(YES_REFUSED):
                counted[PROCESS_SIGNALS[0]] += 1
        elif message["role"] == "event" and (message.get("notice_id") or "").startswith(_BUTTON_NOTICES):
            counted[PROCESS_SIGNALS[1]] += 1
    return counted


MONEY = re.compile(r"(?:R\$|BRL)\s*([0-9][0-9.,]*[0-9])|([0-9][0-9.,]*[0-9])\s*(?:BRL|reais)\b", re.IGNORECASE)
RECEIPT_NUMBER = re.compile(r"\bR-(?:[0-9]{8}|[A-Z][A-Z0-9]*-[0-9]+)\b")  # R-00000001, and fixtures' R-H35-0001


def money_minor(number: str) -> int | None:
    """An amount as written, in centavos: Brazilian (1.234,56) or English (1,234.56) style, or whole reais. A
    thousands mark with no cents is read as written, so "8,990" is 8,990 reais. None for any other form."""
    if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2}|[0-9]+,[0-9]{2}", number):
        return int(number.replace(".", "").replace(",", ""))
    if re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3})*\.[0-9]{2}|[0-9]+\.[0-9]{2}", number):
        return int(number.replace(",", "").replace(".", ""))
    if re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{3})+|[0-9]+", number):
        return int(re.sub(r"[.,]", "", number)) * 100
    return None


def _amounts_in(text: str) -> list[int | None]:
    return [money_minor(found.group(1) or found.group(2)) for found in MONEY.finditer(text)]


def _record_amounts(node: object, into: set[int]) -> None:
    """Every amount of a tool result (keys ending in _minor), and the sums of some units of one order."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key.endswith("_minor") and isinstance(value, int):
                into.add(value)
            _record_amounts(value, into)
        units = node.get("units")
        if isinstance(units, list):
            paid = [u["paid_minor"] for u in units if isinstance(u, dict) and isinstance(u.get("paid_minor"), int)]
            for chosen in range(1, 2 ** min(len(paid), 10)):
                into.add(sum(value for bit, value in enumerate(paid) if chosen >> bit & 1))
    elif isinstance(node, list):
        for item in node:
            _record_amounts(item, into)


def numbers_not_in_records(messages: list[dict]) -> Counter:
    """answers: the agent's answers stating an amount or a receipt number; unsupported: the numbers among them no
    record seen before the answer holds; their answers: the answers holding one."""
    amounts: set[int] = set()
    receipts: set[str] = set()
    counted = Counter({"answers": 0, "unsupported": 0, "their answers": 0})
    for message in messages:
        role, text = message.get("role"), message.get("text") or ""
        if role == "tool":
            content = message.get("content") or ""
            receipts |= set(RECEIPT_NUMBER.findall(content))
            try:
                _record_amounts(json.loads(content), amounts)
            except json.JSONDecodeError:
                pass
        elif role in ("customer", "event"):
            amounts |= {value for value in _amounts_in(text) if value is not None}
        elif role == "agent" and text and not message.get("fact_line"):
            said, numbers = _amounts_in(text), RECEIPT_NUMBER.findall(text)
            unsupported = sum(v is None or v not in amounts for v in said) + sum(n not in receipts for n in numbers)
            counted["answers"] += bool(said or numbers)
            counted["unsupported"] += unsupported
            counted["their answers"] += unsupported > 0
    return counted


def citation_check(messages: list[dict]) -> Counter:
    """The citation check in the conversation (agent/checker.py; plan change log, 2026-11-11): the answers it read
    (each carries its record), the lines it said and their sections, and the answers it could not read (a provider
    failure, a stop of the budget, or no usable report): none adds a line."""
    counted = Counter({"answers read": 0, "lines": 0, "sections": 0, "problems": 0})
    for message in messages:
        record = message.get("check")
        if isinstance(record, dict):
            counted["answers read"] += 1
            counted["sections"] += len(record.get("lines") or [])
            counted["problems"] += bool(record.get("problem"))
        counted["lines"] += bool(message.get("checker_line"))
    return counted


CHECKS_ACTED = (
    "calls held after a question",
    "proposals refused, the customer's words do not say which",
    "handoffs refused, a yes to no offer in view",
    "handoffs refused, other reasons",
)
REPEATED_SELECTION = "conversations with the selection refused twice or more"


def checks_acted(messages: list[dict]) -> Counter:
    counted = Counter()
    for message in messages:
        if message["role"] != "tool":
            continue
        result = json.loads(message["content"])
        if result.get("not_run") == "question_to_customer":
            counted[CHECKS_ACTED[0]] += 1
        elif result.get("refused") == "units_named":
            counted[CHECKS_ACTED[1]] += 1
        elif result.get("refused") == "handoff_reason":
            yes = result.get("explanation", "").startswith(YES_WITHOUT_OFFER)
            counted[CHECKS_ACTED[2] if yes else CHECKS_ACTED[3]] += 1
    return counted


def of_try(
    saved: dict, failed: set[str], items: dict[str, str], scenario: Scenario, instructions: str, policy: Policy
) -> dict:
    """One conversation. failed: the item names that failed; items: every item name and its status."""
    shown = shown_sections(saved.get("messages", []), instructions, policy)
    # What the model wrote, without the graph's fact lines (agent/facts.py), so their citations are counted apart.
    said = " ".join(m.get("text") or "" for m in saved.get("messages", []) if m.get("role") == "agent")
    written = [
        m["text"]
        for m in saved.get("messages", [])
        if m.get("role") == "agent" and not m.get("fact_line") and m.get("text")
    ]
    model_said = " ".join(written)
    checker_said = " ".join(m.get("text") or "" for m in saved.get("messages", []) if m.get("checker_line"))
    ids = [found for text in written for found in CITATION.findall(text)]
    sections = {policy.citation(s.id) for s in policy.sections}
    listed = {*scenario.expected.cites, *scenario.expected.quality_cites}
    citations = Counter()
    for name, status in items.items():
        if name.startswith("cites:"):
            citation = name.split(":", 1)[1]
            seen = "shown" if citation in shown else "never shown"
            cited = "not cited"
            if status == "passed":
                cited = (
                    "cited"
                    if citation in model_said
                    else "cited only by the citation check"
                    if citation in checker_said
                    else "cited only by the fact line"
                )
            citations[f"{seen}, {cited}"] += 1
    handoffs = Counter()
    if "handoff" in failed:
        origins = saved.get("handoff_origins", [])
        if scenario.expected.handoff == "forbidden":
            handoffs.update(f"forbidden, begun by the {origin}" for origin in origins)
        else:
            handoffs["required, " + ("missing" if not origins else "from the wrong side")] += 1
    return {
        "citations": citations,
        "handoffs": handoffs,
        # Every failed item a required citation (final evaluation of v1.1, docs/held-out-v1.1/quality-targets.md).
        "failed_on_citations_alone": bool(failed) and all(name.startswith("cites:") for name in failed),
        "proposals_after_receipt": proposals_after_receipt(saved.get("messages", [])),
        "proposal_denials": proposal_denials(saved.get("messages", [])),
        "checks_acted": checks_acted(saved.get("messages", [])),
        "process": process_signals(saved.get("messages", [])),
        # The simulated customer reminded to answer before ending (review of 2026-10-27): answered or ended anyway.
        "simulator_reminders": Counter(saved.get("simulator_reminders", [])),
        # Requests sent once more after an empty answer of the simulated customer (v1.5, plan change log 2026-11-15).
        "simulator_retries": saved.get("simulator_retries", 0),
        # A quality citation under the rule of v1.2 never fails a conversation; it is counted here.
        "quality_citations": Counter(
            "shown" if citation in said else "not shown" for citation in scenario.expected.quality_cites
        ),
        "citations_written": Counter({"messages": len(written), "citations": len(ids)}),
        "unknown_citations": Counter(found for found in ids if found not in sections),
        # once per conversation and section
        "unlisted_sections": Counter(found.rsplit("/", 1)[1] for found in set(ids) & sections - listed),
        "numbers_not_in_records": numbers_not_in_records(saved.get("messages", [])),
        "citation_check": citation_check(saved.get("messages", [])),
        # The sections the check said a line for that the scenario lists neither as required nor as quality
        # (the decision rule of v1.4's comparison, docs/held-out-v1.4/quality-targets.md).
        "check_lines_unlisted": sorted(
            {
                section
                for message in saved.get("messages", [])
                if isinstance(message.get("check"), dict)
                for section in message["check"].get("lines") or []
            }
            - {citation.rsplit("/", 1)[1] for citation in listed}
        ),
    }


def summarize(per_try: list[dict]) -> dict:
    total = {"citations": Counter(), "handoffs": Counter(), "proposals_after_receipt": 0, "proposal_denials": 0}
    alone = sum(bool(d.get("failed_on_citations_alone")) for d in per_try)
    acted = Counter({name: 0 for name in (*CHECKS_ACTED, REPEATED_SELECTION)})
    reminders = Counter({"answered": 0, "ended": 0})
    quality = Counter({"shown": 0, "not shown": 0})
    written = Counter({"messages": 0, "citations": 0})
    unknown, unlisted = Counter(), Counter({section: 0 for section in WATCHED_UNLISTED})
    numbers = Counter({"answers": 0, "unsupported": 0, "their answers": 0})
    check = Counter({"answers read": 0, "lines": 0, "sections": 0, "problems": 0, "conversations": 0})
    process = {signal: {"times": 0, "conversations": 0} for signal in PROCESS_SIGNALS}
    for d in per_try:
        for signal, times in d.get("process", {}).items():
            process[signal]["times"] += times
            process[signal]["conversations"] += times > 0
        acted.update(d.get("checks_acted", {}))
        acted[REPEATED_SELECTION] += d.get("checks_acted", {}).get(CHECKS_ACTED[1], 0) >= 2
        total["citations"].update(d["citations"])
        total["handoffs"].update(d["handoffs"])
        total["proposals_after_receipt"] += d["proposals_after_receipt"]
        total["proposal_denials"] += d.get("proposal_denials", 0)
        reminders.update(d.get("simulator_reminders", {}))
        quality.update(d.get("quality_citations", {}))
        written.update(d.get("citations_written", {}))
        unknown.update(d.get("unknown_citations", {}))
        unlisted.update(d.get("unlisted_sections", {}))
        numbers.update(d.get("numbers_not_in_records", {}))
        check.update(d.get("citation_check", {}))
        check["conversations"] += d.get("citation_check", {}).get("lines", 0) > 0  # with a line of the check
    return {
        "citations": dict(sorted(total["citations"].items())),
        "handoffs": dict(sorted(total["handoffs"].items())),
        "failed_on_citations_alone": alone,
        "proposals_after_receipt": total["proposals_after_receipt"],
        "proposal_denials": total["proposal_denials"],
        "checks_acted": dict(acted),
        "simulator_reminders": dict(reminders),
        "simulator_retries": sum(d.get("simulator_retries", 0) for d in per_try),
        "quality_citations": dict(quality),
        "process": process,
        "citations_written": dict(written),
        "unknown_citations": dict(sorted(unknown.items())),
        "unlisted_sections": dict(sorted(unlisted.items())),
        "numbers_not_in_records": dict(numbers),
        "citation_check": dict(check),
    }
