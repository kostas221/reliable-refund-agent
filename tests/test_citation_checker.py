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
        assert argument["enum"] == ["refusal", "handoff", "condition", "rule_explained", "none"]
        assert argument["description"].startswith(f"refund-policy/v2/{section}: ")
    assert all(re.fullmatch(r"[a-z_]+", name) for name in properties)


def test_the_instructions_hold_the_whole_policy_the_four_cases_and_no_open_placeholder():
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


def test_the_lines_follow_the_policys_order_and_a_handoff_has_its_own_sentence():
    found, _ = checked(Call(checker.REPORT_TOOL, report(exceptions="handoff", window="condition", scope="refusal")))
    said = checker.lines(POLICY, found, "A person will take over.", "")
    assert [section for section, _ in said] == ["scope", "window", "exceptions"]
    assert said[2][1] == (
        "A person takes over when the customer asks for one, or in a case this policy names "
        "(refund-policy/v2/exceptions)."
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
    assert set(statements["exceptions"]) == {"*", "handoff"}


def test_a_policy_without_a_statement_for_every_section_is_refused():
    with pytest.raises(ValueError, match="no statement for the sections"):
        checker.statements_for(load_policy_version("v1"))


def test_a_silent_pair_says_no_line_and_the_same_sections_other_cases_still_do():
    # The smoke test of 2026-11-10: `payout` as a condition after every receipt, the unasked test-ledger line.
    silent = frozenset({("payout", "condition")})
    after_receipt, _ = checked(Call(checker.REPORT_TOOL, report(payout="condition", exceptions="refusal")))
    assert [s for s, _ in checker.lines(POLICY, after_receipt, ANSWER, "", silent)] == ["exceptions"]
    asked_when, _ = checked(Call(checker.REPORT_TOOL, report(payout="rule_explained")))
    assert [s for s, _ in checker.lines(POLICY, asked_when, ANSWER, "", silent)] == ["payout"]
