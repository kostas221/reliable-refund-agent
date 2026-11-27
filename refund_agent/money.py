"""Amounts as the customer reads them: R$ 1.234,56, as the proposal card writes them (frontend/src/status.ts,
formatMoney). The tools give the agent this text beside every amount in centavos, so the assistant's words and the card
agree (v1.5, plan change log 2026-11-27: in the saved v12 run 582 of 873 answers wrote "BRL 37.49" beside a card that
wrote "R$ 37,49")."""

from __future__ import annotations


def shown(minor: int, currency: str) -> str:
    """minor: the amount in centavos. Reais with a dot between thousands and a comma before the centavos; another
    currency by its code, with a decimal point."""
    units, cents = divmod(abs(minor), 100)
    sign = "-" if minor < 0 else ""
    if currency != "BRL":
        return f"{sign}{currency} {units}.{cents:02d}"
    return f"{sign}R$ {units:,}".replace(",", ".") + f",{cents:02d}"
