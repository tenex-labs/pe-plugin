# The consolidation script — how to run it and what it prints

Load this at Step 8.

`scripts/consolidate.py` computes every figure this skill reports: the
translation, CTA, the intercompany match, the proposed eliminations, NCI, the
statements and both checks. It uses the Python standard library only, Decimal
arithmetic, and rounds money to 2 dp half-up after translating each line.
Apart from `executed_at` (the clock), the same inputs give byte-identical
output every run. Figures are quoted from its
JSON, per [../../../shared/computed-figures.md](../../../shared/computed-figures.md);
nothing is recomputed by hand.

```
python3 "${CLAUDE_PLUGIN_ROOT}/skills/multi-entity-consolidator/scripts/consolidate.py" [options]
python3 "${CLAUDE_PLUGIN_ROOT}/skills/multi-entity-consolidator/scripts/consolidate.py" --selftest
```

The script sits in `scripts/` beside SKILL.md, so a session without
`${CLAUDE_PLUGIN_ROOT}` runs it from the skill folder's own path.

---

## Options

| Option | What to pass | When absent |
|---|---|---|
| `--config` | `${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml` (or a `.json` copy) | Required |
| `--period` | The `period_id` being consolidated | Required |
| `--tb` | One entity trial-balance CSV per entity, repeated (columns `entity_id, period_id, account, account_name, account_type, debit, credit, currency`) | An entity in the config with no file is excluded, **not measured** |
| `--mappings` | `${CLAUDE_PLUGIN_DATA}/trackers/multi-entity-consolidator.csv` | A missing file is no saved mappings; every non-platform account is unmapped |
| `--fx-average CCY=RATE` | Period average, as the user supplied it | That entity is **unpriced, not converted** |
| `--fx-end CCY=RATE` | Period end, as supplied | Same |
| `--fx-historical CCY:ACCOUNT=RATE` | One per equity account (or `CCY=RATE` when the user gives one rate for all equity) | Same; the missing account is named |
| `--fx-source` | `"supplied in chat, <date>"` | Printed as "not stated" |
| `--ic-test` | `dollar_floor`, `pct_of_receivable` or `both`: the test the user chose | With a confirmed intercompany tolerance, `dollar_floor` at that amount; with none, mismatches computed and a non-zero one's `above_materiality` is `not checked` ("no confirmed intercompany tolerance") |
| `--ic-floor` | A floor the user names in this run (overrides the confirmed intercompany tolerance) | The confirmed intercompany tolerance (`portco.policies.intercompany_tolerance`), only when complete (amount, currency, who confirmed it and when) and in the reporting currency. **Never** the reconciliation tolerance, `materiality.dollar_floor` or any other number |
| `--ic-pct` | A % the user names in this run | None: the % test is not checked. Never `materiality.variance_pct` |
| `--propose ENTITY\|ACCOUNT VERBATIM\|MAPPED ACCOUNT\|BASIS[\|WHY]` | One per mapping the reply proposes (Step 4). `BASIS`: `number_and_name` (same number and name in both charts), `description` (the entity's own description matches), `name_only`, `judgement` | No `mapping_proposals`. A bad basis exits 2 |
| `--close-status` | The saved close status for this period (`${CLAUDE_PLUGIN_DATA}/handoffs/close-status-<period_id>.yaml`), every run that has one | Each entity's `close_state` is `not checked`, and `close_status.statement` says so |
| `--close-reason` | A provisional reason the user gives that the close-status file does not carry, repeated. Kept for older runs that passed the close status as text | With `--close-status`, the file's reasons come first and these are added after it, each once |
| `--handoff-out` | `${CLAUDE_PLUGIN_DATA}/handoffs/consolidated-close-<period_id>.yaml`, every run | Nothing is saved; never build the payload by hand instead |
| `--cta-equity-basis` | `incl_period_ni` (default) or `excl_period_ni` | Default; the other basis is still printed |
| `--ic-map` | The approved intercompany map, `trackers/multi-entity-consolidator-intercompany.csv` (see [intercompany-and-eliminations.md](intercompany-and-eliminations.md)); trial balances may also carry an optional `trading_partner` column | Always pass it. Left off, the script reads that file from the data folder when it exists; with none, trading partner, then account-name candidates only |
| `--ic-accounts` | A JSON list of `{role, entity_id, account, counterparty}` (roles `receivable`, `payable`, `ic_revenue`, `ic_cost`, `investment`) when the user names the intercompany accounts | Identified by account name, below |
| `--run-date` | The date the run is for, only when the user states one | Today, from the system clock |
| `--out` | A path to keep a copy of the JSON | stdout only |
| `--report-dir` | `${CLAUDE_PLUGIN_DATA}/reports`, every run | No report file; `mapping_summary` and `reports` are not printed |

Never pass a value the user did not give and the config does not hold. A
missing input is reported by the script as missing; that is the correct
output.

## How it reads the trial balances

- `account_type` `asset`, `liability`, `equity` are balance sheet; every other
  type is P&L. P&L totals (revenue, COGS, opex, other income, D&A, interest,
  tax) are by the source line's own type, so a mapping never moves revenue.
- The platform entity's accounts are the platform chart and map to themselves.
  Every other account maps only through a tracker row matching `entity_id`
  and `account_verbatim` (`<account> <account_name>`) exactly.
- An unmapped account is held on `UNMAPPED-<entity>-PL` or `-BS`, "Unmapped,
  awaiting approval," and a held P&L balance counts in net income. That key
  is internal, not an account code: the reply shows each held line as
  `held_unmapped_lines[].shown_as` ("unmapped: 61950 Ramp card clearing").
  No account code is ever created, for a held line or a proposal.
- **Blank ownership.** The platform entity consolidates at 100% (never
  excluded; `ownership_basis` says so). Another entity with blank ownership
  is consolidated in full; only its NCI is withheld (`nci[].status:
  withheld`), with `pl_totals.nci` and `net_income_attributable` withheld
  (`blocked_by: entities.<id>.ownership_pct`) and its `investment_vs_equity`
  elimination not proposed. Revenue and net income stand.
- Intercompany accounts are identified by name: `intercompany`, `due to` or
  `due from` on a balance-sheet account, `intercompany` on a P&L account,
  `investment in` on an asset, each with exactly one other entity's name in
  it. `ic_accounts_identified` lists every account it used and why. Identification is by name only;
  an account the names do not catch is not treated as intercompany.
- **An elimination needs matching descriptions.** After the account pair
  names each other, the words left in each account name once the
  intercompany, side (receivable, revenue, cost) and entity words are
  removed must agree: both general ("Intercompany receivable - Sister Co"
  against "Intercompany - Platform Co"), or sharing a word ("licence
  revenue" against "licence cost"). A description on one side only, or two
  that share no word ("licence" against "management fee"), is doubted: no
  elimination, the accounts go to `unmatched_intercompany` with the reason,
  and a provisional reason names them. Each proposed elimination carries
  `matched_on`, which says what matched; quote it, never describing the
  match as something a tool did.

## What it prints

One JSON object. The fields the payload and the output draw on:

| Field | Use |
|---|---|
| `executed_at`, `run_date`, `run_date_basis` | The clock time of this run (copy into `generated_at`), and the date it ran for |
| `future_dated` | Each source dated after the run date, with its date and basis (file name date, `--fx-source` date, or file modified time when the file carries no date). Listed first in Sources; its figures are flagged provisional |
| `headline` | Any check that does not tie, or a blocking config state. Lead with it |
| `provisional_reasons` | Every blocker: the close status's reasons first (an entity not closed, or its close not checked, naming the signals; one line while close blockers stand), then the script's own |
| `entities[].close_state` | `{period_closed, reconciled, as_of}` from the close status, or `not checked` (no file, or no row for the entity) |
| `close_status` | `read`, the file and its `as_of`, and `notes`: each reconciliation not checked or open, with its reason; each close signal read from an export, with its date; a status older than the trial balances; a status that does not record its blockers. Say each one |
| `close_open_items`, `close_blockers` | Every `open_items` row with its entity and amount (for the exceptions report), and every close blocker with its owner and next action |
| `handoff_written`, `handoff_check`, `saved_line` | With `--handoff-out`: the saved payload, `pass` from the contract check, and the save line to quote |
| `figures` | The figures block rows: `figure`, `value`, `display`, `computed_from`, `source`, `filter` |
| `entities`, `entity_pl_totals` | Per entity: included or why not, and revenue / net income in its own and the reporting currency |
| `fx_rates`, `cta`, `cta_other_basis` | Rates as passed; CTA on the chosen basis and on the other |
| `trial_balance`, `trial_balance_after_proposed_eliminations` | Consolidated TB with the CTA and unmapped lines, before and after the proposed eliminations |
| `pl`, `pl_totals`, `balance_sheet` | Statements after proposed eliminations (`pl` amounts are credit − debit). `pl_totals.revenue`, `net_income`, `nci` and `net_income_attributable` are withheld, `{value: null, reason, blocked_by}`, when any of the four required checks does not tie or did not run (contract rule 10) |
| `diagnostics` | The withheld totals' computed values, each with `why_not_canonical`. Never quoted as canonical |
| `ic_pairs`, `eliminations`, `nci`, `unmapped_accounts` | Contract fields, in contract shape |
| `checks`, `checks_status` | Debits = credits (before and after eliminations), the net income tie-out, the balance sheet balance, and `balance_sheet_independent`. Each has `status` `ties`, `does not tie` or `not checked`; one that could not run has `difference: null`, never 0. `balance_sheet_independent` stays not checked without equity roll-forward evidence, because the CTA formula balances the balance sheet by construction |
| `mapping_summary` | With `--report-dir`: per entity, `accounts`, `own_chart` (the platform entity), `mapped_approved_earlier` and `unmapped_awaiting_approval` (`not measured` for an entity with no trial balance). The reply's mapping summary is built from it |
| `reports` | With `--report-dir`: each report file written (`files`, `rows`, `saved_line`). Always `reports/multi-entity-consolidator-mappings-<period>.csv`, every account of every entity, unmapped first and grouped by entity, with entity, source account, account name, type, local balance and currency, the balance in the reporting currency (currency in the header), the mapped account, status and who approved it. With more than 15 intercompany pairs, also `reports/multi-entity-consolidator-ic-pairs-<period>.csv`, flagged and not-checked pairs first. Quote the `saved_line` beside the summary |
| `provisional` | `blocker_count` (one per `provisional_reasons` entry), `saved_line_note` ("Provisional: 3 blockers.", empty when none) and `saved_line_lead` for the consolidated close's save line (Step 9) |
| `consolidated_cash` | `total` (reporting currency), `lines` (each balance-sheet asset line named cash or bank) and `basis`. Withheld with `pl_totals` when a required check fails; `not measured` when no line is named cash or bank |
| `balance_sheet_check` | Always `not checked`, with `statement` (what an independent check needs: an equity roll-forward for each entity). Print the statement and stop; `checks.balance_sheet` is arithmetic only and its `scope` says so |
| `held_unmapped_lines` | Each held line's internal key and `shown_as` ("unmapped: <accounts>"), the words the statements use |
| `mapping_proposals` | With `--propose`: each proposal with `state` `proposed` (confident) or `needs a decision` (name match only, judgement call, or a mapped account not on the platform chart, shown as "unmapped: <description>"), its `reason` and `shown_as`. `unmapped_accounts[].proposal` carries the same `shown_as`; `mapping_summary` counts `proposed` and `judgement_calls` |
| `unmatched_intercompany` | Intercompany accounts with no elimination because the descriptions did not match, with the reason |
| `intercompany_tolerance` | The tolerance read (amount, currency, status, complete, missing parts, reason). `materiality.intercompany_tolerance` is the amount mismatches were judged against, or `not checked` |
| `nci_cta_status` | Every `nci` and `cta` row carries `status: computed_by_formula` and `use`: computed by formula, diagnostics, never supported figures for approved statements without the NCI acquisition-date allocation and the CTA equity roll-forward |

Money values are exact strings (`"303600.00"`); `display` carries the same
value formatted (`303,600.00 USD`). Absent values are the literal strings
`not measured`, `not checked` or `unpriced, not converted`, never `0`.

The script writes no file other than `--out`, the report files under
`--report-dir` and the payload under `--handoff-out`, and decides nothing the
user is asked about. It does not save
mappings: that is Step 4 item 6.

## The saved payload (`--handoff-out`)

The script builds the `consolidated-close` payload (contract 1.4) from its own
output, adds the release envelope (release state `review_only` while any
provisional reason stands, those reasons as its blockers), and checks it
against the contract before writing it. A payload that fails is not saved: the
run exits 2 with the reason. The saved file is read back and checked again. A
`.yaml` path holds the envelope block above the payload fields; a `.json` path
holds `{envelope, payload}`.

## When it fails

A close status for another period, or one whose blocker count disagrees with
its blockers, blocks the run the same way. A bad or missing input exits with code 2 and one line on stderr
(`consolidate.py: ERROR: ...`), and prints nothing on stdout. Report that line,
say no figures were computed, and stop. Do not fall back to computing by hand.
