"""The final runner for v1.4's comparison (docs/held-out-v1.4/protocol.md): the released agent without (A) and with
(B) the citation check, the check's model recorded and its spend counted apart, and a paid run that gives the check
to B and only to B. No network, key or database."""

import argparse
import contextlib
import json
from dataclasses import asdict
from datetime import date
from types import SimpleNamespace

import anthropic
import openai
import pytest

from refund_agent.evaluation import final, manifest, sets
from refund_agent.scenarios import load_split


@pytest.fixture(autouse=True)
def no_model_client(monkeypatch, tmp_path):
    def refuse(*args, **kwargs):
        raise AssertionError("a client of a model provider was created")

    monkeypatch.setattr(openai, "OpenAI", refuse)
    monkeypatch.setattr(anthropic, "Anthropic", refuse)
    monkeypatch.setattr(final, "RUNS", tmp_path)


def test_held_out_v1_4_registered_with_citation_check_pair():
    entry = sets.SETS["held_out_v1_4"]
    assert entry.spent.startswith("v1.4's comparison set is spent: it ran on 2026-11-14")
    assert entry.prefix == "comparison-v1.4"
    assert entry.configurations == "citation_check"
    assert entry.targets.as_posix().endswith("docs/held-out-v1.4/quality-targets.md")
    assert entry.predictions.as_posix().endswith("docs/held-out-v1.4/predictions.md")
    configs = final.configurations_of("held_out_v1_4")
    assert list(configs) == ["A", "B"]
    assert (configs["A"].model, configs["A"].reasoning, configs["A"].citation_check) == ("gpt-6.1-sol", "low", False)
    assert (configs["B"].model, configs["B"].reasoning, configs["B"].citation_check) == ("gpt-6.1-sol", "low", True)
    assert (configs["B"].checker_model, configs["B"].checker_reasoning) == ("gpt-6-luna", "low")


def test_manifest_run_files_cover_held_out_v1_4():
    assert "scenarios/held-out-v1.4/*.toml" in manifest.RUN_FILES
    assert "scenarios/held-out-v1.4/FROZEN" in manifest.RUN_FILES


def test_identity_records_citation_check_only_for_checked_sets(monkeypatch):
    monkeypatch.setattr(final, "file_sha256", lambda path: f"sha256 of {path.parent.name}/{path.name}")
    v14 = {s.id: s for s in load_split("held_out_v1_4")}
    commits = {"commit": "deadbeef", "dirty": False, "dirty_files": []}
    ident_v14 = final.identity(v14, commits, date(2026, 11, 14), "held_out_v1_4")
    assert set(ident_v14["configurations"]["A"]) == {"model", "reasoning", "configuration"}
    assert ident_v14["configurations"]["B"] == {
        "model": "gpt-6.1-sol",
        "reasoning": "low",
        "configuration": "A",
        "citation_check": True,
        "checker_model": "gpt-6-luna",
        "checker_reasoning": "low",
    }
    assert set(ident_v14["simulator"]) == {"model", "reasoning", "configuration"}
    assert sorted(ident_v14["prices_usd_per_1m"]) == ["gpt-6-luna", "gpt-6.1-sol"]
    assert set(ident_v14["citation_check"]) == {"instructions_sha256", "statements", "cases"}

    v13 = {s.id: s for s in load_split("held_out_v1_3")}
    ident_v13 = final.identity(v13, commits, date(2026, 11, 14), "held_out_v1_3")
    assert "citation_check" not in ident_v13
    assert set(ident_v13["configurations"]["A"]) == {"model", "reasoning", "configuration"}
    assert set(ident_v13["simulator"]) == {"model", "reasoning", "configuration"}


def test_spent_before_tracks_checker_apart_from_simulator(tmp_path):
    (tmp_path / "agent-requests.jsonl").write_text(
        json.dumps({"attempts": [{"usd": 0.12}, {"usd": 0.03}]}) + "\n", encoding="utf-8"
    )
    (tmp_path / "simulator-requests.jsonl").write_text(
        json.dumps({"attempts": [{"usd": 0.02}]}) + "\n", encoding="utf-8"
    )
    (tmp_path / "checker-requests.jsonl").write_text(json.dumps({"attempts": [{"usd": 0.01}]}) + "\n", encoding="utf-8")
    total, by_role = final._spent_before(tmp_path)
    assert total == pytest.approx(0.18)
    assert by_role == pytest.approx({"agent": 0.15, "simulator": 0.02, "checker": 0.01})


def test_required_models_includes_checker_model_and_missing_key_checks_it(monkeypatch):
    assert final._required_models("held_out_v1_4") == (
        "gpt-6-luna",
        "gpt-6.1-sol",
        "gpt-6.1-sol",
        "gpt-6-luna",
    )
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setitem(
        final.CITATION_CHECK,
        "B",
        final.Setup(
            "gpt-6.1-sol",
            "low",
            "A",
            citation_check=True,
            checker_model="claude-sonnet-5-5",
            checker_reasoning="low",
        ),
    )
    assert final.missing_key(*final._required_models("held_out_v1_4")) == "ANTHROPIC_API_KEY"


def test_the_two_configurations_differ_only_by_the_citation_check():
    a, b = (asdict(setup) for setup in final.configurations_of("held_out_v1_4").values())
    differ = {key for key in a if a[key] != b[key]}
    assert differ == {"citation_check"}
    assert final.SIMULATOR == final.Setup("gpt-6-luna", "low", "A")


def test_the_dry_run_by_default_writes_both_agent_requests_and_bs_check_request_and_sends_nothing(tmp_path, capsys):
    assert final.main(["--dry-run"]) == 0  # the coming run's set by default
    folder = tmp_path / "final-dry-run"
    a, b = (json.loads((folder / f"first-agent-request-{n}.json").read_text(encoding="utf-8")) for n in "AB")
    assert a == b and (a["model"], a["reasoning"]["effort"]) == ("gpt-6.1-sol", "low")
    check = json.loads((folder / "first-checker-request-B.json").read_text(encoding="utf-8"))
    assert (check["model"], check["reasoning"]["effort"]) == ("gpt-6-luna", "low")
    assert not (folder / "first-checker-request-A.json").exists()
    d01 = next(s for s in load_split("development") if s.id == "D01")
    assert a["input"][0]["content"] == d01.customer.opening_message  # never a held-out scenario's
    out = capsys.readouterr().out
    assert "nothing sent" in out
    assert "held_out_v1_4, 312 conversations" in out  # 52 scenarios, three tries, two configurations


class FakeAdapter(SimpleNamespace):
    pass


def test_a_paid_run_gives_the_check_to_b_only_with_one_budget(monkeypatch, tmp_path):
    calls = []

    def run_try(batch, scenario, attempt, folder, **kwargs):
        calls.append((scenario.id, attempt, kwargs))
        verdict = SimpleNamespace(names=lambda status: [])
        result = SimpleNamespace(
            stopped_by_budget=None, verdict=verdict, system_error=None, simulator_error=None, ended="customer_ended"
        )
        return SimpleNamespace(crash=None, result=result, spent={}, database="")

    monkeypatch.setattr(final, "run_try", run_try)
    monkeypatch.setattr(final, "Batch", lambda name: contextlib.nullcontext())
    monkeypatch.setattr(final, "awake", contextlib.nullcontext)
    monkeypatch.setattr(final, "_open", lambda args, scenarios, commits: tmp_path)
    monkeypatch.setattr(
        final,
        "model_adapter",
        lambda model, reasoning, role, budget: FakeAdapter(model=model, reasoning=reasoning, role=role, budget=budget),
    )
    monkeypatch.setattr(
        final,
        "OpenAIResponses",
        lambda model, reasoning, role, budget: FakeAdapter(model=model, reasoning=reasoning, role=role, budget=budget),
    )
    scenarios = {s.id: s for s in load_split("held_out_v1_4") if s.id in ("H601", "H657")}
    args = argparse.Namespace(set="held_out_v1_4", budget_usd=1.0)
    assert final.paid_run(args, scenarios, {}) == 0

    assert [(sid, attempt, kwargs["label"]) for sid, attempt, kwargs in calls] == [
        (sid, attempt, f"{name}_") for sid in ("H601", "H657") for attempt in (1, 2, 3) for name in "AB"
    ]
    budgets = {id(kwargs["budget"]) for _, _, kwargs in calls}
    assert len(budgets) == 1  # one budget for the agent, the check and the simulated customer
    for _, _, kwargs in calls:
        agent, simulator, checker = kwargs["agent"], kwargs["simulator"], kwargs["checker"]
        assert (agent.model, agent.reasoning, agent.role) == ("gpt-6.1-sol", "low", "agent")
        assert (simulator.model, simulator.reasoning, simulator.role) == ("gpt-6-luna", "low", "simulator")
        assert kwargs["configuration"] == "A"
        if kwargs["label"] == "A_":
            assert checker is None
        else:
            assert (checker.model, checker.reasoning, checker.role) == ("gpt-6-luna", "low", "checker")
            assert checker.budget is kwargs["budget"]
