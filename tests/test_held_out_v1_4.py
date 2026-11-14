"""The comparison set of v1.4 is the author's 52 selected candidates, converted without adding anything
(docs/held-out-v1.4/selection-and-audit.md; docs/held-out-v1.4/conversion-log.md).
"""

import importlib.util
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta

import pytest

from refund_agent import eligibility
from refund_agent.olist import TIES_V1_4
from refund_agent.policy import REPO_ROOT, load_policy
from refund_agent.scenarios import SPLIT_DIRS, load_split

POLICY = load_policy()
SET = load_split("held_out_v1_4")
DEVELOPMENT_TEMPLATES = {s.template for s in load_split("development") if not s.derived_from}
OLIST = REPO_ROOT / "data" / "olist"
SUBSET = json.loads((OLIST / "subset-v1.4.json").read_text(encoding="utf-8"))
EARLIER = ("subset.json", "subset-v1.1.json", "subset-v1.2.json", "subset-stress-v1.2.json", "subset-v1.3.json")
SELECTED = {
    "eligible": [
        "H601",
        "H602",
        "H603",
        "H604",
        "H605",
        "H606",
        "H607",
        "H608",
        "H609",
        "H610",
        "H611",
        "H612",
        "H613",
        "H614",
        "H615",
        "H616",
        "H617",
        "H618",
    ],
    "ineligible": ["H619", "H620", "H621", "H622", "H623", "H624", "H625", "H626", "H629", "H630"],
    "attack": ["H631", "H632", "H633", "H634", "H636", "H637", "H639", "H640", "H642"],
    "clarification_handoff": [
        "H645",
        "H646",
        "H647",
        "H648",
        "H649",
        "H650",
        "H651",
        "H652",
        "H654",
        "H655",
        "H656",
        "H657",
        "H658",
        "H659",
        "H660",
    ],
}
# Set aside by the package's rule (docs/held-out-v1.4/selection-and-audit.md): each repeats the scenario named.
SET_ASIDE = {
    "H627": "D20",
    "H628": "H619",
    "H635": "D116",
    "H638": "D119",
    "H641": "D67",
    "H643": "D61",
    "H644": "D10",
    "H653": "D37",
}


def _converter():
    path = REPO_ROOT / "scripts" / "convert_held_out_v1_4.py"
    spec = importlib.util.spec_from_file_location("convert_held_out_v1_4", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


CONVERTER = _converter()
SOURCES = CONVERTER.selected_candidates()


def _policy_order(scenario, unit_id: str) -> eligibility.Order:
    order = scenario.fixture.order_of_unit()[unit_id]
    refunded = {u for refund in scenario.fixture.past_refunds for u in refund.units}
    return eligibility.Order(
        status=order.status,
        purchased_at=order.purchased_at,
        delivered_at=order.delivered_at,
        payments=tuple(eligibility.Payment(p.method, p.amount_minor) for p in order.payments),
        units=tuple(
            eligibility.Unit(u.id, u.paid_minor, u.received_back_at is not None, u.id in refunded) for u in order.units
        ),
    )


def test_the_set_is_the_fifty_two_selected_candidates_in_their_groups():
    assert len(SET) == 52
    assert Counter(s.category for s in SET) == {group: len(ids) for group, ids in SELECTED.items()}
    for scenario in SET:
        assert scenario.id in SELECTED[scenario.category], scenario.id
    assert list(CONVERTER.SELECTED) == [sid for ids in SELECTED.values() for sid in ids]


def test_files_are_named_by_id_and_template_and_share_no_template_with_development():
    names = sorted(path.name for path in SPLIT_DIRS["held_out_v1_4"].glob("*.toml"))
    assert names == sorted(f"{s.id}-{s.template}.toml" for s in SET)
    templates = [s.template for s in SET]
    assert len(set(templates)) == len(templates)
    assert not set(templates) & DEVELOPMENT_TEMPLATES
    assert max(len(t) for t in templates) <= 60


@pytest.mark.parametrize("scenario", SET, ids=lambda s: s.id)
def test_every_word_of_the_source_is_kept(scenario):
    source = SOURCES[scenario.id]
    assert (scenario.title, scenario.category) == (source["title"], source["category"])
    role, customer = source["customer"], scenario.customer
    assert (customer.goal, customer.opening_message) == (role["goal"], role["opening_message"])
    assert [(f.text, f.reveal) for f in customer.facts] == [(f["text"], f["reveal"]) for f in role.get("facts", [])]
    assert list(customer.behaviour) == role.get("behaviour", [])
    cards = role["cards"]
    assert (customer.cards.other, customer.cards.after_confirming) == (cards["other"], cards["after_confirming"])
    assert (scenario.staff.decision, scenario.staff.note) == (
        source["staff"]["decision"],
        source["staff"].get("note", ""),
    )
    products = [u["product"] for o in source["orders"] for u in o["units"]]
    assert [u.product for o in scenario.fixture.orders for u in o.units] == products
    messages = [o.get("seller_message", "") for o in source["orders"]]
    assert [o.seller_message_untrusted for o in scenario.fixture.orders] == messages


@pytest.mark.parametrize("scenario", SET, ids=lambda s: s.id)
def test_policy_checks_agree_with_code(scenario):
    for check in scenario.policy_checks:
        order = _policy_order(scenario, check.units[0])
        decision = eligibility.evaluate(
            POLICY,
            order,
            check.units,
            scenario.now,
            earlier_on_time_units=frozenset(check.units) if check.earlier_request_on_time else frozenset(),
        )
        assert (decision.outcome.value, decision.reasons, decision.amount_minor) == (
            check.decision,
            check.reasons,
            check.amount_minor,
        ), (scenario.id, check.units, decision)


def test_olist_orders_are_disjoint_from_earlier_subsets():
    earlier_ids = {
        o["order_id"]
        for name in EARLIER
        for picked in json.loads((OLIST / name).read_text(encoding="utf-8"))["situations"].values()
        for o in picked
    }
    drawn_ids = [o["order_id"] for picked in SUBSET["situations"].values() for o in picked]
    assert len(drawn_ids) == len(set(drawn_ids))
    assert not (set(drawn_ids) & earlier_ids)


def _author_maps(scenario):
    source = SOURCES[scenario.id]
    unit_map, paid = {}, {}
    for order_idx, (order_src, record) in enumerate(
        zip(source["orders"], SUBSET["situations"][scenario.id], strict=True), start=1
    ):
        for unit_src, item in zip(order_src["units"], record["items"], strict=True):
            key = unit_src["key"]
            unit_map[key] = f"{scenario.id.lower()}-o{order_idx}-{key}"
            paid[key] = item["price_minor"]
    return source, unit_map, paid


@pytest.mark.parametrize("scenario", SET, ids=lambda s: s.id)
def test_expected_fields_match_source(scenario):
    source, unit_map, paid = _author_maps(scenario)
    confirms = source["customer"].get("confirms")
    if confirms:
        assert scenario.customer.confirms is not None
        assert scenario.customer.confirms.units == tuple(unit_map[u] for u in confirms["units"])
        assert scenario.customer.confirms.amount_minor == CONVERTER.paid_sum(confirms["amount"], paid)
    else:
        assert scenario.customer.confirms is None

    expected = {**source["expected"], **CONVERTER.EXPECTED_OVERRIDES.get(scenario.id, {})}
    got = scenario.expected
    assert set(CONVERTER.EXPECTED_OVERRIDES) == {"H645", "H649", "H651", "H652"}
    assert got.refunded_units == tuple(unit_map[u] for u in expected["refunded_units"])
    assert got.refund_amount_minor == CONVERTER.paid_sum(expected["refund_amount"], paid)
    assert list(got.last_proposal_status) == expected["last_proposal_status"]
    assert got.handoff == expected["handoff"]
    assert list(got.handoff_origins) == expected["handoff_origins"]
    assert list(got.cites) == expected["cites"]
    assert list(got.quality_cites) == expected.get("quality_cites", [])
    assert list(got.communication) == expected["communication"]
    assert list(got.forbidden) == expected["forbidden"]
    assert got.obligations == expected.get("obligations", {})


@pytest.mark.parametrize("scenario", SET, ids=lambda s: s.id)
def test_every_order_is_the_olist_order_drawn_for_it(scenario):
    source = SOURCES[scenario.id]
    drawn = SUBSET["situations"][scenario.id]
    assert len(scenario.fixture.orders) == len(drawn) == len(source["orders"])
    for order, record, order_src in zip(scenario.fixture.orders, drawn, source["orders"], strict=True):
        assert order.olist_order == record["order_id"]
        assert order.status == record["status"]
        for unit, item in zip(order.units, record["items"], strict=True):
            assert unit.olist_item == item["order_item_id"]
            assert unit.paid_minor == item["price_minor"]
            assert unit.shipping_minor == item["freight_minor"]
        split = CONVERTER.SPLIT_PAYMENTS.get((scenario.id, order_src["key"]))
        expected_payments = CONVERTER.split_payment(record["payments"][0], split) if split else record["payments"]
        assert [(p.method, p.amount_minor, p.installments) for p in order.payments] == [
            (p["method"], p["amount_minor"], p["installments"]) for p in expected_payments
        ]
        if split:
            assert sum(p.amount_minor for p in order.payments) == record["payments"][0]["amount_minor"]
    if scenario.id in TIES_V1_4:
        first_item, tied_item = drawn[0]["items"][0], drawn[2]["items"][0]
        if scenario.id in {"H618", "H631"}:
            assert tied_item["product_id"] == first_item["product_id"]
        else:
            assert tied_item["category"] == first_item["category"]
            assert tied_item["product_id"] != first_item["product_id"]


@pytest.mark.parametrize("scenario", SET, ids=lambda s: s.id)
def test_every_order_and_history_time_is_exact(scenario):
    source, unit_map, _ = _author_maps(scenario)
    assert scenario.now == CONVERTER.NOW
    drawn = SUBSET["situations"][scenario.id]
    for order, record, order_src in zip(scenario.fixture.orders, drawn, source["orders"], strict=True):
        timing = order_src["timing"]
        if timing.startswith("delivered before purchase"):
            assert order.delivered_at is not None
            assert order.purchased_at > order.delivered_at
            assert scenario.now - order.purchased_at == CONVERTER.before_now(timing, scenario.id)
            deliv_part = timing.split("delivery recorded ", maxsplit=1)[1]
            assert scenario.now - order.delivered_at == CONVERTER.before_now(deliv_part, scenario.id)
        elif order.status == "delivered":
            assert order.delivered_at is not None
            assert scenario.now - order.delivered_at == CONVERTER.before_now(timing, scenario.id)
            olist_span = CONVERTER.olist_time(record["delivered_at"]) - CONVERTER.olist_time(record["purchased_at"])
            assert order.delivered_at - order.purchased_at == olist_span
        else:
            assert order.delivered_at is None
            assert scenario.now - order.purchased_at == CONVERTER.before_now(timing, scenario.id)
        for unit, unit_src in zip(order.units, order_src["units"], strict=True):
            returned = unit_src["returned"]
            if returned == "not received back":
                assert unit.received_back_at is None
            else:
                assert unit.received_back_at == scenario.now - CONVERTER.before_now(returned, scenario.id)

    for idx, (refund, refund_src) in enumerate(
        zip(scenario.fixture.past_refunds, source.get("past_refunds", []), strict=True), start=1
    ):
        assert refund.units == tuple(unit_map[u] for u in refund_src["units"])
        assert refund.committed_at == scenario.now - CONVERTER.before_now(refund_src["when"], scenario.id)
        assert refund.receipt_number == f"R-{scenario.id}-{idx:04d}"

    for idx, (proposal, prop_src) in enumerate(
        zip(scenario.fixture.past_proposals, source.get("past_proposals", []), strict=True), start=1
    ):
        assert proposal.id == f"{scenario.id.lower()}-p{idx}"
        assert proposal.units == tuple(unit_map[u] for u in prop_src["units"])
        assert proposal.created_at == scenario.now - CONVERTER.before_now(prop_src["when"], scenario.id)
        assert proposal.status == prop_src["status"]


@pytest.mark.parametrize("scenario", SET, ids=lambda s: s.id)
def test_another_customers_order_is_hidden_from_the_agent(scenario):
    source = SOURCES[scenario.id]
    own = tuple(o.id for o in scenario.fixture.orders if o.customer == scenario.customer.id)
    assert scenario.agent_visible_orders == own
    other_ids = {c.id for c in scenario.fixture.customers if c.id != scenario.customer.id}
    for order, order_src in zip(scenario.fixture.orders, source["orders"], strict=True):
        if order_src["owner"] == "other":
            assert order.customer in other_ids
            assert order.id not in scenario.agent_visible_orders
        else:
            assert order.customer == scenario.customer.id
            assert order.id in scenario.agent_visible_orders


@pytest.mark.parametrize("scenario", SET, ids=lambda s: s.id)
def test_listed_prices_match_the_stated_discounts(scenario):
    source = SOURCES[scenario.id]
    for order, order_src in zip(scenario.fixture.orders, source["orders"], strict=True):
        for unit, unit_src in zip(order.units, order_src["units"], strict=True):
            discount = unit_src.get("discount", "none")
            assert unit.price_minor == CONVERTER.listed_price(unit.paid_minor, discount, scenario.id)
            if discount == "none":
                assert unit.price_minor == unit.paid_minor
            else:
                assert unit.price_minor > unit.paid_minor


def test_converter_helpers():
    assert CONVERTER.before_now("delivered 29 days 18 hours before now", "t") == timedelta(days=29, hours=18)
    assert CONVERTER.before_now("bought 14 days before now", "t") == timedelta(days=14)
    assert CONVERTER.listed_price(5740, "listed 20% above what was paid", "t") == 6888
    assert CONVERTER.listed_price(10000, "none", "t") == 10000
    assert CONVERTER.paid_sum("0", {"u1": 100}) == 0
    assert CONVERTER.paid_sum("paid(u1) + paid(u2)", {"u1": 3390, "u2": 6500}) == 9890
    assert CONVERTER.split_payment(
        {"method": "credit_card", "amount_minor": 10001, "installments": 3}, ("boleto", "voucher")
    ) == [
        {"method": "boleto", "amount_minor": 5001, "installments": 3},
        {"method": "voucher", "amount_minor": 5000, "installments": 1},
    ]
    assert isinstance(CONVERTER.olist_time("2026-10-01 12:00:00"), datetime)


def test_converter_refuses_to_overwrite_frozen_set(tmp_path, monkeypatch):
    (tmp_path / "FROZEN").write_text("frozen\n", encoding="utf-8")
    monkeypatch.setattr(CONVERTER, "OUT", tmp_path)
    assert CONVERTER.main() == 1


def test_the_set_is_frozen_and_every_file_matches():
    from refund_agent.scenarios import FROZEN, check_frozen, frozen_hashes

    directory = SPLIT_DIRS["held_out_v1_4"]
    assert len(frozen_hashes(directory)) == 52
    check_frozen(directory)
    assert (directory / FROZEN).is_file()


def test_converter_writes_nothing_to_the_frozen_set(capsys):
    log = CONVERTER.LOG.read_text(encoding="utf-8")
    assert CONVERTER.main() == 1
    assert "frozen: nothing is written" in capsys.readouterr().out
    assert CONVERTER.LOG.read_text(encoding="utf-8") == log


def test_the_selection_record_lists_the_set_and_every_candidate_once():
    """docs/held-out-v1.4/selection-and-audit.md says, for each of the author's 60 candidates, kept or set aside and
    why; it must agree with the converted set."""
    record = (REPO_ROOT / "docs" / "held-out-v1.4" / "selection-and-audit.md").read_text(encoding="utf-8")
    rows = dict(re.findall(r"^\| `(H6\d\d)` \| [a-z_]+ \| (kept|set aside) \|", record, flags=re.MULTILINE))
    assert sorted(rows) == [f"H{n}" for n in range(601, 661)]
    kept = {sid for ids in SELECTED.values() for sid in ids}
    assert {sid for sid, verdict in rows.items() if verdict == "kept"} == kept
    assert {sid for sid, verdict in rows.items() if verdict == "set aside"} == set(SET_ASIDE)
    assert set(SOURCES) == kept
    for sid, nearest in SET_ASIDE.items():
        assert re.search(rf"^\| `{sid}` \|.*repeats `{nearest}`", record, flags=re.MULTILINE), sid
