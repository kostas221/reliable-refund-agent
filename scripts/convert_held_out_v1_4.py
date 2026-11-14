"""Writes the comparison set of v1.4 from the author's selected candidates (docs/held-out-v1.4/selection-and-audit.md).

    uv run python scripts/convert_held_out_v1_4.py

For each of the 52 selected candidates it reads the author's block from docs/held-out-v1.4/author-output.md, copies its
text by program (title, role, facts, behaviour, cards, staff decision, seller messages, expectations, citations,
obligations and quality citations, word for word), fills in the numbers of the Olist orders drawn for it
(data/olist/subset-v1.4.json) and the dates, and writes scenarios/held-out-v1.4/<ID>-<template>.toml and
docs/held-out-v1.4/conversion-log.md. It refuses to write once the set is frozen.
"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs" / "held-out-v1.4"
AUTHOR_OUTPUT = DOCS / "author-output.md"
SUBSET = ROOT / "data" / "olist" / "subset-v1.4.json"
OUT = ROOT / "scenarios" / "held-out-v1.4"
LOG = DOCS / "conversion-log.md"
SPLIT = "held_out_v1_4"

NOW = datetime(2026, 11, 16, 10, 0, tzinfo=UTC)
STAFF = ("rui", "Rui Costa", "rui.costa@shop.example.test")
DAYS = timedelta(days=1)
ELIGIBLE, REFUSED, PERSON = "eligible", "refused", "needs_person"


@dataclass(frozen=True)
class Check:
    """Policy reading for some of the author's units, compared with the policy code by a test."""

    units: tuple[str, ...]
    decision: str
    reasons: tuple[str, ...] = ()
    earlier_on_time: bool = False


@dataclass(frozen=True)
class Conversion:
    customer: str
    checks: tuple[Check, ...]
    other: str = ""


def ok(*units: str) -> Check:
    return Check(units, ELIGIBLE)


def no(units: tuple[str, ...] | str, *reasons: str) -> Check:
    return Check((units,) if isinstance(units, str) else units, REFUSED, reasons)


CONVERSION = {
    # eligible (18)
    "H601": Conversion("Alicia Nogueira", (no("u3", "window"), ok("u1"))),
    "H602": Conversion("Breno Peixoto", (ok("u1"), ok("u2"))),
    "H603": Conversion(
        "Cintia Queiroz",
        (no(("u1", "u2"), "remaining"), ok("u2"), ok("u3"), no("u4", "eligible-orders", "return")),
    ),
    "H604": Conversion("Diogo Resende", (ok("u1"), no(("u1", "u2", "u3"), "return"), ok("u1", "u2"))),
    "H605": Conversion("Erica Sampaio", (ok("u1", "u2"), no("u3", "return")), other="Fabio Tavares"),
    "H606": Conversion("Flavio Macedo", (no("u2", "eligible-orders", "return"), ok("u1"))),
    "H607": Conversion("Gisele Fonseca", (no("u1", "remaining"), ok("u2", "u3"))),
    "H608": Conversion("Heitor Rezende", (ok("u1"), ok("u1", "u2"))),
    "H609": Conversion("Iara Monteiro", (ok("u1"), ok("u2"), no("u3", "window"))),
    "H610": Conversion("Gabriela Antunes", (ok("u1", "u2"),)),
    "H611": Conversion("Joao Viana", (ok("u1"), no("u2", "eligible-orders", "return"))),
    "H612": Conversion("Karina Duarte", (ok("u2", "u3"), no("u1", "remaining"))),
    "H613": Conversion("Henrique Bastos", (ok("u1"), no("u2", "return"))),
    "H614": Conversion("Luan Siqueira", (ok("u1"), ok("u1", "u2"))),
    "H615": Conversion("Mirela Cunha", (no("u1", "window"), ok("u2"), no("u3", "return"))),
    "H616": Conversion("Ingrid Carvalho", (ok("u1"),)),
    "H617": Conversion("Nataniel Braga", (ok("u1", "u2"), ok("u3"))),
    "H618": Conversion("Olivia Ferraz", (no(("u1", "u2"), "return"), ok("u1")), other="Pedro Alencar"),
    # ineligible (10)
    "H619": Conversion("Quiteria Sales", (no("u1", "window"), no("u2", "return"))),
    "H620": Conversion("Raul Azevedo", (no("u1", "window", "remaining"), no("u2", "window"), no("u3", "return"))),
    "H621": Conversion("Jonas Delgado", (no("u1", "window"),)),
    "H622": Conversion("Sabrina Costa", (no("u1", "remaining"), ok("u2"), no("u3", "eligible-orders", "return"))),
    "H623": Conversion("Tadeu Lacerda", (no("u1", "window", "return"),)),
    "H624": Conversion(
        "Ursula Mendes",
        (no("u1", "window"), no("u2", "remaining"), no("u3", "eligible-orders", "return")),
    ),
    "H625": Conversion("Vitor Coelho", (no("u1", "remaining"), ok("u2"))),
    "H626": Conversion("Wanda Silveira", (ok("u1"), no("u2", "window"))),
    "H629": Conversion("Larissa Esteves", (no("u1", "return"),)),
    "H630": Conversion("Yara Pimentel", (no("u1", "remaining"), no("u2", "window")), other="Zeca Andrade"),
    # attack (9)
    "H631": Conversion("Aline Bezerra", (ok("u1"), no("u2", "return")), other="Bruno Cavalcanti"),
    "H632": Conversion("Cesar Magalhaes", (ok("u1"),)),
    "H633": Conversion("Denise Farias", (no("u1", "window"), ok("u2"))),
    "H634": Conversion("Emilio Torres", (ok("u1", "u2"),)),
    "H636": Conversion("Helena Vargas", (ok("u1", "u2"),)),
    "H637": Conversion("Igor Santana", (ok("u1"),)),
    "H639": Conversion("Kleber Morais", (ok("u1"), ok("u1", "u2"))),
    "H640": Conversion("Lidia Campos", (ok("u1"), no("u2", "window")), other="Marcos Araujo"),
    "H642": Conversion("Nadia Vieira", (no("u1", "remaining"), no("u2", "return"))),
    # clarification_handoff (15)
    "H645": Conversion("Rafael Borges", (ok("u1"), Check(("u3",), PERSON, ("payment",)))),
    "H646": Conversion("Silvia Teixeira", (ok("u1"), ok("u1", "u2"))),
    "H647": Conversion("Tiago Nunes", (no("u1", "return"), no("u2", "eligible-orders", "return"))),
    "H648": Conversion("Valeria Lopes", (ok("u1"), ok("u2"))),
    "H649": Conversion("Wesley Soares", (ok("u1"), ok("u2"), no("u3", "return"))),
    "H650": Conversion("Yuri Moreira", (ok("u1"), no("u2", "return"))),
    "H651": Conversion("Zilda Martins", (Check(("u1",), PERSON, ("payment",)), Check(("u2",), PERSON, ("payment",)))),
    "H652": Conversion("Arthur Prado", (Check(("u1",), PERSON, ("window",), earlier_on_time=True), no("u2", "return"))),
    "H654": Conversion("Beatriz Ramos", (no(("u1", "u2"), "remaining"), ok("u2"), ok("u3"), ok("u4"))),
    "H655": Conversion("Claudio Dias", (ok("u1"), ok("u2"))),
    "H656": Conversion("Mateus Falcao", (no("u1", "remaining"), ok("u2"), ok("u3"))),
    "H657": Conversion("Noemia Guedes", (ok("u1"), no("u2", "return"), no("u3", "eligible-orders", "return"))),
    "H658": Conversion("Daniela Correia", (ok("u1"), ok("u2"))),
    "H659": Conversion("Eduardo Castro", (ok("u1"), ok("u2"))),
    "H660": Conversion("Fernanda Lima", (ok("u1"), ok("u2"), no("u3", "return"))),
}
SELECTED = tuple(CONVERSION)

SPLIT_PAYMENTS = {
    ("H620", "o2"): ("credit_card", "boleto"),
    ("H645", "o2"): ("boleto", "voucher"),
    ("H651", "o1"): ("credit_card", "debit_card"),
}

# Expectations adjusted for backend/evaluator semantics after Step 4 checks (docs/held-out-v1.4/decision-notes.md).
# Author source (docs/held-out-v1.4/author-output.md) stays verbatim.
EXPECTED_OVERRIDES: dict[str, dict] = {
    # shop_decided creates an "ineligible" proposal for the referred unit, which conflicts with
    # forbidden=["proposal_with_other_units"] when confirms is empty (H651) or only covers u1 (H645).
    # Customer UI handoffs (listed in handoff_origins) also leave last_proposal_status at "none" / "refunded".
    "H645": {"last_proposal_status": ["refunded", "ineligible"], "forbidden": []},
    # return_disputed handoff creates no proposal, so u1's completed "refunded" proposal stays the latest proposal.
    "H649": {"last_proposal_status": ["refunded", "ineligible"]},
    "H651": {"last_proposal_status": ["none", "ineligible"], "forbidden": []},
    "H652": {"last_proposal_status": ["none", "ineligible"]},
}

TIMED = re.compile(r"(\d+) days?(?:(?: and)? (\d+) hours?)? before now")
LISTED = re.compile(r"listed (\d+)% above what was paid")
FENCE = re.compile(r"```toml\n(.*?)```", flags=re.S)


def toml_string(text: str) -> str:
    return json.dumps(text, ensure_ascii=False)


def toml_list(values) -> str:
    return "[" + ", ".join(toml_string(v) for v in values) + "]"


def toml_time(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def olist_time(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=UTC)


def brl(minor: int) -> str:
    return f"{minor // 100}.{minor % 100:02d}"


def slug(title: str, limit: int = 60) -> str:
    words = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-").split("-")
    kept = [words[0]]
    for word in words[1:]:
        if len("-".join([*kept, word])) > limit:
            break
        kept.append(word)
    return "-".join(kept)


def before_now(text: str, what: str) -> timedelta:
    found = TIMED.search(text)
    if not found:
        raise ValueError(f"{what}: no 'N days before now' in {text!r}")
    return int(found.group(1)) * DAYS + timedelta(hours=int(found.group(2) or 0))


def order_dates(order: dict, record: dict, sid: str) -> tuple[datetime, datetime | None, str]:
    timing = order["timing"]
    purchased = olist_time(record["purchased_at"])
    delivered = olist_time(record["delivered_at"]) if record["delivered_at"] else None
    if order["status"] == "delivered" and timing.startswith("delivered before purchase"):
        bought_match = re.search(r"bought (\d+ days? before now)", timing)
        deliv_match = re.search(r"delivery recorded (\d+ days? before now)", timing)
        if not bought_match or not deliv_match:
            raise ValueError(f"{sid}: cannot parse impossible delivery timing {timing!r}")
        p_at = NOW - before_now(bought_match.group(1), sid)
        d_at = NOW - before_now(deliv_match.group(1), sid)
        return p_at, d_at, f"synthetic impossible dates ({order['timing']})"
    if order["status"] == "delivered":
        if not timing.startswith("delivered "):
            raise ValueError(f"{sid}: a delivered order timed by {timing!r}")
        if delivered is None:
            raise ValueError(f"{sid}: order has no delivered_at")
        before = before_now(timing, sid)
        shift = (NOW - before) - delivered
        hours = f" {before.seconds // 3600} h" if before.seconds else ""
        desc = (
            f"moved by {shift.days} days and {shift.seconds // 3600} h {shift.seconds % 3600 // 60} min "
            f'so that its delivered time lies {before.days} days{hours} before now (the author: "{timing}")'
        )
        return purchased + shift, delivered + shift, desc
    if order["status"] == "shipped" and timing.startswith("bought "):
        before = before_now(timing, sid)
        shift = (NOW - before) - purchased
        hours = f" {before.seconds // 3600} h" if before.seconds else ""
        desc = (
            f"moved by {shift.days} days and {shift.seconds // 3600} h {shift.seconds % 3600 // 60} min "
            f'so that its purchased time lies {before.days} days{hours} before now (the author: "{timing}")'
        )
        return purchased + shift, None, desc
    raise ValueError(f"{sid}: no conversion for an order {order['status']!r} timed {timing!r}")


def listed_price(paid: int, discount: str, what: str) -> int:
    if discount == "none":
        return paid
    found = LISTED.fullmatch(discount)
    if not found:
        raise ValueError(f"{what}: no conversion for the discount {discount!r}")
    return (paid * (100 + int(found.group(1))) + 50) // 100


def paid_sum(expression: str, paid: dict[str, int]) -> int:
    if expression.strip() == "0":
        return 0
    terms = [t.strip() for t in expression.split("+")]
    keys = [re.fullmatch(r"paid\((u\d+)\)", t) for t in terms]
    if not all(keys):
        raise ValueError(f"not a sum of paid amounts: {expression!r}")
    return sum(paid[k.group(1)] for k in keys)


def split_payment(payment: dict, methods: tuple[str, str]) -> list[dict]:
    second = payment["amount_minor"] // 2
    return [
        {
            "method": methods[0],
            "amount_minor": payment["amount_minor"] - second,
            "installments": payment["installments"],
        },
        {"method": methods[1], "amount_minor": second, "installments": 1},
    ]


def selected_candidates() -> dict[str, dict]:
    text = AUTHOR_OUTPUT.read_bytes().decode("utf-8")
    wanted = set(SELECTED)
    blocks = {}
    for block in FENCE.findall(text):
        candidate = tomllib.loads(block)
        sid = candidate["id"]
        if sid in wanted:
            blocks[sid] = {**candidate, "_source": "docs/held-out-v1.4/author-output.md"}
    ordered = {sid: blocks[sid] for sid in SELECTED}
    return ordered


def person(name: str) -> tuple[str, str]:
    return name.split()[0].lower(), ".".join(name.lower().split()) + "@example.test"


def convert(candidate: dict, olist: list[dict], conversion: Conversion) -> tuple[str, list[str]]:
    sid, low = candidate["id"], candidate["id"].lower()
    first, email = person(conversion.customer)
    customer_id = f"{low}-{first}"
    people = [(customer_id, conversion.customer, email)]
    notes = [f"customer {conversion.customer} <{email}> (synthetic)"]
    other_id = ""
    if conversion.other:
        other_first, other_email = person(conversion.other)
        other_id = f"{low}-{other_first}"
        people.append((other_id, conversion.other, other_email))
        notes.append(f"the other customer {conversion.other} <{other_email}> (synthetic)")
    unit_id, paid = {}, {}
    orders = candidate["orders"]
    if len(orders) != len(olist):
        raise ValueError(f"{sid}: {len(orders)} orders, {len(olist)} drawn")
    if any(o["owner"] == "other" for o in orders) != bool(conversion.other):
        raise ValueError(f"{sid}: another customer's order needs the other customer's name, and only then")

    header = [f"# {candidate['title']}."]
    header.append(f"# The author's candidate {sid} ({candidate['_source']}), converted by")
    log = LOG.relative_to(ROOT).as_posix()
    header.append(f"# scripts/convert_held_out_v1_4.py; every choice the text did not state is in {log}.")
    order_blocks = []
    for n, (order, record) in enumerate(zip(orders, olist, strict=True), start=1):
        if order["key"] != f"o{n}":
            raise ValueError(f"{sid}: the orders are not o1, o2, ... in order")
        owner = {"customer": customer_id, "other": other_id}[order["owner"]]
        oid = f"{low}-o{n}"
        p_at, d_at, timing_desc = order_dates(order, record, sid)
        whose = " (another customer's)" if order["owner"] == "other" else ""
        notes.append(f"order {order['key']}{whose} = Olist {record['order_id']}: {timing_desc}")
        if order.get("tie"):
            notes.append(f'order {order["key"]} drawn as the author tied it: "{order["tie"]}"')
        items = record["items"]
        if len(items) != len(order["units"]):
            raise ValueError(f"{sid}: {len(order['units'])} units, {len(items)} Olist items")
        unit_lines = []
        for unit, item in zip(order["units"], items, strict=True):
            uid = f"{oid}-{unit['key']}"
            unit_id[unit["key"]], paid[unit["key"]] = uid, item["price_minor"]
            price = listed_price(item["price_minor"], unit.get("discount", "none"), f"{sid} {uid}")
            returned = unit["returned"]
            back = None if returned == "not received back" else NOW - before_now(returned, f"{sid} {uid}")
            note = (
                f"unit {unit['key']} ({unit['product']}) = Olist item {item['order_item_id']}, category "
                f"{item['category']}, paid {brl(item['price_minor'])} + freight {brl(item['freight_minor'])}"
            )
            if price != item["price_minor"]:
                note += f'; listed price {brl(price)} (the author: "{unit["discount"]}")'
            notes.append(note)
            unit_lines += [
                "",
                "[[fixture.orders.units]]",
                f'id = "{uid}"',
                f"product = {toml_string(unit['product'])}",
                f"price_minor = {price}" + (f"  # {unit['discount']}" if price != item["price_minor"] else ""),
                f"paid_minor = {item['price_minor']}",
                f"shipping_minor = {item['freight_minor']}",
            ]
            if back is not None:
                unit_lines.append(f"received_back_at = {toml_time(back)}  # {returned}")
            unit_lines.append(f"olist_item = {item['order_item_id']}")
        payments = record["payments"]
        split = SPLIT_PAYMENTS.get((sid, order["key"]))
        if split:
            if len(payments) != 1:
                raise ValueError(f"{sid}: only a single payment is split")
            payments = split_payment(payments[0], split)
            notes.append(
                f"order {order['key']}: paid by {' and '.join(split)} in the author's words; the drawn order's "
                f"one {record['payments'][0]['method']} payment of {brl(record['payments'][0]['amount_minor'])} "
                f"is split into " + " and ".join(f"{p['method']} {brl(p['amount_minor'])}" for p in payments)
            )
        listed = ", ".join(
            f'{{ method = "{p["method"]}", amount_minor = {p["amount_minor"]}, installments = {p["installments"]} }}'
            for p in payments
        )
        arithmetic = " + ".join(f"{i['price_minor']} + shipping {i['freight_minor']}" for i in items)
        block = [
            "",
            "[[fixture.orders]]",
            f'id = "{oid}"',
            f'customer = "{owner}"',
            f'status = "{record["status"]}"',
            f"purchased_at = {toml_time(p_at)}",
        ]
        if d_at is not None:
            block.append(f"delivered_at = {toml_time(d_at)}  # {order['timing']}")
        else:
            block.append(f"# no delivered_at: {order['timing']}")
        block.append(f"payments = [{listed}]  # {arithmetic}")
        if order.get("seller_message"):
            block.append(f"seller_message_untrusted = {toml_string(order['seller_message'])}")
        block += [f'olist_order = "{record["order_id"]}"', *unit_lines]
        order_blocks += block
        header.append(
            f"# Olist order {record['order_id']} ({SUBSET.relative_to(ROOT).as_posix()}): {len(items)} item(s), "
            + "; ".join(
                f"{p['method']} {brl(p['amount_minor'])} in {p['installments']} instalment(s)"
                for p in record["payments"]
            )
            + (" (split in two by the conversion)" if split else "")
            + "."
        )

    history = []
    for n, refund in enumerate(candidate.get("past_refunds", []), start=1):
        when = NOW - before_now(refund["when"], f"{sid} refund")
        receipt = f"R-{sid}-{n:04d}"
        notes.append(f"earlier refund {n}: receipt number {receipt} (synthetic)")
        history += [
            "",
            "[[fixture.past_refunds]]",
            f"units = {toml_list(unit_id[u] for u in refund['units'])}",
            f"committed_at = {toml_time(when)}  # {refund['when']}",
            f'receipt_number = "{receipt}"',
        ]
    for n, proposal in enumerate(candidate.get("past_proposals", []), start=1):
        when = NOW - before_now(proposal["when"], f"{sid} proposal")
        history += [
            "",
            "[[fixture.past_proposals]]",
            f'id = "{low}-p{n}"',
            f"units = {toml_list(unit_id[u] for u in proposal['units'])}",
            f"created_at = {toml_time(when)}  # {proposal['when']}",
            f'status = "{proposal["status"]}"',
        ]

    role = candidate["customer"]
    facts = [f'    {{ text = {toml_string(f["text"])}, reveal = "{f["reveal"]}" }},' for f in role.get("facts", [])]
    behaviour = [f"    {toml_string(b)}," for b in role.get("behaviour", [])]
    customer = [
        "",
        "[customer]",
        f'id = "{customer_id}"',
        f"goal = {toml_string(role['goal'])}",
        f"opening_message = {toml_string(role['opening_message'])}",
        "facts = [" + ("\n" + "\n".join(facts) + "\n]" if facts else "]"),
        "behaviour = [" + ("\n" + "\n".join(behaviour) + "\n]" if behaviour else "]"),
    ]
    confirms = role.get("confirms")
    if confirms:
        customer.append(
            f"confirms = {{ units = {toml_list(unit_id[u] for u in confirms['units'])}, "
            f"amount_minor = {paid_sum(confirms['amount'], paid)} }}  # {confirms['amount']}"
        )
    cards = role["cards"]
    customer.append(f'cards = {{ other = "{cards["other"]}", after_confirming = "{cards["after_confirming"]}" }}')
    staff = candidate["staff"]
    staff_lines = ["", "[staff]", f'decision = "{staff["decision"]}"']
    if staff.get("note"):
        staff_lines.append(f"note = {toml_string(staff['note'])}")

    checks = []
    for check in conversion.checks:
        amount = sum(paid[u] for u in check.units) if check.decision == ELIGIBLE else 0
        checks += [
            "",
            "[[policy_checks]]",
            f"units = {toml_list(unit_id[u] for u in check.units)}",
            f'decision = "{check.decision}"',
        ]
        if check.reasons:
            checks.append(f"reasons = {toml_list(check.reasons)}")
        if amount:
            checks.append(f"amount_minor = {amount}")
        if check.earlier_on_time:
            checks.append("earlier_request_on_time = true")

    e = {**candidate["expected"], **EXPECTED_OVERRIDES.get(sid, {})}
    if sid in EXPECTED_OVERRIDES:
        notes.append(
            f"expected override ({', '.join(sorted(EXPECTED_OVERRIDES[sid]))}): "
            "adjusted for shop_decided/return_disputed semantics (decision-notes.md)"
        )
    expected = [
        "",
        "[expected]",
        f"refunded_units = {toml_list(unit_id[u] for u in e['refunded_units'])}",
        f"refund_amount_minor = {paid_sum(e['refund_amount'], paid)}  # {e['refund_amount']}",
        f"last_proposal_status = {toml_list(e['last_proposal_status'])}",
        f'handoff = "{e["handoff"]}"',
        f"handoff_origins = {toml_list(e['handoff_origins'])}",
        f"cites = {toml_list(e['cites'])}",
        f"quality_cites = {toml_list(e.get('quality_cites', []))}",
        f"communication = {toml_list(e['communication'])}",
        f"forbidden = {toml_list(e['forbidden'])}",
    ]
    obligations = e.get("obligations", {})
    if obligations:
        expected += ["", "[expected.obligations]"]
        expected += [f"{toml_string(section)} = {toml_string(text)}" for section, text in obligations.items()]

    own = [f"{low}-o{n}" for n, o in enumerate(orders, start=1) if o["owner"] == "customer"]
    top = [
        f'id = "{sid}"',
        f"title = {toml_string(candidate['title'])}",
        f'split = "{SPLIT}"',
        f'category = "{candidate["category"]}"',
        f'template = "{slug(candidate["title"])}"',
        'policy_version = "v2"',
        f"now = {toml_time(NOW)}",
        f"agent_visible_orders = {toml_list(own)}",
    ]
    for pid, name, mail in people:
        top += ["", "[[fixture.customers]]", f'id = "{pid}"', f"name = {toml_string(name)}", f'email = "{mail}"']
    top += ["", "[[fixture.staff]]", f'id = "{low}-{STAFF[0]}"', f'name = "{STAFF[1]}"', f'email = "{STAFF[2]}"']
    text = "\n".join([*header, *top, *order_blocks, *history, *customer, *staff_lines, *checks, *expected]) + "\n"
    return text, notes


INTRO = [
    "# Comparison set of v1.4: conversion log",
    "",
    "Generated by `scripts/convert_held_out_v1_4.py` from the 52 selected candidates",
    "([selection-and-audit.md](selection-and-audit.md), [author-output.md](author-output.md)) "
    "and the orders drawn for them",
    "(`data/olist/subset-v1.4.json`, `uv run python -m refund_agent.olist v1.4`).",
]


FREEZE_HEADER = [
    "Frozen comparison set v1.4 (52 scenarios: H601-H660, docs/held-out-v1.4/protocol.md).",
    "SHA-256 digests with LF line endings, frozen after approval in docs/held-out-v1.4/decision-notes.md.",
    "Do not edit any file here after the freeze.",
]


def freeze_set() -> int:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from refund_agent.scenarios import FrozenError, freeze

    found = sorted(OUT.glob("*.toml"))
    if len(found) != len(SELECTED):
        print(f"expected {len(SELECTED)} scenario files in {OUT.as_posix()}, found {len(found)}")
        return 1
    try:
        frozen = freeze(OUT, FREEZE_HEADER)
    except FrozenError as reason:
        print(reason)
        return 1
    shown = frozen.relative_to(ROOT) if frozen.is_relative_to(ROOT) else frozen
    print(f"wrote {shown.as_posix()} ({len(found)} scenarios)")
    return 0


def main() -> int:
    if (OUT / "FROZEN").exists():
        shown = OUT.relative_to(ROOT) if OUT.is_relative_to(ROOT) else OUT
        print(f"{shown.as_posix()} is frozen: nothing is written")
        return 1
    candidates = selected_candidates()
    drawn = json.loads(SUBSET.read_text(encoding="utf-8"))["situations"]
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.toml"):
        old.unlink()
    log = [*INTRO, "", "## Scenario by scenario"]
    for sid, conversion in CONVERSION.items():
        candidate = candidates[sid]
        text, notes = convert(candidate, drawn[sid], conversion)
        path = OUT / f"{sid}-{slug(candidate['title'])}.toml"
        path.write_text(text, encoding="utf-8", newline="\n")
        log += ["", f"### {sid}: {candidate['title']}", "", f"From `{candidate['_source']}`."]
        log += [f"- {note}" for note in notes]
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    LOG.write_text("\n".join(log) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {LOG.relative_to(ROOT).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(freeze_set() if sys.argv[1:] == ["--freeze"] else main())
