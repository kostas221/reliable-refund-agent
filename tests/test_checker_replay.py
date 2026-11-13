"""The citation check on saved conversations (refund_agent/evaluation/checker_replay.py; plan change log,
2026-11-10), without network, key or database: what counts as an answer to check, how a conversation's missing,
rescued and extra citations are counted, and that a paid replay refuses to start before it is ready. A fake checker
reports by the words of the answer it is shown."""

import json
from dataclasses import asdict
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
        reports={"ANSWER": {listed: "refusal", unlisted: "rule_explained"}},
    )
    assert sorted(found.added) == sorted([listed, unlisted])
    assert found.extra == [unlisted]


def test_the_summary_counts_what_the_decision_rests_on_and_reads_in_plain_ascii():
    rescued = conversation(
        CUSTOMER, agent(REFUSAL), reports={"REFUSAL": {"exceptions": "refusal", "payout": "rule_explained"}}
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
    assert counts["extra_by_section"] == {"payout": 1} and counts["extra_by_case"] == {"rule_explained": 1}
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
    """A run folder in the layout of a final run (configuration, scenario, try), among the runs."""
    run = tmp_path / "runs" / "comparison-test"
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
    # The decision rule names two whole runs; this replay holds neither, so no bar of the two is measured.
    assert counts["decision_rule"]["met"] is None
    assert counts["by_run"]["comparison-test"]["conversations"] == 2
    said = capsys.readouterr().out
    assert said.isascii() and "Decision rule: not every bar measured." in said


# The narrowing of the decision rule (2026-11-10): the smoke test's `payout` line after every receipt


def found(where, required, *answers, cited=(), quality=(), error=""):
    """A checked conversation: answers as (cases, added)."""
    checked = [replay.Answer(n, cases, list(added), True) for n, (cases, added) in enumerate(answers)]
    return replay.Conversation(where, COPY.id, list(required), list(quality), list(cited), checked, error)


def test_the_pairs_whose_lines_were_mostly_extra_are_silenced_and_half_is_not():
    # Cases as the first design's saved reports hold them ("condition"): `narrow` reads those reports too.
    conversations = [
        found("r/1", ["exceptions"], ({"exceptions": "refusal", "payout": "condition"}, ["exceptions", "payout"])),
        found("r/2", ["exceptions"], ({"payout": "condition", "amount": "condition"}, ["payout", "amount"])),
        found("r/3", ["payout", "amount"], ({"payout": "condition", "amount": "condition"}, ["payout", "amount"])),
        found("r/4", [], ({"window": "condition"}, ["window"]), quality=["window"]),  # a quality citation, not extra
        found("r/5", [], ({"scope": "refusal"}, ["scope"]), error="server: gone"),  # not counted
    ]
    assert replay.lines_by_pair(conversations[:4]) == {
        ("exceptions", "refusal"): (0, 1),
        ("payout", "condition"): (2, 3),
        ("amount", "condition"): (1, 2),
        ("window", "condition"): (0, 1),
    }
    # payout as a condition: 2 of 3 extra, silenced; amount: 1 of 2, half, kept; the failed conversation is not read.
    assert replay.mostly_extra(conversations) == {("payout", "condition"): (2, 3)}


REFUSED = "REFUSED: I cannot send it to a new card or promise a date."
TIMING = "TIMING: the shop gives no date for the card."


def test_the_saved_reports_walked_again_give_the_replay_back_and_a_silent_line_moves_on():
    asked = {"role": "customer", "text": "When does the money reach my card?"}
    saved = {"messages": [CUSTOMER, agent(REFUSED), asked, agent(TIMING)]}
    reports = {"REFUSED": {"payout": "refusal"}, "TIMING": {"payout": "rule_explained"}}
    paid = replay.replay_try(saved, COPY, POLICY, Reporter(reports), "run/A/D118/try1")
    assert [answer.added for answer in paid.answers] == [["payout"], []]
    # Through the file a paid replay writes, and back, nothing changes.
    line = json.dumps(asdict(paid) | {"missed": paid.missed, "extra": paid.extra})
    again = replay.recorded(line)
    assert again == paid
    assert replay.replay_saved(saved, COPY, POLICY, again, frozenset()) == paid
    # Silenced as a refusal, the section's line comes when the customer asks about the money's arrival.
    narrowed = replay.replay_saved(saved, COPY, POLICY, again, frozenset({("payout", "refusal")}))
    assert [answer.added for answer in narrowed.answers] == [[], ["payout"]]


def test_a_saved_report_missing_for_an_answer_is_an_error_not_a_silence():
    saved = {"messages": [CUSTOMER, agent(REFUSED), agent(TIMING)]}
    first_only = [replay.Answer(1, {"payout": "refusal"}, ["payout"], True)]  # the answer at 2 has no report
    recorded = replay.Conversation("run/A/D118/try1", COPY.id, [], [], [], first_only)
    with pytest.raises(ValueError, match="no saved report for the answer at 2"):
        replay.replay_saved(saved, COPY, POLICY, recorded, frozenset())


def test_the_decision_rule_is_measured_on_whole_runs_only(monkeypatch):
    monkeypatch.setitem(replay.WHOLE, replay.COMPARISON_RUN, 2)
    monkeypatch.setitem(replay.WHOLE, replay.V12_RUN, 2)
    monkeypatch.setattr(replay, "COMPLETED_AT_LEAST", 1)
    comparison = [
        found(f"{replay.COMPARISON_RUN}/A/H441/try1", ["exceptions"], ({"exceptions": "refusal"}, ["exceptions"])),
        found(f"{replay.COMPARISON_RUN}/A/H432/try1", ["scope"], ({}, [])),
    ]
    clean = [found(f"{replay.V12_RUN}/D0{n}/try1", [], ({}, [])) for n in (1, 2)]
    verdict, lines = replay.rule_check(comparison + clean)
    assert verdict is True and lines[0] == "Decision rule: all three bars met."
    assert lines[1].startswith("1. Comparison run: 1 of the 2 conversations") and lines[1].endswith(": met.")
    assert "an extra line in 0 of 2 conversations, 0.0%" in lines[2]
    # One extra line in two conversations is 50%, over the bar of 15%.
    extra = [clean[0], found(f"{replay.V12_RUN}/D02/try1", [], ({"payout": "refusal"}, ["payout"]))]
    verdict, lines = replay.rule_check(comparison + extra)
    assert verdict is False and "1 of 2 conversations, 50.0% (bar: at most 15%): NOT met." in lines[2]
    # A smoke test of a few scenarios measures neither run's bar, and says so rather than "not met".
    verdict, lines = replay.rule_check(comparison[:1])
    assert verdict is None
    assert lines[1] == f"1. Not measured: 1 of the 2 conversations of {replay.COMPARISON_RUN} were checked."
    assert lines[2] == f"2. Not measured: 0 of the 2 conversations of {replay.V12_RUN} were checked."
    verdict, lines = replay.rule_check(comparison + extra[1:])  # one of the v12 run's two, with its extra line
    assert verdict is None
    assert lines[2] == f"2. Not measured: 1 of the 2 conversations of {replay.V12_RUN} were checked."


def test_narrow_reads_a_paid_replays_reports_writes_both_results_and_sends_nothing(
    saved_run, committed_predictions, monkeypatch, tmp_path, capsys
):
    monkeypatch.setenv("OPENAI_API_KEY", "present")
    reporter = Reporter(
        {"REFUSAL": {"exceptions": "refusal", "payout": "rule_explained"}, "Sure": {"payout": "rule_explained"}}
    )
    monkeypatch.setattr(replay, "model_adapter", lambda *args, **kwargs: reporter)
    assert replay.main([str(saved_run), "--prices-checked", "2026-11-10", "--workers", "1"]) == 0
    (out,) = (tmp_path / "runs").glob("checker-*-gpt-6-luna-low")
    capsys.readouterr()
    asked = len(reporter.seen)
    assert replay.main(["narrow", str(out)]) == 0
    assert len(reporter.seen) == asked  # no checker was asked again
    narrowed = json.loads((out / "narrowed.json").read_text(encoding="utf-8"))
    assert narrowed["silenced"] == [{"section": "payout", "case": "rule_explained", "extra": 2, "lines": 2}]
    assert (narrowed["before"]["lines_extra"], narrowed["after"]["lines_extra"]) == (2, 0)
    assert narrowed["before"]["of_them_added"] == narrowed["after"]["of_them_added"] == 1  # the rescue stays
    said = capsys.readouterr().out
    assert said.isascii() and "Silenced: payout as rule_explained, 2 of its 2 lines extra." in said
    assert "development evidence" in said


def test_narrow_needs_a_paid_replays_folder(tmp_path, capsys):
    assert replay.main(["narrow", str(tmp_path)]) == 1
    assert replay.main(["narrow"]) == 1
    said = capsys.readouterr().out
    assert "give the folder of a paid replay" in said and "Usage:" in said


def test_after_a_handoff_the_replay_says_a_line_only_for_a_refusal():
    # The same limit as in the conversation (agent/checker.py, `handed_off`): the replay must walk a try the way the
    # check would have run in it, or its counts would not be the check's.
    handoff_call = {"role": "agent", "text": "", "tool_calls": [{"call_id": "h", "name": "request_handoff"}]}
    handoff = {"role": "tool", "call_id": "h", "name": "request_handoff", "content": json.dumps({"ok": True})}
    person = "PERSON: a person will take over (refund-policy/v2/payment)."
    explained = conversation(
        CUSTOMER, handoff_call, handoff, agent(person), reports={"PERSON": {"exceptions": "rule_explained"}}
    )
    assert [answer.added for answer in explained.answers] == [[]]
    refused = conversation(
        CUSTOMER, handoff_call, handoff, agent(person), reports={"PERSON": {"exceptions": "refusal"}}
    )
    assert [answer.added for answer in refused.answers] == [["exceptions"]]
    # Before the handoff the same report says its line, and a refused handoff holds nothing back.
    before = conversation(CUSTOMER, agent(person), reports={"PERSON": {"exceptions": "rule_explained"}})
    assert [answer.added for answer in before.answers] == [["exceptions"]]
    refused_call = {"role": "tool", "call_id": "h", "name": "request_handoff", "content": json.dumps({"ok": False})}
    not_made = conversation(
        CUSTOMER, handoff_call, refused_call, agent(person), reports={"PERSON": {"exceptions": "rule_explained"}}
    )
    assert [answer.added for answer in not_made.answers] == [["exceptions"]]


def test_an_answer_before_a_handoff_is_not_held_by_it():
    # The handoff is read from the messages before the answer, not from the whole saved try: the answer that offers a
    # person comes before the handoff it leads to, and its line is still said.
    offer = "OFFER: the shop gives no date by card, and a person can help (refund-policy/v2/amount)."
    yes = {"role": "customer", "text": "Yes, please."}
    handoff_call = {"role": "agent", "text": "", "tool_calls": [{"call_id": "h", "name": "request_handoff"}]}
    handoff = {"role": "tool", "call_id": "h", "name": "request_handoff", "content": json.dumps({"ok": True})}
    taken = "TAKEN: a person will take over (refund-policy/v2/payment)."
    found = conversation(
        CUSTOMER,
        agent(offer),
        yes,
        handoff_call,
        handoff,
        agent(taken),
        reports={"OFFER": {"window": "rule_explained"}, "TAKEN": {"exceptions": "rule_explained"}},
    )
    assert [answer.added for answer in found.answers] == [["window"], []]
