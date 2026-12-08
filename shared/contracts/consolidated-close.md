# Contract: the consolidated close

**Emitted by** `multi-entity-consolidator`
**Consumed by** `board-pack-builder`, both board-pack mode (financials for
multi-entity portcos) and sponsor-reporting mode (financials, consolidated
where multi-entity)
**Contract version** 1.4

Rules that govern every contract are in [README.md](README.md).

---

## Why this shape

One consolidated close feeds three consumers that use it differently. The board
pack needs a P&L to build EBITDA from. The sponsor's KPI template needs revenue
and the other financial KPIs, consolidated. The data room needs every period,
so revenue and EBITDA can be tied to it at exit. A shape built for one of them
fails the others, so this is the consolidator's full output: trial balance,
P&L, balance sheet, exceptions, and the proposed eliminations, one payload per
period.

**It has to survive being provisional.** Eliminations are *proposed*, unmapped
accounts wait for approval, an entity may not have closed (see
[close-status.md](close-status.md)), and exchange rates are an input asked
for at run time. A consolidation with any of those open is
still useful, and the board pack still needs to start. So the payload says, in
one list, every reason it is provisional, and the consumer repeats them. A
consumer never has to infer from a missing field that a figure is not final.

**It has to survive a missing rate.** An entity whose currency has no rate is
**unpriced, not converted**: it is listed, excluded from every consolidated
total, and named in `provisional_reasons`. It is never translated at an assumed
rate and never summed in its own currency.

---

## Fields

### Scope

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"1.4"`. A 1.2 or 1.3 payload is still read: the fields added since degrade when absent |
| `portco` | string | Required | Rule 8 |
| `period` | `{period_id, start, end}` | Required | Rule 6. One payload per period |
| `reporting_currency` | string | Required | From the config |
| `platform_entity` | string | Required | The entity whose chart every entity maps to |
| `generated_at` | timestamp with zone | Required | Read from the clock by code, never typed (rule 6). The saved file also carries the release envelope (rule 11). v1.4: `consolidate.py --handoff-out` writes the payload and its envelope and checks both against this contract before and after saving; the payload is never assembled by hand |
| `provisional_reasons` | list of strings | Required | Present even when empty. Empty means nothing open. Each entry is one blocker: the producer's save line for a provisional close reads "Saved the provisional consolidated close …: Saved to the plugin data folder (…), <date> <time>. Provisional: <n> blockers.", with n the number of entries (v1.3) |

### Entities

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `entities[].entity_id` / `entity_id_verbatim` | string | Required | Rule 4 |
| `entities[].currency` | string | Required | |
| `entities[].ownership_pct` | number | Required | From the config. v1.3: the platform entity with a blank ownership is 1.00 (it is the parent and consolidates at 100%; never excluded). Another entity with a blank ownership is `not measured`: its accounts are consolidated in full and only its NCI is withheld (see `nci`) |
| `entities[].tb_source` | `{system, via, as_of}` | Required | `via` is `connector` or `export`. Rule 7 |
| `entities[].included` | boolean | Required | `false` when the trial balance is missing or the rate is missing |
| `entities[].excluded_reason` | string or null | Required when `included` is `false` | E.g. "trial balance not in export folder: not measured" or "no GBP rate: unpriced, not converted" |
| `entities[].close_state` | `{period_closed, reconciled, as_of}` or `not checked` | Degrades | Carried forward from [close-status.md](close-status.md) by `consolidate.py --close-status` (v1.4). `not checked` when no close status was received, or it has no row for the entity |
| `fx_rates` | list of `{currency, period_average, period_end, historical, source}` | Required for each foreign-currency entity | `source` is "supplied in chat, <date>" unless a rate source is configured |

### The consolidated statements (reporting currency)

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `trial_balance` | list of `{platform_account, name, debit, credit}` | Required | Includes a line holding unmapped balances pending approval, so the TB still balances and the amount stays visible |
| `pl` | list of `{platform_account, name, amount}` | Required | P&L translated at the period average rate |
| `pl_totals` | `{revenue, net_income, nci, net_income_attributable}` | Required | Canonical figures. Each is a number only when every check below is present with a difference of zero; otherwise each is withheld, `{value: null, reason, blocked_by}`, per rule 10 |
| `balance_sheet` | list of `{platform_account, name, amount}` | Required | Translated at the period-end rate; equity at historical rate |
| `cta` | list of `{entity_id, translated_assets, translated_liabilities, translated_equity, cta, status}` | Required for each foreign-currency entity | CTA = translated assets − translated liabilities − translated equity. `status` (v1.2) is `computed_by_formula` (the standard formula on this period's balances) or `supported` (tied to an equity roll-forward with historical rates). the consolidator emits `computed_by_formula` |
| `nci` | list of `{entity_id, subsidiary_net_income, ownership_pct, nci, status}` | Required for each entity under 100% | NCI = subsidiary net income × (1 − ownership %). `status` (v1.2) as for `cta`. the consolidator emits `computed_by_formula`. Acquisition-date NCI allocation is not modelled. v1.3: an entity with a blank ownership has `status: withheld`, `nci` withheld `{value: null, reason, blocked_by: [entities.<id>.ownership_pct]}`, and `pl_totals.nci` and `pl_totals.net_income_attributable` are withheld the same way; revenue and net income stand |
| `consolidated_cash` | `{total, currency, lines: [{platform_account, name, amount}], basis}` | Degrades (v1.3) | Balance-sheet asset lines named cash or bank, after proposed eliminations. `total` is withheld with `pl_totals` when a required check fails, and `not measured` when no line is named cash or bank |

### Eliminations and exceptions

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `eliminations` | list of `{type, entities, amount, net_income_effect, state, matched_on}` | Required | `type`: `ic_receivable_payable`, `revenue_cogs` or `investment_vs_equity`. `state` is `proposed` at emit, or `not proposed` with `not_checked_reason`. v1.3: a receivable/payable or revenue/cost elimination is proposed only when the account pair names each other and the descriptions match; `matched_on` (optional) says what matched, in plain words. From 2.6.0 both sides must also be identified by the ERP's trading partner or the approved intercompany map; a pair with any side found by account name alone goes to `ic_candidates_for_approval` instead, even when its balances tie |
| `unmatched_intercompany` | list of `{type, entities, accounts, reason}` | Degrades (v1.3) | Intercompany accounts not eliminated because the descriptions did not match ("licence" against "management fee"). Each is also a provisional reason |
| `ic_candidates_for_approval` | list of `{entities, accounts, amount, mismatch, matched_on, balances_tie, state}` | Optional | Intercompany pairs with any side found by account name only, whether or not they tie (`balances_tie` reports an exact match): `state: awaiting approval`, never eliminated until a person approves the pairing into the intercompany map. Pairs identified by ERP trading partner or the approved map are eliminated as usual |
| `ic_map_rows_without_approver` | list | Optional | Intercompany map rows with no approver; listed, never used |
| `ic_pairs` | list of `{entity_a, entity_b, a_receivable_from_b, b_payable_to_a, mismatch, above_materiality, not_checked_reason}` | Required | Every pair, not only mismatches. Mismatch = A receivable from B − B payable to A, in reporting currency. A pair with one side unreadable carries that balance, `mismatch` and `above_materiality` as `not checked` and gives `not_checked_reason`; it is never `above_materiality: false`. `not_checked_reason` is null for a checked pair |
| `unmapped_accounts` | list of `{entity_id, account_verbatim, balance, currency, status}` | Required | Present even when empty. `status` is `awaiting_approval` |
| `close_open_items` | list of `{entity_id, type, difference, currency}` | Degrades (v1.4) | Every `open_items` row of the close status, with its entity, in its own currency. Empty when none, or when no close status was read (then each `close_state` is `not checked`) |
| `checks.debits_equal_credits` | `{debits, credits, difference, scope}` | Required | Consolidated trial balance before proposed eliminations |
| `checks.debits_equal_credits_after_proposed_eliminations` | `{debits, credits, difference}` | Required | v1.2. The same test after the proposed eliminations are applied |
| `checks.net_income` | `{sum_entity_net_income, eliminations_net_income_effect, nci, net_income_attributable, difference}` | Required | Sum of entity net income − eliminations − NCI = consolidated net income attributable |
| `checks.balance_sheet` | `{debit_balances, credit_balances, current_period_net_income, difference}` | Required | v1.2. Balance-sheet debit balances − credit balances − current-period net income, after proposed eliminations. Emitted by `consolidate.py`; it was always computed, and is now on the contract. It is arithmetic: it balances through the CTA line by construction, so it is never described as an independent balance-sheet check (see `balance_sheet_independent`) |
| `checks.balance_sheet_independent` | `{difference, evidence}` or null | Degrades | v1.2. A balance-sheet tie built from an equity roll-forward, independent of the CTA plug. Null when no roll-forward evidence was supplied, and then the consumer says the balance sheet was tied only through CTA |
| `diagnostics` | list of `{name, value, basis, why_not_canonical}` | Optional | v1.2, rule 10. Illustrative figures (e.g. what consolidated revenue would be if a failed check tied). A consumer never reads them as canonical |
| `materiality` | `{variance_pct, dollar_floor, currency, intercompany_tolerance}` | Required | `variance_pct`, `dollar_floor`, `currency`: the config's exception materiality, as read. v1.3: `intercompany_tolerance` is the amount intercompany mismatches were judged against (the confirmed intercompany tolerance, or a floor the user named in the run), or `not checked` when there was none. Mismatches are never judged against the reconciliation tolerance or the exception materiality |

---

## What is deliberately not on this contract

- **EBITDA.** The consolidator's calculations do not produce it. The board pack
  computes reported EBITDA from the P&L lines, and
  [board-pack-figures.md](board-pack-figures.md) carries it on.
- **Budget and prior year.** They come from the ERP, read by `variance-drivers`
  and `board-pack-builder` themselves.
- **Approval of eliminations.** The consolidator *proposes* them. They cross
  as `proposed`, and the consumer says so.

## Quarters

A quarter is **the sum of the three monthly consolidated closes, as translated
in each close**, with no re-translation at a quarterly rate. Every consumer
that needs a quarter (`board-pack-builder`, both modes) reads
the same three saved files from `handoffs/` and names each by its sha256, so
two consumers' quarters can only differ if their files differ. A quarter is
withheld if any of the three months is missing or has a withheld figure.
Where a consumer's tie-out still differs, it prints both values with their
basis and source digests and keeps the flag: a KPI with a tie-out mismatch
is flagged, not held.

---

## Worked example

August, three entities, rates supplied by the controller. One intercompany pair
is above materiality, one account is unmapped, and the UK has not closed.

```yaml
contract: consolidated-close
contract_version: "1.4"
portco: "Example Co"
period: {period_id: FY26-P08, start: 2026-08-01, end: 2026-08-31}
reporting_currency: USD
platform_entity: EX-US
generated_at: 2026-09-08T10:15:00-06:00
provisional_reasons:
  - "EX-UK period not closed: journal_entries_booked false (close status as of 2026-09-05)"
  - "1 unmapped account awaiting approval (AO-CA 4850)"
  - "4 eliminations proposed, not approved"

entities:
  - {entity_id: EX-US, entity_id_verbatim: "Example Co Inc.", currency: USD, ownership_pct: 1.00, tb_source: {system: netsuite, via: connector, as_of: 2026-09-08T09:50:00-06:00}, included: true, excluded_reason: null, close_state: {period_closed: true, reconciled: "not checked", as_of: 2026-09-05}}
  - {entity_id: EX-UK, entity_id_verbatim: "Example Co UK Ltd", currency: GBP, ownership_pct: 1.00, tb_source: {system: sage_intacct, via: export, as_of: 2026-09-07T23:00:00+01:00}, included: true, excluded_reason: null, close_state: {period_closed: false, reconciled: "not checked", as_of: 2026-09-05}}
  - {entity_id: AO-CA, entity_id_verbatim: "Add-on Co Corp.", currency: CAD, ownership_pct: 0.80, tb_source: {system: business_central, via: connector, as_of: 2026-09-08T09:52:00-06:00}, included: true, excluded_reason: null, close_state: {period_closed: true, reconciled: "not checked", as_of: 2026-09-05}}

fx_rates:
  - {currency: GBP, period_average: 1.27, period_end: 1.28, historical: "per equity account, schedule attached", source: "supplied in chat, 2026-09-08"}
  - {currency: CAD, period_average: 0.73, period_end: 0.74, historical: "per equity account, schedule attached", source: "supplied in chat, 2026-09-08"}

pl_totals:
  revenue: 12445000              # 8,200,000 + 2,540,000 + 1,825,000 − 120,000 IC revenue
  net_income: 2002480            # 1,240,000 + 309,880 + 452,600
  nci: 90520
  net_income_attributable: 1911960

cta:
  - {entity_id: EX-UK, translated_assets: 6400000, translated_liabilities: 2100000, translated_equity: 4180000, cta: 120000, status: computed_by_formula}
  - {entity_id: AO-CA, translated_assets: 5328000, translated_liabilities: 2183000, translated_equity: 3190000, cta: -45000, status: computed_by_formula}

nci:
  - {entity_id: AO-CA, subsidiary_net_income: 452600, ownership_pct: 0.80, nci: 90520, status: computed_by_formula}

eliminations:
  - {type: revenue_cogs, entities: [EX-US, AO-CA], amount: 120000, net_income_effect: 0, state: proposed}
  - {type: ic_receivable_payable, entities: [EX-US, EX-UK], amount: 176640, net_income_effect: 0, state: proposed}
  - {type: ic_receivable_payable, entities: [EX-US, AO-CA], amount: 39960, net_income_effect: 0, state: proposed}   # the amount both sides carry; the 55,040 mismatch stays flagged
  - {type: investment_vs_equity, entities: [EX-US, AO-CA], amount: 2552000, net_income_effect: 0, state: proposed}

ic_pairs:
  - {entity_a: EX-US, entity_b: EX-UK, a_receivable_from_b: 180000, b_payable_to_a: 176640, mismatch: 3360, above_materiality: false, not_checked_reason: null}
  - {entity_a: EX-US, entity_b: AO-CA, a_receivable_from_b: 95000, b_payable_to_a: 39960, mismatch: 55040, above_materiality: true, not_checked_reason: null}

unmapped_accounts:
  - {entity_id: AO-CA, account_verbatim: "4850 Subvention income", balance: 18500, currency: CAD, status: awaiting_approval}

checks:
  debits_equal_credits: {debits: 58214300, credits: 58214300, difference: 0, scope: "before proposed eliminations"}
  debits_equal_credits_after_proposed_eliminations: {debits: 55325700, credits: 55325700, difference: 0}
  net_income: {sum_entity_net_income: 2002480, eliminations_net_income_effect: 0, nci: 90520, net_income_attributable: 1911960, difference: 0}
  balance_sheet: {debit_balances: 14310000, credit_balances: 12307520, current_period_net_income: 2002480, difference: 0}
  balance_sheet_independent: null    # no equity roll-forward supplied
diagnostics: []

consolidated_cash: {total: 6125000, currency: USD, lines: [{platform_account: "1000", name: "Cash - operating", amount: 6125000}], basis: "balance-sheet asset lines named cash or bank"}

materiality: {variance_pct: 0.05, dollar_floor: 50000, currency: USD, intercompany_tolerance: 50000}   # the confirmed intercompany tolerance

# trial_balance, pl and balance_sheet line lists omitted here for length
```

The checks reconcile in the payload itself: 2,002,480 − 0 − 90,520 =
1,911,960, and 14,310,000 − 12,307,520 − 2,002,480 = 0. All four checks are
present and zero, so `pl_totals` carries numbers. Had `balance_sheet` shown a
difference of 12.00, every `pl_totals` figure would be
`{value: null, reason: "checks.balance_sheet difference 12.00", blocked_by: [checks.balance_sheet]}`,
and any illustrative total would sit in `diagnostics`. The EX-US ↔ EX-UK mismatch of $3,360 is listed but not flagged; the
EX-US ↔ AO-CA mismatch of $55,040 is above the confirmed $50,000 intercompany
tolerance and is flagged. With no confirmed intercompany tolerance, both
non-zero mismatches would be `above_materiality: not checked` with the reason
"no confirmed intercompany tolerance"; the $50,000 exception-materiality floor
is never used in its place.
Both pairs still get a proposed receivable/payable elimination for the amount
both sides carry (176,640 and 39,960); the mismatch itself is never eliminated.
Every pair crosses, so a consumer can tell "checked and within materiality"
from "not checked": a pair with one side unreadable would carry `not checked`
and its reason, never `above_materiality: false`.

---

## Missing behavior for the consumer

| Situation | What the consumer does |
|---|---|
| No consolidated close, multi-entity portco | `board-pack-builder`, both modes: Required, block the financial sections and name `multi-entity-consolidator` |
| Single-entity portco | None expected. `board-pack-builder` reads the ERP directly, in either mode |
| `period` differs from the period requested | Required. Blocks; a close for another period is not this one |
| `provisional_reasons` not empty | Degrades. Use the figures, label every figure from this payload provisional, and repeat each reason |
| An entity with `included: false` | Degrades. Say the consolidated totals exclude it and why, in the payload's own words. Never present the totals as the group's |
| `close_state` is `not checked` | Degrades. Say the close state of that entity was not checked |
| `close_open_items` not empty (v1.4) | Degrades. Repeat each open item with its entity and amount; absent (a 1.3 payload) is not read as none |
| The saved file has no release envelope, or fails `shared/scripts/validate_handoff.py` (v1.4) | Required. Blocks: the close was not saved by the consolidator's script; re-run `multi-entity-consolidator` |
| `unmapped_accounts` not empty | Degrades. State the count and total held unmapped; never move them into a line |
| An elimination with `state: proposed` | Degrades. Use it, and say eliminations are proposed, not approved |
| `checks.*.difference` not zero | Required. Blocks: the consolidation does not tie, and nothing downstream is built on it |
| Any of the four checks (`debits_equal_credits`, `debits_equal_credits_after_proposed_eliminations`, `net_income`, `balance_sheet`) absent, null, withheld or `not checked` | Required. Blocks exactly as a non-zero difference does (rule 10). A check the producer's script emits counts, whether or not an older payload named it |
| A `pl_totals` figure withheld | Required. The consumer's figures built from it are withheld with the same `blocked_by`, and the reason is repeated. Never fill it from `diagnostics` |
| `nci[].status` or `cta[].status` is `computed_by_formula` | Degrades. Use the figure, and say it is computed by the standard formula and not supported by an equity roll-forward. An output a person approves as final statements reads only `supported` values; with none, those lines are labelled diagnostic |
| `checks.balance_sheet_independent` null | Degrades. Say the balance sheet ties only through the CTA line and was not checked independently; never call it checked or passed |
| An `nci` row with `status: withheld` (v1.3) | Degrades. Use revenue and net income; NCI and net income attributable are withheld with the same `blocked_by`; name the entity whose ownership is needed |
| `consolidated_cash` absent (a 1.2 payload) or `not measured` | Degrades. Consolidated cash is not stated; never summed by the consumer |
| An `eliminations` row `not proposed`, or `unmatched_intercompany` not empty (v1.3) | Degrades. Name the accounts and the reason; they are not eliminated |
| A quarter is needed (board pack, sponsor template) | Read the three monthly payloads for the quarter's periods by sha256 and sum them as translated in each close. Never re-translate at a quarter rate, never mix a quarter pulled another way. See "Quarters" above |
| `ic_pairs` with `above_materiality: true` | Degrades. Carry the flag into the consumer's open questions for the CFO |
| `ic_pairs` with `above_materiality: not checked` | Degrades. Name the pair and its `not_checked_reason` as not checked; never count it as within materiality |
| `fx_rates[].source` is "supplied in chat" | Degrades. Name the rates' source in the consumer's figures block |
| Where earlier periods' payloads are kept | `${CLAUDE_PLUGIN_DATA}/handoffs/consolidated-close-<period_id>.yaml`, saved by `multi-entity-consolidator` every time it emits, per [../state-location.md](../state-location.md). A consumer reads the saved file for its period first, naming it with its modified date; a period with none saved is asked for, and one not supplied is not checked |
