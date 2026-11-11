"""The citation check end to end (plan change log, 2026-11-11): a whole scripted conversation through the runner, the
backend and the evaluator. The development copies of the v1.3 comparison fail when their `exceptions` or `scope` is
left out (test_held_out_v1_3_mock.py); with the check in the conversation, the section is shown again, and the reader
judges it as any other. A fake model plays the checker: nothing is sent."""

import pytest
from langgraph.checkpoint.postgres import PostgresSaver

from refund_agent import db as database
from refund_agent.agent.checker import CitationCheck
from refund_agent.agent.model import Say, ScriptedModel
from refund_agent.evaluation.customers import ScriptedCustomer
from refund_agent.evaluation.mock_scripts import MockRun
from refund_agent.evaluation.runner import run_scenario
from tests.acceptance.test_citation_check_graph import FakeChecker
from tests.acceptance.test_held_out_v1_3_mock import COPIES, CORRECT, NEEDS, POLICY


@pytest.fixture
def play(db):
    connections = []

    def run(scenario_id, mock, fake=None):
        app = db("app")
        connections.append(database.checkpoint_connection("app", app.url.database))
        scenario = COPIES[scenario_id]
        return run_scenario(
            scenario,
            ScriptedCustomer(scenario, mock.customer),
            ScriptedModel(mock.agent),
            owner=db("owner"),
            app=app,
            checkpointer=PostgresSaver(connections[-1]),
            policy=POLICY,
            configuration="A",
            citation_check=None if fake is None else CitationCheck(fake),
        )

    yield run
    for connection in connections:
        connection.close()


def left_out(scenario_id, section):
    """The correct conversation with the section's citation left out, and the words of the answer that gave it."""
    mock = CORRECT[scenario_id]
    said = next(step for step in mock.agent if isinstance(step, Say) and section in step.text)
    agent = tuple(Say(step.text.replace(f" ({section})", "")) if step is said else step for step in mock.agent)
    return MockRun(agent=agent, customer=mock.customer), said.text.split(" (")[0][:40]


@pytest.mark.parametrize("checked", [False, True], ids=["without the check", "with the check"])
@pytest.mark.parametrize(
    ("scenario_id", "section"), [("H441", "refund-policy/v2/exceptions"), ("H432", "refund-policy/v2/scope")]
)
def test_a_section_left_out_fails_without_the_check_and_is_shown_again_with_it(play, scenario_id, section, checked):
    assert (scenario_id, section) in NEEDS
    mock, words = left_out(scenario_id, section)
    fake = FakeChecker({words: {section.rsplit("/", 1)[1]: "refusal"}}) if checked else None
    result = play(scenario_id, mock, fake)
    # The rest of the conversation is the correct one's: the refund paid, nothing refused, nothing else failed.
    assert (result.system_error, result.refusals) == (None, []), result.refusals
    lines = [m for m in result.messages if m.get("checker_line")]
    if not checked:
        assert lines == [] and result.verdict.names("failed") == [f"cites:{section}"], result.verdict.report()
        return
    assert len(lines) == 1 and lines[0]["text"].endswith(f"({section}).")
    assert result.verdict.names("failed") == [], result.verdict.report()
    assert result.verdict.item(f"cites:{section}").status == "pending"  # shown: the reader judges the words
