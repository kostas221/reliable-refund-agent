# Comparison set of v1.4: decisions before the freeze

For the project owner, who approves the 52 scenario files and these decisions before the set is frozen
(`uv run python scripts/convert_held_out_v1_4.py --freeze`). Nothing here touches the agent, its tools, the graph,
the citation check or the instructions (v12).

Files: `scenarios/held-out-v1.4/` (52 scenarios), written by `scripts/convert_held_out_v1_4.py` from
[author-output.md](author-output.md) and the Olist orders in `data/olist/subset-v1.4.json`. Every name, shifted time
and receipt number the author did not state is in [conversion-log.md](conversion-log.md).

**Approved by the owner on 2026-11-14**, together with the decision rule of
[quality-targets.md](quality-targets.md) and its waiting-time bar of 5 seconds. The set is frozen
(`scenarios/held-out-v1.4/FROZEN`, 52 files). The first selection (50 scenarios) had been frozen earlier the same
day, and that freeze was withdrawn before any run (decision 1).

## Decisions

1. **The selection follows the package's own rule: 52 kept, 8 set aside.** The rule is section 1.2 of
   [author-package.md](author-package.md); every candidate's verdict and reason is in
   [selection-and-audit.md](selection-and-audit.md). Against the first selection, 5 are no longer kept because they
   repeat a development scenario or an earlier candidate (`H628`, `H635`, `H638`, `H643`, `H644`). 7 are added
   (`H610`, `H613`, `H616`, `H621`, `H629`, `H656`, `H657`): the first selection had set them aside for the author's
   `novel = false` mark or for overlap, neither of which is a repeat under the rule. The 45 in both selections keep
   their Olist orders and byte-identical files. The 7 added were drawn after them.
2. **Three two-record payments built from one Olist payment** (`SPLIT_PAYMENTS`). `H620` `o2` (credit card and
   boleto), `H645` `o2` (boleto and voucher) and `H651` `o1` (credit card and debit card) need two payment records.
   The drawn payment is split in two, keeping its total exactly.
3. **Four expectations changed to how the backend records a staff case** (`EXPECTED_OVERRIDES`; the author's text stays
   as written):
   - `H645` and `H651`: `proposal_with_other_units` is removed. A staff case named by the agent
     (`request_handoff`, `shop_decided`) records an `ineligible` proposal for the unit it refers, and the evaluator
     would count that proposal against the units the customer confirms.
   - `H645`, `H649`, `H651` and `H652`: `last_proposal_status` is widened. In `H645` it may also be `refunded`, and in
     `H651` and `H652` also `none`, because a handoff the customer starts records no proposal. In `H649` it may also be
     `refunded`, because handing off a disputed return writes no proposal after the paid one (as in v1.3's `H462`).
4. **The agent's policy readings** (`CONVERSION`, each scenario's `policy_checks`) are compared with the policy code by
   a test. For `H620`, unit `u1` is refused for both `window` and `remaining`.
5. **Clock, people and names.** All 52 scenarios share the clock `2026-11-16T10:00:00Z`. Customers have made-up names
   and `@example.test` addresses, and another customer's order is hidden from the agent (`agent_visible_orders`). File
   names are cut at 60 characters on a word boundary.
