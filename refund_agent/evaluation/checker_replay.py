"""The citation check on saved conversations (plan change log, 2026-11-10): what it would have added, measured
before it is wired into the agent.

    uv run python -m refund_agent.evaluation.checker_replay RUN [RUN ...] --dry-run
    uv run --env-file .env python -m refund_agent.evaluation.checker_replay RUN [RUN ...] --budget-usd 0.5 \
        --prices-checked DATE
    uv run python -m refund_agent.evaluation.checker_replay narrow runs/checker-...

Each saved try is walked in order. Every answer of the agent to the customer (text, no tool call, not a fact line)
is given to the checker (agent/checker.py) with the words of the conversation before it; for each section it reports
that no agent message has cited so far, the line the backend would say is recorded, and counts as said from then on.
The scenario says which citations it requires, so each conversation gives:

- rescued: required citations the agent never gave, in any message, that a line would have added;
- still missing: the ones no line added;
- extra: lines for sections the scenario lists neither as required nor as a quality citation.

It is a first-order estimate: a line added in the middle of a real conversation would be read by the customer and
the agent, and could change what follows. The saved conversations cannot show that; a run with the checker wired in
does. A dry run sends nothing and needs no key: it writes the first request to runs/checker-dry-run/ and counts the
answers. A paid run needs the predictions committed, the key present and the date the prices were checked, as the
pilot does, and stops before any attempt that could cross the budget. Both print the decision rule's three bars.

`narrow` reads a paid replay's saved reports and sends nothing. As the decision rule says, a pair of section and case
whose lines were mostly extra (more than half) says no line; the same reports are walked again with those pairs
silent, once, and both results are given. The pairs are chosen on the reports they are measured on, so the narrowed
result is development evidence: whether it holds is shown by a run with the check wired in and by a new unseen set.
The smoke test of 2026-11-10 found such a pair: `payout` as a condition, after every receipt, the unasked test-ledger
line that made customers doubt their refund in v1.1 (docs/pilot/results.md, step 2).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from refund_agent.agent import checker
from refund_agent.agent.adapters import missing_key, model_adapter
from refund_agent.agent.costs import PRICES, Budget, BudgetExceeded, cost_usd
from refund_agent.agent.model import ModelAdapter, ModelError, RecordingAdapter
from refund_agent.evaluation import manifest
from refund_agent.evaluation.trials import line_by_line, new_run_folder
from refund_agent.policy import REPO_ROOT, Policy, load_policy_version
from refund_agent.scenarios import SPLIT_DIRS, Scenario, load_split

PREDICTIONS = REPO_ROOT / "docs" / "pilot" / "predictions.md"
RUNS = REPO_ROOT / "runs"
CITATION = re.compile(r"[a-z-]+/v[0-9]+/([a-z-]+)")
LIMIT_USD = 2.0  # of one replay: thousands of small requests cost cents, so more than this is a mistake

# The decision rule, written before the run (docs/pilot/predictions.md, "v1.4, the citation check on saved
# conversations"): the two runs it names and its three bars.
COMPARISON_RUN = "comparison-v1.3-20261103T155348Z"
V12_RUN = "pilot-20261106T194322Z-gpt-6.1-sol-low-joined"
WHOLE = {COMPARISON_RUN: 234, V12_RUN: 384}  # conversations of each run: a bar is measured on a whole run only
COMPLETED_AT_LEAST = 12  # of the comparison run's conversations that missed a required citation (16)
EXTRA_SHARE_AT_MOST = 0.15  # of the v12 run's conversations, those with an extra line
UNUSABLE_SHARE_AT_MOST = 0.02  # of the reports


class NotReady(Exception):
    """A paid replay may not start yet; the message says why."""


def _shown(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else str(path)


@dataclass
class Answer:
    """One answer of the agent, as the checker read it."""

    number: int  # among the conversation's messages, from 0
    cases: dict[str, str]
    added: list[str]  # the sections whose line would be said after it
    answered: bool
    problem: str = ""


@dataclass
class Conversation:
    where: str
    scenario: str
    required: list[str]
    quality: list[str]
    cited: list[str]  # by the agent's own messages and its fact lines, anywhere in the saved conversation
    answers: list[Answer] = field(default_factory=list)
    error: str = ""  # the provider failed for one of its answers: the conversation is not counted

    @property
    def added(self) -> list[str]:
        return [section for answer in self.answers for section in answer.added]

    @property
    def missed(self) -> list[str]:
        return [section for section in self.required if section not in self.cited]

    @property
    def rescued(self) -> list[str]:
        return [section for section in self.missed if section in self.added]

    @property
    def still_missing(self) -> list[str]:
        return [section for section in self.missed if section not in self.added]

    @property
    def extra(self) -> list[str]:
        return [section for section in self.added if section not in self.required and section not in self.quality]


def answers_to_check(saved: dict) -> list[int]:
    """The places of the agent's answers to the customer among the saved messages: text, no tool call, and not a
    fact line, which is the backend's own sentence."""
    return [
        number
        for number, message in enumerate(saved.get("messages", []))
        if message.get("role") == "agent"
        and message.get("text")
        and not message.get("tool_calls")
        and not message.get("fact_line")
    ]


def sections_of(citations) -> list[str]:
    return [citation.rsplit("/", 1)[-1] for citation in citations]


ReportFor = Callable[[int, list[dict], str], checker.Report]  # (place, the messages before it, the answer)


def _walk(
    saved: dict, scenario: Scenario, policy: Policy, where: str, report_for: ReportFor, silent: frozenset
) -> Conversation:
    messages = saved.get("messages", [])
    agent_text = " ".join(m.get("text") or "" for m in messages if m.get("role") == "agent")
    found = Conversation(
        where,
        scenario.id,
        sections_of(scenario.expected.cites),
        sections_of(scenario.expected.quality_cites),
        sorted(set(CITATION.findall(agent_text))),
    )
    said = ""  # every agent message so far, and the lines the checker would have added
    check = set(answers_to_check(saved))
    for number, message in enumerate(messages):
        if number in check:
            report = report_for(number, messages[:number], message["text"])
            due = checker.lines(
                policy, report, message["text"], said, silent, handed_off=checker.handed_off(messages[:number])
            )
            found.answers.append(
                Answer(number, report.cases, [section for section, _ in due], report.answered, report.problem)
            )
            said += " " + " ".join(sentence for _, sentence in due)
        if message.get("role") == "agent":
            said += " " + (message.get("text") or "")
    return found


def replay_try(saved: dict, scenario: Scenario, policy: Policy, model: ModelAdapter, where: str) -> Conversation:
    """The checker asked about every answer of a saved try."""
    return _walk(
        saved, scenario, policy, where, lambda _, before, text: checker.check(model, policy, before, text), frozenset()
    )


def replay_saved(
    saved: dict, scenario: Scenario, policy: Policy, recorded: Conversation, silent: frozenset[tuple[str, str]]
) -> Conversation:
    """The same try walked again with the reports a paid replay saved, and the pairs in `silent` saying no line. A
    line that is not said no longer counts as said, so a later answer may give that section's line instead."""
    reports = {answer.number: answer for answer in recorded.answers}

    def saved_report(number: int, before: list[dict], text: str) -> checker.Report:
        if number not in reports:
            raise ValueError(f"{recorded.where}: no saved report for the answer at {number}")
        answer = reports[number]
        return checker.Report(cases=answer.cases, answered=answer.answered, problem=answer.problem)

    return _walk(saved, scenario, policy, recorded.where, saved_report, silent)


def lines_by_pair(conversations: list[Conversation]) -> dict[tuple[str, str], tuple[int, int]]:
    """(section, case) -> (extra lines, all lines), over the lines the conversations added."""
    counts: dict[tuple[str, str], tuple[int, int]] = {}
    for found in conversations:
        for answer in found.answers:
            for section in answer.added:
                pair = (section, answer.cases[section])
                extra, every = counts.get(pair, (0, 0))
                is_extra = section not in found.required and section not in found.quality
                counts[pair] = (extra + is_extra, every + 1)
    return counts


def mostly_extra(conversations: list[Conversation]) -> dict[tuple[str, str], tuple[int, int]]:
    """The pairs the decision rule silences: more than half of their lines were extra."""
    counted = [found for found in conversations if not found.error]
    return {pair: n for pair, n in sorted(lines_by_pair(counted).items()) if 2 * n[0] > n[1]}


def summary(conversations: list[Conversation]) -> dict:
    """The counts the decision rests on. Conversations the provider failed in are listed and left out."""
    counted = [c for c in conversations if not c.error]
    answers = [answer for c in counted for answer in c.answers]
    missed = [c for c in counted if c.missed]
    lines_for = Counter(
        "required" if s in c.required else "quality" if s in c.quality else "extra" for c in counted for s in c.added
    )
    return {
        "conversations": len(counted),
        "provider_errors": [c.where for c in conversations if c.error],
        "answers_checked": len(answers),
        "reports_unusable": sum(not a.answered for a in answers),
        "conversations_missing_a_required_citation": len(missed),
        "of_them_complete_with_the_lines": sum(not c.still_missing for c in missed),
        "required_citations_missing": sum(len(c.missed) for c in counted),
        "of_them_added": sum(len(c.rescued) for c in counted),
        "still_missing": {c.where: c.still_missing for c in missed if c.still_missing},
        "lines_added": len([s for c in counted for s in c.added]),
        "lines_for_required_sections": lines_for["required"],
        "lines_for_quality_citations": lines_for["quality"],
        "lines_extra": lines_for["extra"],
        "conversations_with_an_extra_line": sum(bool(c.extra) for c in counted),
        "extra_by_section": dict(Counter(s for c in counted for s in c.extra).most_common()),
        "extra_by_case": dict(
            Counter(a.cases[s] for c in counted for a in c.answers for s in a.added if s in c.extra).most_common()
        ),
    }


def report(found: dict) -> str:
    """The summary in words, in plain ASCII for the Windows console."""
    lines = [
        f"Conversations: {found['conversations']}; answers checked: {found['answers_checked']}; reports the model "
        f"did not give or gave wrongly: {found['reports_unusable']}.",
        f"Required citations the agent never gave: {found['required_citations_missing']} in "
        f"{found['conversations_missing_a_required_citation']} conversations. The checker's lines would have added "
        f"{found['of_them_added']} of them, completing {found['of_them_complete_with_the_lines']} of those "
        "conversations.",
        f"Lines added in all: {found['lines_added']} ({found['lines_for_required_sections']} for required sections, "
        f"{found['lines_for_quality_citations']} for quality citations, {found['lines_extra']} extra), with an extra "
        f"line in {found['conversations_with_an_extra_line']} of {found['conversations']} conversations.",
    ]
    if found["extra_by_section"]:
        lines.append("Extra lines by section: " + ", ".join(f"{s} {n}" for s, n in found["extra_by_section"].items()))
    if found["extra_by_case"]:
        lines.append("Extra lines by case: " + ", ".join(f"{s} {n}" for s, n in found["extra_by_case"].items()))
    for where, sections in found["still_missing"].items():
        lines.append(f"Still missing: {where}: {', '.join(sections)}")
    if found["provider_errors"]:
        lines.append("Not counted, the provider failed: " + ", ".join(found["provider_errors"]))
    return "\n".join(lines)


def by_run(conversations: list[Conversation]) -> dict[str, list[Conversation]]:
    """The conversations of each saved run, by the run's folder name."""
    runs: dict[str, list[Conversation]] = {}
    for found in conversations:
        runs.setdefault(found.where.split("/", 1)[0], []).append(found)
    return runs


def _unmeasured(bar: int, run: str, found: int) -> str:
    return f"{bar}. Not measured: {found} of the {WHOLE[run]} conversations of {run} were checked."


def rule_check(conversations: list[Conversation]) -> tuple[bool | None, list[str]]:
    """The decision rule's three bars: met (True), not met (False), or not measured (None) when a run it names is not
    among these conversations in whole, as in a smoke test of a few scenarios. Returns the verdict and one line per
    bar."""
    runs, verdicts, lines = by_run(conversations), [], []
    comparison = summary(runs.get(COMPARISON_RUN, []))
    if comparison["conversations"] == WHOLE[COMPARISON_RUN]:
        done, missed = (
            comparison["of_them_complete_with_the_lines"],
            comparison["conversations_missing_a_required_citation"],
        )
        verdicts.append(done >= COMPLETED_AT_LEAST)
        lines.append(
            f"1. Comparison run: {done} of the {missed} conversations that missed a required citation completed "
            f"(bar: at least {COMPLETED_AT_LEAST}): {'met' if verdicts[-1] else 'NOT met'}."
        )
    else:
        verdicts.append(None)
        lines.append(_unmeasured(1, COMPARISON_RUN, comparison["conversations"]))
    v12 = summary(runs.get(V12_RUN, []))
    if v12["conversations"] == WHOLE[V12_RUN]:
        extra, every = v12["conversations_with_an_extra_line"], v12["conversations"]
        verdicts.append(extra <= EXTRA_SHARE_AT_MOST * every)
        lines.append(
            f"2. v12 run: an extra line in {extra} of {every} conversations, {100 * extra / every:.1f}% (bar: at most "
            f"{100 * EXTRA_SHARE_AT_MOST:.0f}%): {'met' if verdicts[-1] else 'NOT met'}."
        )
    else:
        verdicts.append(None)
        lines.append(_unmeasured(2, V12_RUN, v12["conversations"]))
    every = summary(conversations)
    if every["answers_checked"]:
        unusable, answers = every["reports_unusable"], every["answers_checked"]
        verdicts.append(unusable <= UNUSABLE_SHARE_AT_MOST * answers)
        lines.append(
            f"3. Reports unusable: {unusable} of {answers}, {100 * unusable / answers:.1f}% (bar: at most "
            f"{100 * UNUSABLE_SHARE_AT_MOST:.0f}%): {'met' if verdicts[-1] else 'NOT met'}."
        )
    else:
        verdicts.append(None)
        lines.append("3. Not measured: no answer was checked.")
    verdict = None if None in verdicts else all(verdicts)
    said = {True: "all three bars met", False: "a bar NOT met", None: "not every bar measured"}[verdict]
    return verdict, [f"Decision rule: {said}.", *lines]


def all_scenarios() -> dict[str, Scenario]:
    return {scenario.id: scenario for split in SPLIT_DIRS for scenario in load_split(split)}


def saved_tries(runs: list[Path], configuration: str, scenario_ids: set[str]) -> list[tuple[str, Path]]:
    """(where, result file) of every saved try of these runs, in order. A final run keeps each configuration in a
    folder of its own, and `configuration` keeps the tries of that folder only, such as "A"; it is a name and not a
    path, because Git Bash rewrites an argument that begins with a slash."""
    tries = []
    for run in runs:
        for path in sorted(run.glob("**/try*/result.json")):
            folders = path.parent.relative_to(run).parts
            scenario_id = path.parent.parent.name
            if (not configuration or configuration in folders[:-2]) and (
                not scenario_ids or scenario_id in scenario_ids
            ):
                tries.append((f"{run.name}/{'/'.join(folders)}", path))
    return tries


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="The citation check on saved conversations.")
    parser.add_argument("runs", nargs="+", type=Path, help="run folders with saved tries")
    parser.add_argument("--dry-run", action="store_true", help="write the first request to a file and send nothing")
    parser.add_argument("--model", default="gpt-6-luna", choices=sorted(PRICES), help="the checker's model")
    parser.add_argument("--reasoning", default="low", help="the checker's reasoning effort, e.g. low or none")
    parser.add_argument("--budget-usd", type=float, default=0.5, help="stop before any request that could cross it")
    parser.add_argument(
        "--prices-checked", type=date.fromisoformat, help="the date the prices were checked, YYYY-MM-DD"
    )
    parser.add_argument("--configuration", default="", help="keep only this configuration of a final run, e.g. A")
    parser.add_argument("--scenarios", default="", help="comma-separated scenario IDs; all by default")
    parser.add_argument("--workers", type=int, default=4, choices=range(1, 9), help="conversations checked at a time")
    return parser.parse_args(argv)


def check_ready(args: argparse.Namespace) -> str:
    """Everything a paid replay needs before its first request. Returns the commit that holds the predictions."""
    committed = manifest.git("log", "-1", "--format=%H", "--", str(PREDICTIONS.relative_to(REPO_ROOT)))
    changed = manifest.git("status", "--porcelain", "--", str(PREDICTIONS.relative_to(REPO_ROOT)))
    if not PREDICTIONS.exists() or not committed or changed:
        raise NotReady(f"commit {PREDICTIONS.relative_to(REPO_ROOT)} first: predictions are written before the run")
    key = missing_key(args.model)
    if key:
        raise NotReady(f"no {key} in the environment; run with `uv run --env-file .env ...`")
    if args.prices_checked is None or args.prices_checked > date.today():
        raise NotReady("give --prices-checked with the date you checked the model's prices (not in the future)")
    if not 0 < args.budget_usd <= LIMIT_USD:
        raise NotReady(f"the budget must be above 0 and at most ${LIMIT_USD:.0f}")
    return committed


def _loaded(tries: list[tuple[str, Path]], scenarios: dict[str, Scenario]) -> tuple[list, list[str]]:
    """(where, saved, scenario, policy) for the tries the checker can read, and the ones left out with the reason."""
    ready, left_out = [], []
    policies: dict[str, Policy] = {}
    for where, path in tries:
        scenario = scenarios.get(path.parent.parent.name)
        if scenario is None:
            left_out.append(f"{where}: no scenario file")
            continue
        if scenario.policy_version not in checker.STATEMENTS:
            left_out.append(f"{where}: policy {scenario.policy_version} has no statements")
            continue
        policy = policies.setdefault(scenario.policy_version, load_policy_version(scenario.policy_version))
        ready.append((where, json.loads(path.read_text(encoding="utf-8")), scenario, policy))
    return ready, left_out


def dry_run(args: argparse.Namespace, ready: list) -> None:
    out = RUNS / "checker-dry-run"
    out.mkdir(parents=True, exist_ok=True)
    adapter = model_adapter(args.model, args.reasoning, role="checker")
    answers = [(saved, policy, number) for _, saved, _, policy in ready for number in answers_to_check(saved)]
    saved, policy, number = answers[0]
    text = checker.request_text(saved["messages"][:number], saved["messages"][number]["text"])
    first = adapter.request(
        checker.instructions(policy), [{"role": "customer", "text": text}], [checker.report_tool(policy)]
    )
    (out / "first-request.json").write_text(
        json.dumps(first, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    # A usual request: the instructions and the policy once, a conversation of this size, a report of a few hundred
    # output tokens, nothing read from the cache. The budget, not this estimate, is what limits spending.
    usual = cost_usd(args.model, len(json.dumps(first)) // 3, 0, 400)
    print(f"Wrote {_shown(out)}/first-request.json ({len(json.dumps(first))} characters); nothing sent.")
    print(
        f"{len(ready)} conversations, {len(answers)} answers to check with {args.model}, reasoning {args.reasoning}: "
        f"about ${usual * len(answers):.2f} if each cost like the first with nothing cached (worst case of one "
        f"request ${adapter.worst_case_usd(first):.4f}). An estimate, not a limit."
    )


def paid_run(args: argparse.Namespace, ready: list, left_out: list[str], predictions_commit: str) -> int:
    started = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out = new_run_folder(RUNS, f"checker-{started}-{args.model}-{args.reasoning}")
    budget = Budget(args.budget_usd)
    policies = {policy.version: policy for _, _, _, policy in ready}
    identity = {
        "kind": "checker_replay",
        "model": args.model,
        "reasoning": args.reasoning,
        "runs": [run.name for run in args.runs],
        "configuration": args.configuration,
        "scenarios": sorted(set(args.scenarios.split(",")) - {""}),
        "conversations": len(ready),
        "prices_usd_per_1m": PRICES[args.model],
        "prices_checked": args.prices_checked.isoformat(),
        "budget_usd": args.budget_usd,
        "checker_instructions": {version: checker.instructions(policy) for version, policy in policies.items()},
        "statements": {version: checker.statements_for(policy) for version, policy in policies.items()},
        "predictions_commit": predictions_commit,
    }
    (out / "manifest.json").write_text(json.dumps(manifest.build(identity), indent=2), encoding="utf-8", newline="\n")
    print(
        f"Checker replay {_shown(out)}: {len(ready)} conversations with {args.model}, "
        f"reasoning {args.reasoning}, budget ${args.budget_usd:.2f}"
    )
    stopped = threading.Event()
    printing = threading.Lock()

    def one(item) -> Conversation | None:
        where, saved, scenario, policy = item
        if stopped.is_set():
            return None
        log = out / "requests" / f"{where.replace('/', '-')}.jsonl"
        model = RecordingAdapter(model_adapter(args.model, args.reasoning, role="checker", budget=budget), log)
        try:
            found = replay_try(saved, scenario, policy, model, where)
        except BudgetExceeded as stop:
            stopped.set()
            with printing:
                print(f"{where}  STOPPED (the budget or the provider's credit): {stop}")
            return None
        except ModelError as error:
            found = Conversation(where, scenario.id, [], [], [], error=str(error))
        with printing:
            added = f"; lines: {', '.join(found.added)}" if found.added else ""
            left = f"; STILL MISSING: {', '.join(found.still_missing)}" if found.still_missing else ""
            failed = f"; PROVIDER ERROR: {found.error}" if found.error else ""
            print(f"{where}  {len(found.answers)} answers{added}{left}{failed}")
        return found

    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            conversations = [found for found in pool.map(one, ready) if found is not None]
    finally:
        print(
            f"Spent about ${budget.spent_usd:.4f} in {budget.requests} attempts, retries included; of it "
            f"${budget.uncertain_usd:.4f} is the worst case of attempts whose charge is unknown; check the provider's "
            "usage page."
        )
    with (out / "conversations.jsonl").open("w", encoding="utf-8", newline="\n") as log:
        for found in conversations:
            record = asdict(found) | {
                "missed": found.missed,
                "rescued": found.rescued,
                "still_missing": found.still_missing,
                "extra": found.extra,
            }
            log.write(json.dumps(record, ensure_ascii=False) + "\n")
    verdict, rule = rule_check(conversations)
    counts = summary(conversations) | {
        "left_out": left_out,
        "stopped_before_the_end": stopped.is_set(),
        "decision_rule": {"met": verdict, "lines": rule},
        "by_run": {name: summary(found) for name, found in by_run(conversations).items()},
    }
    (out / "summary.json").write_text(json.dumps(counts, indent=2), encoding="utf-8", newline="\n")
    print(report(counts))
    print("\n".join(rule))
    if left_out:
        print(f"Left out: {len(left_out)} tries (listed in summary.json).")
    if stopped.is_set():
        print(f"Stopped before the end: {len(conversations)} of {len(ready)} conversations were checked.")
        return 2
    return 0


def recorded(line: str) -> Conversation:
    """A conversation as a paid replay saved it in conversations.jsonl."""
    record = json.loads(line)
    fields = {name: record[name] for name in ("where", "scenario", "required", "quality", "cited", "error")}
    return Conversation(**fields, answers=[Answer(**answer) for answer in record["answers"]])


def narrow(folder: Path) -> int:
    """The decision rule's narrowing, on a paid replay's saved reports; sends nothing."""
    saved_file = folder / "conversations.jsonl"
    if not saved_file.is_file():
        print(f"Not started: no {_shown(saved_file)}; give the folder of a paid replay.")
        return 1
    before = [recorded(line) for line in saved_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    silent = mostly_extra(before)
    scenarios, policies = all_scenarios(), {}
    after = []
    for found in before:
        if found.error:
            after.append(found)
            continue
        scenario = scenarios[found.scenario]
        policy = policies.setdefault(scenario.policy_version, load_policy_version(scenario.policy_version))
        saved = json.loads((RUNS / found.where / "result.json").read_text(encoding="utf-8"))
        after.append(replay_saved(saved, scenario, policy, found, frozenset(silent)))
    verdict_before, rule_before = rule_check(before)
    verdict_after, rule_after = rule_check(after)
    narrowed = {
        "silenced": [{"section": s, "case": c, "extra": n[0], "lines": n[1]} for (s, c), n in silent.items()],
        "before": summary(before) | {"decision_rule": {"met": verdict_before, "lines": rule_before}},
        "after": summary(after) | {"decision_rule": {"met": verdict_after, "lines": rule_after}},
        "after_by_run": {name: summary(found) for name, found in by_run(after).items()},
    }
    (folder / "narrowed.json").write_text(json.dumps(narrowed, indent=2), encoding="utf-8", newline="\n")
    print(f"Narrowed {_shown(folder)} on its saved reports; nothing sent.")
    if not silent:
        print("No pair of section and case had mostly extra lines: nothing is silenced.")
    for (section, case), (extra, every) in silent.items():
        print(f"Silenced: {section} as {case}, {extra} of its {every} lines extra.")
    print("Before:")
    print("\n".join(rule_before))
    print("After:")
    print(report(summary(after)))
    print("\n".join(rule_after))
    print(
        "The silenced pairs were chosen on these same reports: the narrowed result is development evidence. Whether "
        "it holds is shown by a run with the check wired in, and by a new unseen set."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    line_by_line()
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["narrow"]:
        if len(argv) != 2:
            print("Usage: python -m refund_agent.evaluation.checker_replay narrow RUN_FOLDER")
            return 1
        return narrow(Path(argv[1]))
    args = parse_args(argv)
    missing = [str(run) for run in args.runs if not run.is_dir()]
    if missing:
        print(f"Not started: no such run folder: {', '.join(missing)}")
        return 1
    tries = saved_tries(args.runs, args.configuration, set(args.scenarios.split(",")) - {""})
    ready, left_out = _loaded(tries, all_scenarios())
    if not ready or not any(answers_to_check(saved) for _, saved, _, _ in ready):
        print(f"Not started: no saved answer to check ({len(tries)} tries found, {len(left_out)} left out).")
        return 1
    if args.dry_run:
        dry_run(args, ready)
        return 0
    try:
        commit = check_ready(args)
    except NotReady as reason:
        print(f"Not started: {reason}")
        return 1
    return paid_run(args, ready, left_out, commit)


if __name__ == "__main__":
    sys.exit(main())
