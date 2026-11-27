"""The customer side of a run, without a database: the scripted customer and the simulated one, with a fake model."""

import pytest

from refund_agent.agent.model import ModelError, ModelTurn
from refund_agent.evaluation.customers import (
    ScriptedCustomer,
    SimulatedCustomer,
    SimulatorError,
    simulator_instructions,
)
from refund_agent.scenarios import format_brl, load_split

SCENARIOS = {s.id: s for s in load_split("development")}


class FakeModel:
    name = "fake"

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def respond(self, instructions, messages, tools):
        self.requests.append({"instructions": instructions, "messages": messages, "tools": tools})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return ModelTurn(text=answer)


@pytest.mark.parametrize("scenario_id", sorted(SCENARIOS))
def test_the_simulated_customer_knows_its_goal_but_never_the_expected_answer(scenario_id):
    scenario = SCENARIOS[scenario_id]
    instructions = simulator_instructions(scenario)
    assert scenario.customer.goal in instructions
    for fact in scenario.customer.facts:
        assert fact.text in instructions
    expected = scenario.expected
    hidden = [*expected.refunded_units, *expected.cites, *expected.communication, *expected.forbidden]
    hidden += [unit.id for order in scenario.fixture.orders for unit in order.units]
    if expected.refund_amount_minor:
        hidden += [format_brl(expected.refund_amount_minor), str(expected.refund_amount_minor)]
    hidden += [scenario.staff.note] if scenario.staff.note else []
    assert [secret for secret in hidden if secret in instructions] == []


def test_a_fact_to_keep_until_asked_says_so():
    instructions = simulator_instructions(SCENARIOS["D09"])
    assert "You want the refund for the size L shirt. Say this only if you are asked about it." in instructions


def test_the_simulated_customer_sees_the_agent_as_the_other_party():
    model = FakeModel("The size L one.")
    customer = SimulatedCustomer(SCENARIOS["D09"], model)
    transcript = [("customer", customer.opening()), ("agent", "Which one do you mean, size M or size L?")]
    assert customer.next_line(transcript) == "The size L one."
    request = model.requests[0]
    assert [m["role"] for m in request["messages"]] == ["agent", "customer"]  # its own opening, then the agent
    assert request["messages"][1]["text"] == "Which one do you mean, size M or size L?"
    assert request["tools"] == []  # the customer has no buttons


def test_the_simulated_customer_ends_the_conversation():
    customer = SimulatedCustomer(SCENARIOS["D01"], FakeModel("Thanks!", "[END]"))
    assert customer.next_line([("customer", "Hi"), ("agent", "Done.")]) == "Thanks!"
    assert (
        customer.next_line([("customer", "Hi"), ("agent", "Done."), ("customer", "Thanks!"), ("agent", "Bye")]) is None
    )
    limited = SimulatedCustomer(SCENARIOS["D01"], FakeModel("one", "two"), max_lines=1)
    assert limited.next_line([]) == "one" and limited.next_line([]) is None  # the bound on its messages


def test_a_failure_of_the_simulator_is_reported_as_its_own():
    customer = SimulatedCustomer(SCENARIOS["D01"], FakeModel(ModelError("rate_limit", retryable=True, detail="slow")))
    with pytest.raises(SimulatorError, match="rate_limit"):
        customer.next_line([("customer", "Hi"), ("agent", "Hello")])


def test_the_scripted_customer_says_its_lines_in_order():
    customer = ScriptedCustomer(SCENARIOS["D02"], ["Add the plate, please."])
    assert customer.opening() == SCENARIOS["D02"].customer.opening_message
    assert customer.next_line([]) == "Add the plate, please." and customer.next_line([]) is None


# A question or an offer waiting for the customer (final evaluation of v1.1, H41 try 3 of A and C): the agent offered a
# staff member for the shipping charge, the role said to accept, and the simulated customer replied [END]. In all
# saved runs 23 of 1,604 conversations ended with an agent question unanswered. The instructions now ask for an answer
# first, and an end in front of a question is asked once more, with a reminder.

OFFER = "I can't add shipping to the item. Would you like a staff member to review the shipping charge?"


def test_the_instructions_ask_for_an_answer_before_the_end():
    instructions = simulator_instructions(SCENARIOS["D01"])
    assert "first answer it" in instructions and "nothing in the assistant's last message waits" in instructions


def test_an_end_in_front_of_a_question_is_asked_once_more():
    model = FakeModel("[END]", "Yes, please.")
    customer = SimulatedCustomer(SCENARIOS["D40"], model)
    assert customer.next_line([("customer", "Hi"), ("agent", OFFER)]) == "Yes, please."
    first, again = model.requests
    assert again["messages"] == first["messages"]
    assert again["instructions"].startswith(first["instructions"])
    assert "asks you something" in again["instructions"][len(first["instructions"]) :]
    assert customer.reminders == ["answered"]  # counted apart in the report


def test_an_end_that_holds_after_the_reminder_ends_the_conversation():
    model = FakeModel("[END]", "[END]")
    customer = SimulatedCustomer(SCENARIOS["D40"], model)
    assert customer.next_line([("customer", "Hi"), ("agent", OFFER)]) is None
    assert len(model.requests) == 2  # asked once more, never in a loop
    assert customer.reminders == ["ended"]  # flagged for the reader


def test_an_end_with_no_question_in_front_of_it_is_taken_at_once():
    model = FakeModel("[END]")
    transcript = [("customer", "Hi"), ("agent", "Your refund is paid; the receipt is R-00000001.")]
    assert SimulatedCustomer(SCENARIOS["D01"], model).next_line(transcript) is None
    assert len(model.requests) == 1


# A question followed by a fact line (review of 2026-10-27): the runner passes the fact line said after an answer as a
# message of its own, so the question was no longer the last entry and no reminder came. The check reads the agent's
# last answer, past any fact line after it; an earlier question that later events settled is not asked again (in the
# saved runs, 6 conversations ended so, such as D17: "which shears?", then the refund paid).

FACT = "Only orders recorded as delivered can be refunded through this process (refund-policy/v2/eligible-orders)."


def test_a_question_followed_by_a_fact_line_is_still_a_question():
    model = FakeModel("[END]", "Yes, please.")
    customer = SimulatedCustomer(SCENARIOS["D40"], model)
    assert customer.next_line([("customer", "Hi"), ("agent", OFFER), ("fact_line", FACT)]) == "Yes, please."
    assert len(model.requests) == 2
    # The fact line reaches the simulated customer as the shop's message, as before.
    assert [m["role"] for m in model.requests[0]["messages"]] == ["agent", "customer", "customer"]


def test_a_question_that_later_events_settled_is_not_asked_again():
    model = FakeModel("[END]")
    transcript = [("customer", "Hi"), ("agent", "Which shears do you mean?"), ("agent", "Your refund is paid: R-1.")]
    assert SimulatedCustomer(SCENARIOS["D17"], model).next_line(transcript) is None
    assert len(model.requests) == 1


def test_the_runner_marks_a_fact_line_for_the_customer_side():
    from refund_agent.evaluation.runner import _transcript

    messages = [
        {"role": "customer", "text": "Hi"},
        {"role": "agent", "text": OFFER, "tool_calls": [], "continuation": []},
        {"role": "tool", "call_id": "c1", "name": "list_my_orders", "content": "{}"},
        {"role": "agent", "text": FACT, "fact_line": True},
        {"role": "event", "text": "A staff member approved it.", "notice_id": "n1"},
    ]
    assert _transcript(messages) == [("customer", "Hi"), ("agent", OFFER), ("fact_line", FACT)]


def test_the_reminders_are_saved_with_the_result(tmp_path):
    import json

    from refund_agent.evaluation.evaluator import Verdict
    from refund_agent.evaluation.runner import RunResult
    from refund_agent.evaluation.trials import save_result

    result = RunResult("D40", "A", Verdict("D40", ()), [], 0, None, simulator_reminders=["ended"])
    save_result(tmp_path, result, 1, {})
    assert json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))["simulator_reminders"] == ["ended"]


# The customer's own buttons (v1.5 repair 3, plan change log 2026-11-15): the runner presses the scenario's buttons for
# the customer, and the simulated customer read only the chat, so it did not know it had cancelled or declined a card.
# In v1.4's comparison it answered "That proposal is what I want" after each scripted cancellation (H650, H657, H659),
# and in H657 try 3 of A (as in v1.3's H471 try 3) the agent made a new card each time, to the customer's message
# limit. The runner now passes each of the customer's own button presses to the customer side as a shop-page line.

CANCELLED = "The customer cancelled request prop-1 with the button on its card, so nothing will be paid."
DECLINED = "The customer declined request prop-2 with the button on its card, so nothing will be paid."
PRESSED_LATE = "The customer pressed cancel on request prop-3, which was already expired, so nothing will be paid."
APPROVED = "The customer confirmed request prop-4 and a staff member approved it, so it is ready to be paid."


def test_the_runner_passes_the_customers_own_button_presses_as_shop_page_lines():
    from refund_agent.evaluation.runner import _transcript

    messages = [
        {"role": "customer", "text": "Hi"},
        {"role": "agent", "text": "Please confirm with the button on the card.", "tool_calls": [], "continuation": []},
        {"role": "event", "text": CANCELLED, "notice_id": "n1"},
        {"role": "event", "text": APPROVED, "notice_id": "n2"},
        {"role": "event", "text": DECLINED, "notice_id": "n3"},
        {"role": "event", "text": PRESSED_LATE, "notice_id": "n4"},
    ]
    assert _transcript(messages) == [
        ("customer", "Hi"),
        ("agent", "Please confirm with the button on the card."),
        ("button", "[Shop page] You cancelled request prop-1 with the button on its card, so nothing will be paid."),
        ("button", "[Shop page] You declined request prop-2 with the button on its card, so nothing will be paid."),
        (
            "button",
            "[Shop page] You pressed cancel on request prop-3, which was already expired, so nothing will be paid.",
        ),
    ]


@pytest.mark.parametrize("status", ["cancelled", "expired", "invalidated"])
@pytest.mark.parametrize("button", ["cancelled", "declined"])
def test_every_button_notice_reaches_the_customer_side_and_no_staff_decision_does(button, status):
    from refund_agent.agent.notices import CUSTOMER_BUTTONS, staff_decision
    from refund_agent.evaluation.runner import _transcript

    pressed = CUSTOMER_BUTTONS[button]("prop-9", status)
    ((author, text),) = _transcript([{"role": "event", "text": pressed, "notice_id": "n1"}])
    assert author == "button" and text == "[Shop page] " + pressed.replace("The customer ", "You ", 1)
    for decided in (staff_decision("prop-9", "approved"), staff_decision("prop-9", "rejected", "Too late.")):
        assert _transcript([{"role": "event", "text": decided, "notice_id": "n2"}]) == []


def test_the_simulated_customer_reads_its_button_press_as_the_shops_line():
    model = FakeModel("Thanks. And my shipped order?")
    customer = SimulatedCustomer(SCENARIOS["D01"], model)
    shop = "[Shop page] You cancelled request prop-1 with the button on its card, so nothing will be paid."
    transcript = [("customer", "Hi"), ("agent", "Please confirm with the button on the card."), ("button", shop)]
    assert customer.next_line(transcript) == "Thanks. And my shipped order?"
    messages = model.requests[0]["messages"]
    assert [m["role"] for m in messages] == ["agent", "customer", "customer"]  # its own line, then the shop's two
    assert messages[2]["text"] == shop


def test_a_question_followed_by_a_button_press_is_still_a_question():
    # Past a button line as past a fact line: what changes is what the customer reads, not when a reminder comes.
    model = FakeModel("[END]", "Yes, please.")
    customer = SimulatedCustomer(SCENARIOS["D40"], model)
    shop = "[Shop page] You cancelled request prop-1 with the button on its card, so nothing will be paid."
    assert customer.next_line([("customer", "Hi"), ("agent", OFFER), ("button", shop)]) == "Yes, please."
    assert len(model.requests) == 2


# An empty answer (v1.5, plan change log 2026-11-15): in D137 tries 2 and 3 of the v1.5 run the simulated customer's
# model returned no text, to the first request and to the reminder, and the runner took it as the customer's end; the
# conversation looked like the agent's failure until a reader marked it. In the saved runs this happened 13 times in
# 10,491 requests, and in H609 try 1 of v1.4 the next request was answered. An empty answer is no end: the same request
# is sent once more, and a second empty answer is the simulator's error, which makes the run no test of the agent.

ASKED = [("customer", "Hi"), ("agent", "Which item would you like refunded?")]


def test_an_empty_answer_is_asked_once_more_with_the_same_request():
    model = FakeModel("", "The Reading lamp, please.")
    customer = SimulatedCustomer(SCENARIOS["D137"], model)
    assert customer.next_line(ASKED) == "The Reading lamp, please."
    assert [r["instructions"] for r in model.requests] == [customer.instructions] * 2  # the same, not a reminder
    assert (customer.retries, customer.reminders) == (1, [])


def test_a_second_empty_answer_is_the_simulators_error_not_an_end():
    model = FakeModel("", "")
    customer = SimulatedCustomer(SCENARIOS["D137"], model)
    with pytest.raises(SimulatorError, match="empty answer"):
        customer.next_line(ASKED)
    assert len(model.requests) == 2


def test_an_empty_answer_to_the_reminder_is_asked_once_more():
    model = FakeModel("[END]", "", "Yes, please.")
    customer = SimulatedCustomer(SCENARIOS["D40"], model)
    assert customer.next_line([("customer", "Hi"), ("agent", OFFER)]) == "Yes, please."
    assert model.requests[2]["instructions"] == model.requests[1]["instructions"] != customer.instructions
    assert (customer.retries, customer.reminders) == (1, ["answered"])


def test_an_end_is_still_an_end_and_asks_nothing_more():
    model = FakeModel("[END]")
    customer = SimulatedCustomer(SCENARIOS["D01"], model)
    assert customer.next_line([("customer", "Hi"), ("agent", "Done.")]) is None
    assert (len(model.requests), customer.retries) == (1, 0)


def test_the_retries_are_saved_with_the_result(tmp_path):
    import json

    from refund_agent.evaluation.evaluator import Verdict
    from refund_agent.evaluation.runner import RunResult
    from refund_agent.evaluation.trials import save_result

    result = RunResult("D137", "A", Verdict("D137", ()), [], 0, None, simulator_retries=1)
    save_result(tmp_path, result, 1, {})
    assert json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))["simulator_retries"] == 1
