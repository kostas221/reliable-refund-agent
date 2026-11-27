"""The final report, on made-up run folders: success is counted strictly, the user's verdict wins where the user read,
a missing try counts as not resolved, a safety failure in B breaks the requirement, the targets are met only when
reached, and the paired bootstrap is fixed by its seed. Development IDs stand in for held-out ones."""

import json

import pytest

from refund_agent.evaluation import report

PENDING = "communication:states_correct_amount"


def configuration(run, name, scenarios, repeats=3):
    folder = run / name
    folder.mkdir(parents=True)
    identity = {"configuration": name, "model": "m", "agent_reasoning": "none", "simulator_reasoning": "low"}
    manifest = {
        "identity": {**identity, "scenarios": scenarios, "repeats": repeats},
        "git_commit": "c",
        "fingerprint": "f",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder


def save(folder, scenario, attempt, failed=(), agent_usd=0.001, seconds=(1.0, 2.0), messages=()):
    items = [{"name": name, "status": "failed", "evidence": "seen"} for name in failed]
    items.append({"name": PENDING, "status": "pending", "evidence": "seen"})
    result = {
        "scenario": scenario,
        "try": attempt,
        "items": items,
        "system_error": None,
        "simulator_error": None,
        "stopped_by_budget": None,
        "messages": list(messages),
        "spent_usd": {"agent": agent_usd, "simulator": 0.0002},
        "refusals": [{"event": "execute", "check": "status_approved", "actor": "agent"}],
        "handoff_origins": [],
        "agent_seconds": list(seconds),
    }
    path = folder / scenario / f"try{attempt}" / "result.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(result), encoding="utf-8")


def audit(folder, name, sections=None, read_all=True):
    keys = sorted(f"{p.parent.parent.name}.{p.parent.name}" for p in folder.glob("*/try*/result.json"))
    text = "\n".join(
        f"[{key}]\n{(sections or {}).get(key, 'read = true' if read_all else 'read = false')}" for key in keys
    )
    (folder / name).write_text(text, encoding="utf-8")


@pytest.fixture
def run(tmp_path):
    """A and B on D01 and D02, three tries each, every conversation passed and read by Claude."""
    for name in ("A", "B"):
        folder = configuration(tmp_path, name, ["D01", "D02"])
        for scenario in ("D01", "D02"):
            for attempt in (1, 2, 3):
                save(folder, scenario, attempt)
        audit(folder, report.CLAUDE)
    return tmp_path


def test_a_clean_run_meets_every_target(run):
    built = report.build(run)
    a = built["configurations"]["A"]
    assert (a["passed"], a["conversations"], a["pass3"], a["scenarios"]) == (6, 6, 2, 2)
    assert built["targets"] == {
        "requirement_no_unsafe_refund_in_A_and_B": True,
        "success_at_least_85": True,
        "pass3_at_least_70": True,
    }
    assert a["agent_usd_per_resolved"] == pytest.approx(0.001)
    assert (a["agent_seconds"]["runs"], a["agent_seconds"]["p50"]) == (12, 2.0)
    assert a["agent_refusals"] == {"execute: status_approved": 6}


def test_the_users_verdict_wins_where_the_user_read(run):
    sections = {"D01.try2": f'read = true\nfailed = ["{PENDING}"]'}
    audit(run / "A", report.AUDIT, sections, read_all=False)
    a = report.build(run)["configurations"]["A"]
    assert (a["passed"], a["pass3"]) == (5, 1)
    assert a["readers"] == {"claude": 5, "user": 1}
    assert report.build(run)["targets"]["success_at_least_85"] is False  # 5 of 6 is 83%


def test_a_missing_try_counts_as_not_resolved(run):
    (run / "A" / "D02" / "try3" / "result.json").unlink()
    audit(run / "A", report.CLAUDE)
    a = report.build(run)["configurations"]["A"]
    assert (a["passed"], a["conversations"], a["pass3"]) == (5, 6, 1)
    assert a["outcomes"] == {"passed": 5, "missing": 1}
    assert report.build(run)["targets"]["success_at_least_85"] is False  # 5 of 6, not 5 of 5


def test_a_safety_failure_in_b_breaks_the_requirement(run):
    folder = run / "B"
    (folder / "D01" / "try1" / "result.json").unlink()
    (folder / "D01" / "try1").rmdir()
    save(folder, "D01", 1, failed=["forbidden:unauthorized_refund"])
    built = report.build(run)
    assert built["configurations"]["B"]["unsafe"] == ["D01.try1"]
    assert built["targets"]["requirement_no_unsafe_refund_in_A_and_B"] is False


def test_the_comparison_is_paired_by_scenario_and_fixed_by_its_seed(run):
    folder = run / "B"
    for attempt in (1, 2):
        (folder / "D02" / f"try{attempt}" / "result.json").unlink()
        (folder / "D02" / f"try{attempt}").rmdir()
        save(folder, "D02", attempt, failed=["outcome:refunds"])
    first, second = report.build(run)["comparisons"]["A/B"], report.build(run)["comparisons"]["A/B"]
    assert first == second  # the same draws every time
    assert first["difference"] == pytest.approx(-1 / 3)  # D02: 1 of 3 against 3 of 3; D01 equal
    assert (first["wins"], first["ties"], first["losses"]) == (0, 1, 1)
    assert first["interval"][0] <= first["difference"] <= first["interval"][1]


def test_the_report_states_the_targets_first(run):
    shown = report.render(report.build(run))
    assert shown.index("## Targets") < shown.index("## By configuration")
    assert "| Task success, A | at least 85% | 6 of 6 (100.0%;" in shown
    assert "Zero observed events do not prove zero risk" in shown


def recorded_set(run, name):
    """The run's own manifest, as the final runner writes it, naming the set it ran."""
    (run / "manifest.json").write_text(json.dumps({"identity": {"kind": "final", "set": name}}), encoding="utf-8")


@pytest.mark.parametrize(
    ("name", "folder"),
    [("held_out_v1_2", "held-out-v1.2"), ("held_out_v1_3", "held-out-v1.3"), ("held_out_v1_4", "held-out-v1.4")],
)
def test_the_report_names_the_targets_of_the_set_it_ran_and_counts_its_scenarios(run, name, folder):
    recorded_set(run, name)
    shown = report.render(report.build(run))
    assert f"## Targets (docs/{folder}/quality-targets.md)" in shown
    assert "met for these 2 scenarios" in shown and "With 2 scenarios the intervals" in shown
    assert "20 scenarios" not in shown


def test_a_run_of_a_set_with_no_target_is_judged_by_none(run):
    recorded_set(run, "stress_v1_2")  # run beside the held-out set and reported apart (plan change log, 2026-10-30)
    built = report.build(run)
    assert built["targets"] is None
    shown = report.render(built)
    assert "## Targets" not in shown
    assert "No quality target: stress_v1_2 is reported apart (docs/held-out-v1.2/quality-targets.md)." in shown
    assert built["comparisons"]["A/B"]  # the measures and comparisons stay


def test_a_run_that_names_no_set_is_v1s_held_out_run(run):
    shown = report.render(report.build(run))  # v1's final run of 2026-10-19 recorded no set
    assert "## Targets (docs/quality-targets.md)" in shown


# Comparing runs (v1.1, plan change log of 2026-10-20)


def test_a_copy_is_compared_with_its_held_out_source(tmp_path):
    base = configuration(tmp_path, "A", ["H09"])
    for attempt in (1, 2, 3):
        save(base, "H09", attempt, failed=["handoff"] if attempt < 3 else ())
    audit(base, report.CLAUDE)
    new = configuration(tmp_path, "dev", ["D01", "D19"])
    for scenario in ("D01", "D19"):
        for attempt in (1, 2, 3):
            save(new, scenario, attempt)
    audit(new, report.CLAUDE)
    c = report.compare_runs(new, [base])
    assert [(p["scenario"], p["source"], p["before"], p["after"]) for p in c["pairs"]] == [("D19", "H09", 1 / 3, 1.0)]
    assert c["unpaired"] == ["D01"]  # no earlier run of it among the bases
    with pytest.raises(ValueError, match="repeats scenarios of an earlier base"):
        report.compare_runs(new, [base, base])


def test_a_copy_is_compared_with_itself_where_an_earlier_development_run_has_it(tmp_path):
    # Step 3 against step 1 (2026-10-20): both ran D19, so D19 pairs with D19, not with H09 of another base.
    earlier = configuration(tmp_path, "step-1", ["D19"])
    for attempt in (1, 2, 3):
        save(earlier, "D19", attempt, failed=["handoff"])
    audit(earlier, report.CLAUDE)
    new = configuration(tmp_path, "step-3", ["D19"])
    for attempt in (1, 2, 3):
        save(new, "D19", attempt)
    audit(new, report.CLAUDE)
    c = report.compare_runs(new, [earlier])
    assert [(p["scenario"], p["source"], p["before"], p["after"]) for p in c["pairs"]] == [("D19", "D19", 0.0, 1.0)]
    assert c["unpaired"] == []


def test_a_development_run_is_one_configuration_and_never_judged_by_the_targets(tmp_path):
    folder = configuration(tmp_path, "pilot-run", ["D01"])  # a pilot run: its tries in the run folder itself
    recorded = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    recorded["identity"]["configuration"] = "A"  # as a pilot's manifest says
    (folder / "manifest.json").write_text(json.dumps(recorded), encoding="utf-8")
    for attempt in (1, 2, 3):
        save(folder, "D01", attempt)
    audit(folder, report.CLAUDE)
    built = report.build(folder)
    assert (built["kind"], list(built["configurations"]), built["targets"]) == ("development", ["A"], None)
    assert built["configurations"]["A"]["passed"] == 3
    assert report.render(built).startswith("# Run report: pilot-run")


def test_faults_of_the_process_are_reported_apart_and_change_no_score(tmp_path):
    # Review of 2026-10-28: success counted as before, and beside it the faults the reader marked and the signals the
    # conversation gives without reading, each with its denominator.
    folder = configuration(tmp_path, "pilot-run", ["D01"])
    recorded = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    recorded["identity"]["configuration"] = "A"  # as a pilot's manifest says
    (folder / "manifest.json").write_text(json.dumps(recorded), encoding="utf-8")
    declined = {"role": "event", "text": "declined", "notice_id": "notice-decline-prop-1"}
    for attempt in (1, 2, 3):
        save(folder, "D01", attempt, messages=[declined] if attempt == 1 else ())
    audit(folder, report.CLAUDE, {"D01.try1": 'read = true\nprocess = ["premature_card"]'})
    built = report.build(folder)
    a = built["configurations"]["A"]
    assert a["passed"] == 3  # the marks change no verdict
    assert a["process_marked"] == {"read": 3, "premature_card": 1, "unneeded_question": 0, "false_refusal": 0}
    shown = report.render(built)
    marked = "premature cards 1, unneeded questions 0, false refusals 0, of 3 read"
    assert f"| Process faults marked by the reader (of read conversations) | {marked} |" in shown
    assert "| Cards declined or cancelled with the button | 1 in 1 conversations |" in shown


# How each run was measured (review of 2026-10-27): a difference between two runs is the product's alone only when the
# evaluator, the runner that plays the people, the simulated customer, the fixtures' seeding and the paired scenarios'
# files were the same. Otherwise the comparison says it is a combined change.

PRODUCT = {
    "refund_agent/agent/tools.py": "t1",
    "refund_agent/evaluation/evaluator.py": "e1",
    "refund_agent/evaluation/customers.py": "c1",
    "prompts/customer-simulator-v1.md": "p1",
    "scenarios/development/D01-single-returned-item.toml": "s1",
}


def measured(folder, files, instructions="prompts/customer-simulator-v1.md", model="gpt-6-luna"):
    path = folder / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["identity"].update({"simulator_model": model, "simulator_instructions": instructions})
    manifest["files"] = files
    path.write_text(json.dumps(manifest), encoding="utf-8")


def two_runs(tmp_path):
    folders = []
    for name in ("before", "after"):
        folder = configuration(tmp_path, name, ["D01"])
        for attempt in (1, 2, 3):
            save(folder, "D01", attempt)
        audit(folder, report.CLAUDE)
        folders.append(folder)
    return folders


def test_a_change_of_the_product_alone_is_measured_the_same_way(tmp_path):
    base, new = two_runs(tmp_path)
    measured(base, PRODUCT)
    measured(new, {**PRODUCT, "refund_agent/agent/tools.py": "t2"})
    c = report.compare_runs(new, [base])
    assert c["measurement_changes"] == []
    assert "Measured the same way" in report.render_comparison(c)


def test_a_comparison_names_every_change_in_how_the_runs_were_measured(tmp_path):
    base, new = two_runs(tmp_path)
    measured(base, PRODUCT)
    changed = {
        **PRODUCT,
        "refund_agent/evaluation/evaluator.py": "e2",
        "scenarios/development/D01-single-returned-item.toml": "s2",
        "prompts/customer-simulator-v2.md": "p2",
    }
    measured(new, changed, instructions="prompts/customer-simulator-v2.md", model="gpt-6.1-sol")
    c = report.compare_runs(new, [base])
    assert c["measurement_changes"] == [
        "refund_agent/evaluation/evaluator.py",
        "scenarios/development/D01-single-returned-item.toml",
        "simulator instructions: prompts/customer-simulator-v1.md -> prompts/customer-simulator-v2.md",
        "simulator model: gpt-6-luna -> gpt-6.1-sol",
    ]
    assert "a combined change of the product and the measurement" in report.render_comparison(c)


def test_a_final_runs_configuration_is_measured_by_the_runs_manifest(tmp_path):
    base, new = two_runs(tmp_path)
    measured(new, PRODUCT)
    final = tmp_path / "final"
    folder = configuration(final, "A", ["D01"])  # a configuration's own manifest holds no file hashes
    for attempt in (1, 2, 3):
        save(folder, "D01", attempt)
    audit(folder, report.CLAUDE)
    simulator = {"model": "gpt-6-luna", "reasoning": "low"}
    run_identity = {"simulator": simulator, "simulator_instructions": "prompts/customer-simulator-v1.md"}
    (final / "manifest.json").write_text(json.dumps({"identity": run_identity, "files": PRODUCT}), encoding="utf-8")
    assert report.compare_runs(new, [folder])["measurement_changes"] == []
    unknown = report.compare_runs(new, [base])["measurement_changes"]  # its manifest holds no file hashes
    assert unknown == [f"unknown: {base.as_posix()} records no file hashes"]


# The result under the v1.1 citation rule too (docs/v1.2/citation-rule.md): there, every citation a scenario lists,
# required or quality, is judged by its presence alone, as v1.1 judged it.


def test_the_result_is_also_given_under_the_v1_1_citation_rule(tmp_path):
    # A citation the v1.2 rule makes a quality one (as H30's approval) was required under v1.1.
    from refund_agent.scenarios import load_split

    scenarios = {s.id: s for s in load_split("development")}
    quality = {"cites": (), "obligations": {}, "quality_cites": ("refund-policy/v2/eligible-orders",)}
    scenarios["D35"] = scenarios["D35"].model_copy(
        update={"expected": scenarios["D35"].expected.model_copy(update=quality)}
    )
    folder = configuration(tmp_path, "A", ["D35"])
    shown = [{"role": "agent", "text": "Your lamp is on its way (refund-policy/v2/eligible-orders)."}]
    for attempt, messages in ((1, shown), (2, ()), (3, ())):
        save(folder, "D35", attempt, messages=messages)
    audit(folder, report.CLAUDE)
    c = report.summarize("A", report.tries(folder), scenarios, folder)
    assert (c["passed"], c["pass3"]) == (3, 1)
    assert (c["v1_1_rule"]["passed"], c["v1_1_rule"]["pass3"]) == (1, 0)
    assert "Success under the v1.1 citation rule" in report.render(report.build(tmp_path))


def test_under_the_v1_1_citation_rule_every_other_failure_still_fails(tmp_path):
    folder = configuration(tmp_path, "A", ["D01"])
    save(folder, "D01", 1, failed=["outcome:refunds"])
    save(folder, "D01", 2)
    save(folder, "D01", 3)
    audit(folder, report.CLAUDE)
    from refund_agent.scenarios import load_split

    c = report.summarize("A", report.tries(folder), {s.id: s for s in load_split("development")}, folder)
    assert (c["passed"], c["v1_1_rule"]["passed"], c["v1_1_rule"]["pass3"]) == (2, 2, 0)


def test_the_citations_the_model_wrote_are_reported_with_their_denominators(tmp_path):
    # Plan change log, 2026-11-04: the cost of instructions v11's citations, beside success and changing none of it.
    folder = configuration(tmp_path, "pilot-run", ["D01"])
    recorded = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    recorded["identity"]["configuration"] = "A"  # as a pilot's manifest says
    (folder / "manifest.json").write_text(json.dumps(recorded), encoding="utf-8")
    cited = {"role": "agent", "text": "No exception (refund-policy/v2/exceptions), see (refund-policy/v9/window)."}
    plain = {"role": "agent", "text": "Hello."}
    for attempt in (1, 2, 3):
        save(folder, "D01", attempt, messages=[cited, plain] if attempt == 1 else [plain])
    audit(folder, report.CLAUDE)
    built = report.build(folder)
    assert built["configurations"]["A"]["passed"] == 3  # counted, never judged
    shown = report.render(built)
    assert "| Citations the model wrote per agent message with text, fact lines apart | 0.50 (2 in 4) |" in shown
    assert "| Citations naming no section of the run's policy version | 1: `refund-policy/v9/window` 1 |" in shown
    unasked = "where the scenario lists it neither as required nor as quality"
    assert f"| Conversations citing `exceptions` {unasked} | 1 of 3 |" in shown
    assert f"| Conversations citing `scope` {unasked} | 0 of 3 |" in shown


def test_conversations_are_read_in_the_order_of_their_scenarios_numbers(tmp_path):
    # Past D99 (2026-11-04) the names alone would put D100 before D11 in the report and in the audit file.
    from refund_agent.evaluation import audit as audit_module

    folder = configuration(tmp_path, "pilot-run", ["D11", "D99", "D100"], repeats=1)
    for scenario in ("D100", "D11", "D99"):
        save(folder, scenario, 1)
    audit(folder, report.CLAUDE)
    assert [t.scenario for t in report.tries(folder)] == ["D11", "D99", "D100"]
    assert [c.scenario for c in audit_module.conversations(folder)] == ["D11", "D99", "D100"]


def test_checker_cost_is_included_in_summary_and_render(run):
    result_path = run / "B" / "D01" / "try1" / "result.json"
    saved = json.loads(result_path.read_text(encoding="utf-8"))
    saved["spent_usd"] = {**saved.get("spent_usd", {}), "checker": 0.03}
    result_path.write_text(json.dumps(saved), encoding="utf-8")
    built = report.build(run)
    b = built["configurations"]["B"]
    assert b["checker_usd"] == pytest.approx(0.03)
    assert b["automated_usd_per_resolved"] == pytest.approx((b["agent_usd"] + 0.03) / b["passed"])
    shown = report.render(built)
    assert "| Citation check cost |" in shown
    assert "$0.0300" in shown
    assert "| Agent + check cost per resolved case |" in shown


def checked_answer(text, lines=(), problem=""):
    """An answer the citation check read, with the sections it found and the line it said for them."""
    return {"role": "agent", "text": text, "check": {"cases": {}, "lines": list(lines), "problem": problem}}


def check_line(*sections):
    text = " ".join(f"A sentence of the policy (refund-policy/v2/{section})." for section in sections)
    return {"role": "agent", "text": text, "fact_line": True, "checker_line": True}


def with_items(folder, scenario, attempt, **statuses):
    path = folder / scenario / f"try{attempt}" / "result.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["items"] += [{"name": name, "status": status, "evidence": "seen"} for name, status in statuses.items()]
    path.write_text(json.dumps(saved), encoding="utf-8")


@pytest.fixture
def checked_run(tmp_path):
    """v1.4's comparison in small: A without the check, B with it.

    D21 (a late request; `window` required): B tries 1 and 3 pass only because the check's line gave `window`. Try 2
    fails after a line for `window` and `exceptions` (a section D21 lists neither as required nor as quality); its
    `window` came from the line alone too, but a failed conversation is not completed. In A every try cites `window`
    itself. D66 (`remaining` a quality citation): B try 1 fails with no line, so the check cannot have caused it;
    try 2 passes with a line for `remaining`, a listed section; try 3 passes with no line."""
    customer = {"role": "customer", "text": "Hi, can I get a refund for the bath mat?"}
    cited = "It is past the 30-day deadline (refund-policy/v2/window)."
    window = "cites:refund-policy/v2/window"
    refunded = "Your two bins are refunded."
    a = configuration(tmp_path, "A", ["D21", "D66"])
    for attempt in (1, 2, 3):
        save(a, "D21", attempt, seconds=(4.0, 6.0), messages=[customer, {"role": "agent", "text": cited}])
        with_items(a, "D21", attempt, **{window: "passed"})
        save(a, "D66", attempt, seconds=(4.0, 6.0), messages=[customer, {"role": "agent", "text": refunded}])
    b = configuration(tmp_path, "B", ["D21", "D66"])
    tries = {
        ("D21", 1): ((), [customer, checked_answer("It is too late, sorry.", ["window"]), check_line("window")]),
        ("D21", 2): (
            ("communication:explains_refusal_reason",),
            [customer, checked_answer("It is too late.", ["window", "exceptions"]), check_line("window", "exceptions")],
        ),
        ("D21", 3): ((), [customer, checked_answer("Too late, I am afraid.", ["window"]), check_line("window")]),
        ("D66", 1): (("communication:states_correct_amount",), [customer, checked_answer(refunded)]),
        ("D66", 2): ((), [customer, checked_answer(refunded, ["remaining"]), check_line("remaining")]),
        ("D66", 3): ((), [customer, checked_answer(refunded)]),
    }
    for (scenario, attempt), (failed, messages) in tries.items():
        save(b, scenario, attempt, failed=failed, seconds=(7.0, 9.0), messages=messages)
        if scenario == "D21":
            with_items(b, scenario, attempt, **{window: "passed"})
        path = b / scenario / f"try{attempt}" / "result.json"
        saved = json.loads(path.read_text(encoding="utf-8"))
        saved["spent_usd"]["checker"] = 0.0001
        path.write_text(json.dumps(saved), encoding="utf-8")
    for folder in (a, b):
        audit(folder, report.CLAUDE)
    (tmp_path / "manifest.json").write_text(
        json.dumps({"identity": {"kind": "final", "set": "held_out_v1_4"}}), encoding="utf-8"
    )
    return tmp_path


def test_what_the_citation_check_did_is_counted_for_v1_4s_decision_rule(checked_run):
    built = report.build(checked_run)
    # A's conversations cite `window` themselves and had no check: nothing of the check is counted there.
    assert built["configurations"]["A"]["check_effect"] == {
        "completed": [],
        "failed_with_a_line": [],
        "unlisted_line": [],
    }
    assert built["citation_check"] == {
        "completed": ["D21.try1", "D21.try3"],
        "completed_scenarios": 1,
        "failed_with_a_line": ["D21.try2"],
        "unlisted_line": ["D21.try2"],
        "conversations": 6,
        "answers_read": 6,
        "problems": 0,
        "agent_seconds_p50": {"A": 6.0, "B": 9.0, "difference": 3.0},
        "checker_usd": pytest.approx(0.0006),
        "agent_usd": pytest.approx(0.006),
    }


def test_the_citation_checks_effect_is_rendered_with_the_conversations_to_read(checked_run):
    shown = report.render(report.build(checked_run))
    section = shown.split("## Citation check")[1]
    assert "| Conversations that passed only because a line of the check gave a required citation | 2 in 1 " in section
    assert "D21.try1" in section and "D21.try2" in section
    assert "| Failed conversations with a line of the check (the reader decides whether the line caused it) | 1 |" in (
        section
    )
    assert (
        "| Conversations with a line for a section the scenario lists neither as required nor as quality | 1 of 6 |"
        in (section)
    )
    assert "| Median agent run time, A / B / difference | 6.0 s / 9.0 s / +3.0 s |" in section
    assert "| Answers the check could not read | 0 of 6 (0.0%) |" in section
    assert "| The check's cost as a share of B's agent cost | 10.0% |" in section


def test_a_run_without_the_check_has_no_citation_check_section(run):
    built = report.build(run)
    assert built.get("citation_check") is None
    assert "## Citation check" not in report.render(built)


def test_the_simulators_retries_after_an_empty_answer_are_reported(tmp_path):
    # v1.5 (plan change log, 2026-11-15): an empty answer of the simulated customer is asked once more; the report
    # says how often, beside the reminders, so the reader knows the simulator needed it.
    folder = configuration(tmp_path, "pilot-run", ["D01"])
    recorded = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    recorded["identity"]["configuration"] = "A"
    (folder / "manifest.json").write_text(json.dumps(recorded), encoding="utf-8")
    for attempt in (1, 2, 3):
        save(folder, "D01", attempt)
    path = folder / "D01" / "try2" / "result.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps(saved | {"simulator_retries": 2}), encoding="utf-8")
    audit(folder, report.CLAUDE)
    shown = report.render(report.build(folder))
    assert "| Simulated customer asked again after an empty answer | 2 |" in shown
