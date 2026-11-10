"""The citation check on saved conversations (refund_agent/evaluation/checker_replay.py; plan change log,
2026-11-10), without network, key or database: what counts as an answer to check, how a conversation's missing,
rescued and extra citations are counted, and that a paid replay refuses to start before it is ready. A fake checker
reports by the words of the answer it is shown."""

import json
from datetime import date, timedelta

import openai
import pytest

from refund_agent.agent import checker
from refund_agent.agent.model import ModelTurn
from refund_agent.evaluation import checker_replay as replay
from refund_agent.evaluation import manifest
from refund_agent.policy import load_policy_version
from refund_agent.scenarios import load_split

POLICY = load_policy_version("v2")
DEVELOPMENT = {scenario.id: scenario for scenario in load_split("development")}
# H441 as a development copy (D118): it requires `exceptions` beside the rule that refuses.
COPY = next(s for s in DEVELOPMENT.values() if s.derived_from == "H441")


class Reporter:
    """Plays the checker: the first key found in the answer to check decides the report; no key, no section."""

    name = "fake-checker"

    def __init__(self, reports: dict[str, dict[str, str]]) -> None:
        self.reports, self.seen = reports, []

    def respond(self, instructions, messages, tools):
        answer = messages[0]["text"].split("The answer to check:")[1]
        self.seen.append(answer)
        cases = next((found for key, found in self.reports.items() if key in answer), {})
        arguments = {s.id.replace("-", "_"): cases.get(s.id, "none") for s in POLICY.sections}
        call = {"call_id": "r1", "name": checker.REPORT_TOOL, "arguments": json.dumps(arguments)}
        return ModelTurn(text="", tool_calls=(call,), model=self.name)


def agent(text, *, calls=False, fact_line=False):
    message = {"role": "agent", "text": text, "tool_calls": [{"call_id": "c", "name": "t", "arguments": "{}"}] * calls}
    return message | ({"fact_line": True} if fact_line else {})


def conversation(*messages, scenario=COPY, reports):
    saved = {"messages": list(messages)}
    return replay.replay_try(saved, scenario, POLICY, Reporter(reports), "run/X/try1")


CUSTOMER = {"role": "customer", "text": "Please make an exception and refund the shipping too."}
REFUSAL = "REFUSAL: I can't add shipping; the refund is what was paid (refund-policy/v2/amount)."


def test_only_the_agents_answers_to_the_customer_are_checked():
    saved = {
        "messages": [
            CUSTOMER,
            agent("", calls=True),
            {"role": "tool", "call_id": "c", "name": "t", "content": "{}"},
            agent("Which order do you mean?", calls=True),  # a question with a call: held, and the customer's turn
            agent(REFUSAL),
            agent("Each unit is refunded once (refund-policy/v2/remaining).", fact_line=True),
            {"role": "event", "text": "approved"},
            agent("Your receipt is R-00000001."),
        ]
    }
    assert replay.answers_to_check(saved) == [4, 7]


def test_a_required_citation_the_agent_never_gave_is_rescued_by_the_line():
    assert "exceptions" in replay.sections_of(COPY.expected.cites)
    found = conversation(CUSTOMER, agent(REFUSAL), reports={"REFUSAL": {"amount": "refusal", "exceptions": "refusal"}})
    assert found.cited == ["amount"]
    assert found.answers[0].added == ["exceptions"]  # `amount` is in the answer already
    assert "exceptions" in found.missed and "exceptions" in found.rescued
    assert "exceptions" not in found.still_missing and found.extra == []


def test_a_report_that_misses_the_section_leaves_it_missing():
    found = conversation(CUSTOMER, agent(REFUSAL), reports={"REFUSAL": {"amount": "refusal"}})
    assert found.answers[0].added == [] and "exceptions" in found.still_missing


def test_a_line_counts_as_said_from_then_on_and_an_earlier_citation_needs_none():
    found = conversation(
        CUSTOMER,
        agent("FIRST: I can only see your own orders."),
        agent("SECOND: as I said, only your own orders."),
        agent("THIRD: the refund is what was paid (refund-policy/v2/amount)."),
        agent("FOURTH: again, the amount is what was paid."),
        reports={
            "FIRST": {"scope": "refusal"},
            "SECOND": {"scope": "refusal"},
            "FOURTH": {"amount": "refusal"},
        },
    )
    assert [answer.added for answer in found.answers] == [["scope"], [], [], []]


def test_a_line_for_a_section_the_scenario_lists_nowhere_is_extra_and_a_quality_citation_is_not():
    quality = next(s for s in DEVELOPMENT.values() if s.expected.quality_cites and s.policy_version == "v2")
    listed = replay.sections_of(quality.expected.quality_cites)[0]
    unlisted = next(
        s.id
        for s in POLICY.sections
        if s.id not in replay.sections_of((*quality.expected.cites, *quality.expected.quality_cites))
    )
    found = conversation(
        CUSTOMER,
        agent("ANSWER: here is your refund."),
        scenario=quality,
        reports={"ANSWER": {listed: "condition", unlisted: "rule_explained"}},
    )
    assert sorted(found.added) == sorted([listed, unlisted])
    assert found.extra == [unlisted]


def test_the_summary_counts_what_the_decision_rests_on_and_reads_in_plain_ascii():
    rescued = conversation(
        CUSTOMER, agent(REFUSAL), reports={"REFUSAL": {"exceptions": "refusal", "payout": "condition"}}
    )
    missed = conversation(CUSTOMER, agent(REFUSAL), reports={})
    failed = replay.Conversation("run/Y/try1", COPY.id, [], [], [], error="server: gone")
    counts = replay.summary([rescued, missed, failed])
    assert counts["conversations"] == 2 and counts["provider_errors"] == ["run/Y/try1"]
    assert counts["answers_checked"] == 2 and counts["reports_unusable"] == 0
    missing_each = len(rescued.missed)
    assert counts["conversations_missing_a_required_citation"] == 2
    assert counts["required_citations_missing"] == 2 * missing_each
    assert counts["of_them_added"] == 1
    assert counts["of_them_complete_with_the_lines"] == (1 if missing_each == 1 else 0)
    assert (counts["lines_added"], counts["lines_for_required_sections"], counts["lines_extra"]) == (2, 1, 1)
    assert counts["conversations_with_an_extra_line"] == 1
    assert counts["extra_by_section"] == {"payout": 1} and counts["extra_by_case"] == {"condition": 1}
    assert counts["still_missing"]["run/X/try1"] == missed.still_missing
    text = replay.report(counts)
    assert text.isascii() and "would have added 1 of them" in text and "payout 1" in text


# The command


@pytest.fixture(autouse=True)
def nothing_is_sent(monkeypatch, tmp_path):
    def refuse(*args, **kwargs):
        raise AssertionError("an OpenAI client was created")

    monkeypatch.setattr(openai, "OpenAI", refuse)
    monkeypatch.setattr(replay, "RUNS", tmp_path / "runs")


@pytest.fixture
def saved_run(tmp_path):
    """A run folder in the layout of a final run: configuration, scenario, try."""
    run = tmp_path / "comparison-test"
    for configuration, text in (("A", REFUSAL), ("B", "Sure.")):
        folder = run / configuration / COPY.id / "try1"
        folder.mkdir(parents=True)
        saved = {"messages": [CUSTOMER, agent(text)]}
        (folder / "result.json").write_text(json.dumps(saved), encoding="utf-8")
    return run


@pytest.fixture
def committed_predictions(monkeypatch):
    answers = {"log": "0123abcd", "status": "", "rev-parse": "0123abcd"}
    monkeypatch.setattr(manifest, "git", lambda *args, **kwargs: answers[args[0]])


def test_the_saved_tries_are_found_in_order_and_filtered_by_configuration_and_scenario(saved_run):
    assert [where for where, _ in replay.saved_tries([saved_run], "", set())] == [
        f"comparison-test/A/{COPY.id}/try1",
        f"comparison-test/B/{COPY.id}/try1",
    ]
    assert [where for where, _ in replay.saved_tries([saved_run], "A", set())] == [f"comparison-test/A/{COPY.id}/try1"]
    assert replay.saved_tries([saved_run], "", {"D01"}) == []


def test_the_dry_run_writes_the_first_request_and_sends_nothing(saved_run, tmp_path, capsys):
    assert replay.main([str(saved_run), "--dry-run", "--configuration", "A"]) == 0
    request = json.loads((tmp_path / "runs" / "checker-dry-run" / "first-request.json").read_text(encoding="utf-8"))
    assert (request["model"], request["reasoning"]) == ("gpt-6-luna", {"effort": "low"})
    assert [tool["name"] for tool in request["tools"]] == [checker.REPORT_TOOL]
    # Strict, with every section required: the model cannot leave one out.
    parameters = request["tools"][0]["parameters"]
    assert request["tools"][0]["strict"] is True and len(parameters["required"]) == len(POLICY.sections)
    assert request["input"][0]["content"].endswith(f"Assistant: {REFUSAL}")
    said = capsys.readouterr().out
    assert "nothing sent" in said and "1 conversations, 1 answers to check" in said and said.isascii()


def test_a_folder_that_is_no_run_or_holds_no_answer_starts_nothing(tmp_path, capsys):
    assert replay.main([str(tmp_path / "absent"), "--dry-run"]) == 1
    (tmp_path / "empty").mkdir()
    assert replay.main([str(tmp_path / "empty"), "--dry-run"]) == 1
    assert capsys.readouterr().out.count("Not started") == 2


@pytest.mark.parametrize(
    ("arguments", "reason"),
    [
        ([], "give --prices-checked"),
        (["--prices-checked", (date.today() + timedelta(days=1)).isoformat()], "not in the future"),
        (["--prices-checked", "2026-11-10", "--budget-usd", "2.5"], "at most $2"),
        (["--prices-checked", "2026-11-10", "--budget-usd", "0"], "above 0"),
    ],
)
def test_a_paid_replay_does_not_start_before_it_is_ready(
    saved_run, committed_predictions, monkeypatch, capsys, arguments, reason
):
    monkeypatch.setenv("OPENAI_API_KEY", "present")
    monkeypatch.setattr(replay, "paid_run", lambda *args: pytest.fail("a paid replay started"))
    assert replay.main([str(saved_run), *arguments]) == 1
    assert reason in capsys.readouterr().out


def test_a_paid_replay_needs_the_key_and_committed_predictions(saved_run, monkeypatch, capsys):
    monkeypatch.setattr(replay, "paid_run", lambda *args: pytest.fail("a paid replay started"))
    ready = [str(saved_run), "--prices-checked", "2026-11-10"]
    monkeypatch.setattr(manifest, "git", lambda *args, **kwargs: {"log": "0123abcd", "status": " M file"}[args[0]])
    assert replay.main(ready) == 1
    assert "predictions are written before the run" in capsys.readouterr().out
    monkeypatch.setattr(manifest, "git", lambda *args, **kwargs: {"log": "0123abcd", "status": ""}[args[0]])
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert replay.main(ready) == 1
    assert "no OPENAI_API_KEY in the environment" in capsys.readouterr().out


def test_a_paid_replay_checks_each_conversation_within_the_budget_and_saves_what_it_found(
    saved_run, committed_predictions, monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("OPENAI_API_KEY", "present")
    reporter = Reporter({"REFUSAL": {"exceptions": "refusal"}})
    monkeypatch.setattr(replay, "model_adapter", lambda *args, **kwargs: reporter)
    assert replay.main([str(saved_run), "--prices-checked", "2026-11-10", "--workers", "1"]) == 0
    (out,) = (tmp_path / "runs").glob("checker-*-gpt-6-luna-low")
    counts = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert counts["conversations"] == 2 and counts["answers_checked"] == 2
    assert counts["of_them_added"] == 1 and counts["stopped_before_the_end"] is False
    saved = [json.loads(line) for line in (out / "conversations.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [c["rescued"] for c in saved] == [["exceptions"], []]
    identity = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["identity"]
    assert identity["kind"] == "checker_replay" and identity["predictions_commit"] == "0123abcd"
    assert "report_sections" in identity["checker_instructions"]["v2"]
    # Every request is kept in full, one file per conversation.
    assert len(list((out / "requests").glob("*.jsonl"))) == 2
    assert capsys.readouterr().out.isascii()
