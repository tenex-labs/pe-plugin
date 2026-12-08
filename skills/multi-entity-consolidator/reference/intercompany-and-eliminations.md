# Intercompany, eliminations, NCI and the checks

Load this at Steps 6–8.

The calculations, verbatim:

```
Intercompany mismatch = entity A receivable from B − entity B payable to A (in reporting currency);
  flagged above the materiality threshold.
Eliminations: intercompany receivables/payables, revenue/COGS, and investment in subsidiary vs. subsidiary equity.
Non-controlling interest = subsidiary net income × (1 − ownership %).
Check: consolidated debits = credits; sum of entity net income − eliminations − NCI = consolidated net income attributable.
```

---

## Matching pair by pair

- **Every pair crosses**, not only mismatches. Each row: `entity_a`,
  `entity_b`, `a_receivable_from_b`, `b_payable_to_a`, `mismatch`,
  `above_materiality`. A reader must be able to tell "checked and within
  materiality" from "not checked."
- **Both balances in reporting currency**, from the same translation run.
- **One side unreadable** (the entity is excluded, or its trial balance has no
  intercompany account for the counterparty that the other side shows): the
  pair is not checked, with the reason. A missing payable is not a zero payable.
  In `ic_pairs` the unreadable balance, `mismatch` and `above_materiality` are
  `not checked` and `not_checked_reason` names why; never
  `above_materiality: false`. A checked pair carries `not_checked_reason: null`.
- **Above materiality** for an intercompany pair means above the confirmed
  **intercompany tolerance** (`portco.policies.intercompany_tolerance`:
  amount, currency, who confirmed it and when). It is never borrowed from
  the reconciliation tolerance, exception materiality or any other number,
  and an unconfirmed or incomplete one is not applied. With none, every
  non-zero mismatch is "not checked: no confirmed intercompany tolerance",
  and the run names it as a decision: what intercompany difference is
  acceptable; it blocks flagging intercompany mismatches; the controller or
  CFO confirms it (save it to the setup through onboard-portco), or gives
  a floor for this run (`--ic-floor`). When two sources state different
  limits (a close checklist says 10,000, a policy memo 2,500), show both
  with their sources and ask which applies; never take the looser one. The
  output states the test applied.
- **Pairs within materiality** go in the "Checked, nothing wrong" block,
  outside the exception count.
- **Narrative is not a balance.** "Add-on Co's payable to US was settled in
  July" is per note text, not a data join. The match runs on the balances.

## The three eliminations, proposed

| Type | What is eliminated | Net income effect |
|---|---|---|
| `ic_receivable_payable` | Intercompany receivables against payables | None on net income |
| `revenue_cogs` | Intercompany revenue against the counterparty's COGS, for the amount both sides carry | None on net income; the revenue or cost it does not cover stays visible on its line (the method used, said beside the row) |
| `investment_vs_equity` | The parent's investment in a subsidiary against the parent's share (ownership %) of the subsidiary's equity accounts at historical rate, capped at the investment | None on net income; the residual investment stays visible |

**Propose only what matches.** An elimination is proposed only when the
account pair names each other **and** the descriptions agree: both general
intercompany accounts, or a shared description ("licence revenue" against
"licence cost"). "Licence revenue" against "management fee" is two
unrelated lines: no elimination, both listed as unmatched with the reason,
and named as a provisional reason. Amount and counterparty alone never make
a match. In the reply, say what matched from the script's `matched_on`
("PL-US receivable 1260 Intercompany receivable - Sister Co against
SC-UK payable 2150-UK Intercompany - Platform Co: both general
intercompany accounts naming each other"), never as something a tool did.

**How intercompany accounts are identified, in order of authority.**

1. **ERP trading partner.** A trial-balance line with a `trading_partner`
   value naming an entity in the setup is intercompany with that entity,
   whatever the account is called. A value naming no entity is listed, not used.
2. **Approved intercompany map**, `trackers/multi-entity-consolidator-intercompany.csv`
   in the plugin data folder (`entity_id, account, role, counterparty,
   approved_by, approved_at`), passed as `--ic-map`. A row with no approver
   is listed under `ic_map_rows_without_approver` and never used.
3. **Account name** (intercompany / due to / due from / investment in + an
   entity name). This only finds candidates. Any pair where either side was
   found only by name, including one whose other side is identified, goes
   to `ic_candidates_for_approval` with `state: awaiting approval`, and
   nothing is eliminated for it, even when the balances tie (`balances_tie:
   true` says they do; equal amounts are not proof it is the same item). Ask
   who approves each pairing; on a yes, append its rows to the intercompany
   map (with `approved_by` and `approved_at` with zone) and give the save
   sentence. The next run uses it as an approved map.

Pairs found by trading partner or the approved map skip the description
check below: the ERP or the approver has already said what they are.

Each carries `entities`, `amount`, `net_income_effect` and `state: proposed`.
`scripts/consolidate.py` computes every row; it identifies the intercompany
accounts by account name (see
[consolidation-script.md](consolidation-script.md)), and the output names
which accounts it used.
The skill never marks one approved. For a mismatched pair, follow the consolidated-close contract's worked
example (EX-US/AO-CA: 39,960, the amount both sides carry), say so beside the
row, and leave the mismatch visible on the exceptions report rather than
absorbed.

Intercompany revenue and COGS are identified by account name only, and the
output lists the accounts used. A difference between the investment and the
subsidiary's equity is left visible as a residual, never plugged or treated.

## NCI

For each entity with `ownership_pct` under 1.00:

```
NCI = subsidiary net income × (1 − ownership %)
```

Subsidiary net income is the entity's translated net income. Print the inputs
and the result in the figures block.

**Blank ownership.** The platform entity is the parent and consolidates at
100%; it is never excluded for a blank ownership. Another entity whose
ownership is blank is consolidated in full, and only what depends on
ownership waits: its NCI, the net income attributable, and its
investment-vs-equity elimination are withheld until ownership is given.
Say which entity, and ask for its ownership %.

## The checks

```
debits − credits = 0
sum of entity net income − eliminations_net_income_effect − NCI − net_income_attributable = 0
```

**The balance sheet is not independently checked.** `checks.balance_sheet`
is arithmetic: it balances through the translation adjustment (CTA) line by
construction. Say so, say what an independent check needs (an equity
roll-forward for each entity: opening equity, the period's net income,
dividends and other movements, at historical rates), and stop. Never say or
imply the balance sheet was checked or passed.

**Consolidated cash** is printed from `consolidated_cash`: the total and each
cash or bank line, in the reporting currency.

A held, unmapped P&L balance ("Unmapped, awaiting approval") counts in its
entity's net income and in consolidated net income, so the check runs; the
output says so beside the figure.

Print every term. A non-zero difference is the headline of the output, carried
in `checks.*.difference`, and never plugged. Consumers block on it, per
[../../../shared/contracts/consolidated-close.md](../../../shared/contracts/consolidated-close.md).
