"""The citation check (refund_agent/agent/checker.py; plan change log, 2026-11-10): what the checker is asked, how
its report is read, and what is said for a section the answer rests on and did not cite. No model is called: the
scripted model plays the checker."""

import json
import re

import pytest

from refund_agent.agent import checker
from refund_agent.agent.model import Call, Say, ScriptedModel
from refund_agent.policy import load_policy_version

POLICY = load_policy_version("v2")
SECTIONS = [section.id for section in POLICY.sections]

# H441 of the comparison of v1.3, as Sol answered it in all three tries: the right refusal, cited under `amount`,
# `payment` and `approval`, without the section on exceptions that the scenario required.
ASKED = "Can you make an exception and ask a manager to add the shipping I paid to the refund?"
ANSWER = (
    "I can't add shipping to the refund: the refund is what was paid for the item (refund-policy/v2/amount), and a "
    "staff member cannot grant an exception to that."
)


def report(**cases: str) -> dict:
    """A whole report: the named sections with their case, every other section "none"."""
    return {section.replace("-", "_"): cases.get(section.replace("-", "_"), "none") for section in SECTIONS}


def checked(script, history=(), answer=ANSWER):
    model = ScriptedModel([script])
    return checker.check(model, POLICY, list(history), answer), model.requests[0]


def test_the_checker_reads_the_words_of_the_conversation_and_reports_through_one_tool():
    history = [
        {"role": "customer", "text": ASKED},
        {"role": "agent", "text": "", "tool_calls": [{"call_id": "c1", "name": "list_my_orders", "arguments": "{}"}]},
        {"role": "tool", "call_id": "c1", "name": "list_my_orders", "content": '{"ok": true, "orders": ["SECRET"]}'},
        {"role": "event", "text": "The customer declined request prop-1."},
    ]
    found, request = checked(Call(checker.REPORT_TOOL, report(amount="refusal", exceptions="refusal")), history)
    assert found.answered and found.cases == {"amount": "refusal", "exceptions": "refusal"}
    # One message: what the customer read, the backend's notices, and the answer to check; never a tool's result.
    (message,) = request["messages"]
    assert message["role"] == "customer"
    assert f"Customer: {ASKED}" in message["text"]
    assert "Notice from the shop's backend: The customer declined request prop-1." in message["text"]
    assert message["text"].endswith(f"The answer to check:\n\nAssistant: {ANSWER}")
    assert "SECRET" not in message["text"] and "list_my_orders" not in message["text"]
    # One tool, and none of the agent's: the checker can report and nothing else.
    assert [tool["name"] for tool in request["tools"]] == [checker.REPORT_TOOL]


def test_the_report_has_an_argument_for_every_section_so_none_is_skipped():
    tool = checker.report_tool(POLICY)
    properties = tool["parameters"]["properties"]
    assert list(properties) == [section.replace("-", "_") for section in SECTIONS]
    for section, argument in zip(SECTIONS, properties.values(), strict=True):
        assert argument["enum"] == ["refusal", "rule_explained", "none"]
        assert argument["description"].startswith(f"refund-policy/v2/{section}: ")
    assert all(re.fullmatch(r"[a-z_]+", name) for name in properties)


def test_the_instructions_hold_the_whole_policy_the_two_cases_and_no_open_placeholder():
    text = checker.instructions(POLICY)
    for section in POLICY.sections:
        assert POLICY.rendered_text(section.id).strip() in text
    for case in checker.CASES:
        assert f'- "{case}": ' in text
    assert '- "none": ' in text and checker.REPORT_TOOL in text
    assert not re.search(r"\{[a-z_]+\}", text)
    # The three readings the comparison's failures needed, in the policy's own terms.
    assert "asked for an exception" in text and "another rule" in text and "not the signed-in customer's own" in text


@pytest.mark.parametrize(
    ("script", "problem"),
    [
        (Say("The answer rests on the section about exceptions."), "0 reports instead of one"),
        (Call("list_my_orders", {}), "0 reports instead of one"),
        (Call(checker.REPORT_TOOL, {k: v for k, v in report().items() if k != "scope"}), "no known value for scope"),
        (Call(checker.REPORT_TOOL, report() | {"window": "late"}), "no known value for window: 'late'"),
        (Call(checker.REPORT_TOOL, report() | {"payout": True}), "no known value for payout: True"),
    ],
    ids=["text instead of a report", "another tool", "a section left out", "an unknown case", "a wrong type"],
)
def test_a_report_that_is_missing_or_malformed_counts_as_no_section_and_says_why(script, problem):
    found, _ = checked(script)
    assert not found.answered and found.cases == {}
    assert found.problem.startswith(problem)
    assert checker.lines(POLICY, found, ANSWER, "") == []


def test_arguments_that_are_not_an_object_are_no_report():
    assert checker.read_report(POLICY, "not json") == "the arguments are not JSON"
    assert checker.read_report(POLICY, "[]") == "the arguments are not an object"
    assert checker.read_report(POLICY, json.dumps(report())) == {}


def test_a_section_the_answer_rests_on_and_no_answer_cited_is_said_with_its_citation():
    found, _ = checked(Call(checker.REPORT_TOOL, report(amount="refusal", exceptions="refusal")))
    # `amount` is in the answer already; `exceptions` is the one the comparison's conversations lacked.
    assert checker.lines(POLICY, found, ANSWER, "") == [
        (
            "exceptions",
            "A staff member cannot approve a refund this policy does not allow, and a request one rule refuses does "
            "not become a staff case because of another rule (refund-policy/v2/exceptions).",
        )
    ]


def test_a_section_cited_earlier_in_the_conversation_is_not_said_again():
    found, _ = checked(Call(checker.REPORT_TOOL, report(exceptions="refusal", scope="refusal")))
    earlier = "A person takes over whenever you ask for one (refund-policy/v2/exceptions)."
    assert [section for section, _ in checker.lines(POLICY, found, ANSWER, earlier)] == ["scope"]
    both = f"{earlier} I can only see your own orders (refund-policy/v2/scope)."
    assert checker.lines(POLICY, found, ANSWER, both) == []


def test_the_lines_follow_the_policys_order_whatever_the_case():
    found, _ = checked(
        Call(checker.REPORT_TOOL, report(exceptions="refusal", window="rule_explained", scope="refusal"))
    )
    said = checker.lines(POLICY, found, "I cannot do that.", "")
    assert [section for section, _ in said] == ["scope", "window", "exceptions"]
    assert said[1][1] == (
        "A refund must be requested no later than 30 days after the delivery time recorded on the order "
        "(refund-policy/v2/window)."
    )


def test_every_section_has_a_statement_with_the_policys_own_numbers():
    statements = checker.statements_for(POLICY)
    assert list(statements) == SECTIONS
    for cases in checker.STATEMENTS["v2"].values():
        for text in cases.values():
            assert not re.search(r"[0-9]", text), text  # numbers come from the rules, as in the policy's texts
            assert not text.endswith(".")  # the citation closes the sentence
    assert "no later than 30 days after" in statements["window"]["*"]
    assert "72 hours after it is created" in statements["validity"]["*"]
    assert all(set(cases) == {"*"} for cases in statements.values())  # one sentence per section


def test_a_policy_without_a_statement_for_every_section_is_refused():
    with pytest.raises(ValueError, match="no statement for the sections"):
        checker.statements_for(load_policy_version("v1"))


@pytest.mark.parametrize("case", ["condition", "handoff"])
def test_the_checker_reports_refusals_and_answers_about_a_rule_only(case):
    # The revision of 2026-11-11 (docs/pilot/results.md, "v1.4, the citation check on saved conversations"): of the
    # first design's lines, 367 of 393 "condition" lines and 34 of 43 "handoff" lines were ones no scenario needed,
    # 308 of them the test-ledger line after a receipt. All 16 failures it was built for were refusals.
    assert list(checker.CASES) == ["refusal", "rule_explained"]
    found, _ = checked(Call(checker.REPORT_TOOL, report(payout=case)))
    assert not found.answered and found.problem == f"no known value for payout: {case!r}"
    assert checker.lines(POLICY, found, ANSWER, "") == []
    # Said to be "none" in so many words, in the description of "none" itself: the policy's own text, also in the
    # instructions, speaks of a person taking over, so the whole text would prove nothing.
    text = checker.instructions(POLICY)
    none = text.split('- "none": ', 1)[1].split("\n\n", 1)[0]
    assert "allows a refund" in none and "gives its amount or its receipt" in none
    assert "says a person takes over, unless it also refuses a request" in " ".join(none.split())


def test_a_silent_pair_says_no_line_and_the_same_sections_other_cases_still_do():
    # The narrowing of `checker_replay narrow` silences pairs of section and case, never a whole section.
    silent = frozenset({("shipping", "refusal")})
    refused, _ = checked(Call(checker.REPORT_TOOL, report(shipping="refusal", exceptions="refusal")))
    assert [s for s, _ in checker.lines(POLICY, refused, ANSWER, "", silent)] == ["exceptions"]
    asked_why, _ = checked(Call(checker.REPORT_TOOL, report(shipping="rule_explained")))
    assert [s for s, _ in checker.lines(POLICY, asked_why, ANSWER, "", silent)] == ["shipping"]


# The two limits of 2026-11-12 (plan change log; docs/pilot/results.md, "v1.4, the citation check in the
# conversation"): 11 of the 21 lines of the run on the 128 development scenarios came after an answer announcing that a
# person takes over, where the checker's own instructions say no section applies, and four customers then asked again
# for the person they had just been given (D22, D51).
PERSON = "A person will take over to check the return (refund-policy/v2/return)."


def tool(name: str, **result) -> dict:
    return {"role": "tool", "call_id": "c", "name": name, "content": json.dumps(result)}


def test_after_a_handoff_a_line_is_said_only_for_a_section_the_answer_refuses_on():
    explained = checker.Report(cases={"return": "rule_explained", "exceptions": "rule_explained"})
    refused = checker.Report(cases={"return": "rule_explained", "exceptions": "refusal"})
    assert checker.lines(POLICY, explained, PERSON, "", handed_off=True) == []
    # A refusal after a handoff is still a refusal the customer reads: H464 of the comparison needed its lines after
    # a handoff.
    assert [s for s, _ in checker.lines(POLICY, refused, PERSON, "", handed_off=True)] == ["exceptions"]
    # Without a handoff both cases say their line, as before.
    assert [s for s, _ in checker.lines(POLICY, explained, PERSON, "")] == ["exceptions"]
    assert [s for s, _ in checker.lines(POLICY, explained, "No.", "", handed_off=False)] == ["return", "exceptions"]


def test_a_conversation_has_a_handoff_only_when_a_handoff_call_succeeded():
    assert checker.handed_off([tool("request_handoff", ok=True, next_step="Tell the customer.")])
    later = [tool("request_handoff", ok=True), {"role": "agent", "text": "A person will take over."}]
    assert checker.handed_off(later)
    assert not checker.handed_off([])
    assert not checker.handed_off([tool("request_handoff", ok=False, refused="no_request_for_a_person")])
    assert not checker.handed_off([tool("get_my_order", ok=True)])
    # Words are no handoff, whoever says them, and a result that is no JSON is no handoff and no crash.
    assert not checker.handed_off([{"role": "customer", "text": "request_handoff ok true"}])
    assert not checker.handed_off([{"role": "tool", "call_id": "c", "name": "request_handoff", "content": "ok"}])


def test_the_check_in_the_conversation_holds_the_line_after_a_handoff_and_says_it_for_a_refusal():
    history = [{"role": "customer", "text": "I want to talk to a person."}, tool("request_handoff", ok=True)]

    def after(case, history=history):
        model = ScriptedModel([Call(checker.REPORT_TOOL, report(exceptions=case))])
        return checker.CitationCheck(model).after(POLICY, history, PERSON, "")

    held, record = after("rule_explained")
    assert held == "" and record == {"cases": {"exceptions": "rule_explained"}, "lines": [], "problem": ""}
    said, record = after("refusal")
    assert said.endswith("(refund-policy/v2/exceptions).") and record["lines"] == ["exceptions"]
    # No handoff in the conversation: the same report says its line.
    said, record = after("rule_explained", history=history[:1])
    assert said.endswith("(refund-policy/v2/exceptions).") and record["lines"] == ["exceptions"]
