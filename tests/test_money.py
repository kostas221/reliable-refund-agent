"""Amounts as the customer reads them (v1.5, plan change log 2026-11-27): the backend writes them as the proposal card
does (frontend/src/status.ts, formatMoney), so the assistant's words and the card show the same R$ 37,49. In the saved
v12 run 582 of 873 answers said "BRL 37.49" beside a card that said "R$ 37,49"."""

import pytest

from refund_agent.money import shown
from refund_agent.scenarios import format_brl


@pytest.mark.parametrize(
    ("minor", "text"),
    [(3749, "R$ 37,49"), (129990, "R$ 1.299,90"), (5, "R$ 0,05"), (0, "R$ 0,00"), (123456789, "R$ 1.234.567,89")],
)
def test_reais_are_written_as_the_card_writes_them(minor, text):
    assert shown(minor, "BRL") == text


def test_another_currency_is_written_with_its_code():
    assert shown(1234, "USD") == "USD 12.34"


@pytest.mark.parametrize("minor", [0, 1, 99, 100, 4990, 104_80, 999_999, 1_000_000, 12_345_678])
def test_the_backend_and_the_evaluator_write_an_amount_alike(minor):
    assert shown(minor, "BRL") == format_brl(minor)
