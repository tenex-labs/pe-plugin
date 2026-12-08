# Sponsor-reporting mode: the full procedure (Steps 11–16)

**Load this file in full, before Step 11, whenever sponsor-reporting mode is
requested.** It carries every workflow rule for this mode; SKILL.md's own
Workflow section covers only Step 1 (shared) and board-pack mode (Steps
2–10). Step numbering continues straight from board-pack mode so cross-links
elsewhere in this skill (the reference table, the Output section) resolve
without renumbering.

---

### Step 11 — Fix the period and pull each KPI's source

1. Take the period from `portco.fiscal_calendar` (`period_id`, start, end).
2. **Financials.** Multi-entity: apply Step 1's consolidated-close gate (the
   same files board-pack mode reads). A blocked financial KPI is withheld
   `{value: null, reason, blocked_by}` (contract rule 10); the number the
   script would have printed goes only to `diagnostics`, never the template,
   the upload file or a reply. Single entity: read the ERP in
   `portco.systems.erp`, or its export folder when the connector is not live,
   as a monthly P&L CSV passed with `--pl-csv` and no `--close` (columns in
   `sponsor-kpis-and-tieout.md`); blank columns are withheld, never
   zero.
3. **CRM** (`portco.systems.crm`): bookings, pipeline and ARR, per the fund's
   definitions. **HRIS export** (`portco.export_folders` for Workday or ADP):
   headcount and hours.
4. **State freshness first.** One row per source: as of, window covered,
   connector or export. A missing export is listed first. Where two sources
   cover the period only in part, name **exactly two choices** — scope every
   value to the overlap, with its dates on the output, or refresh the lagging
   source and re-run; never narrow silently. An unattended run computes on
   the overlap, labels it provisional, and names both choices.

### Step 12 — Compute each KPI per the fund's definitions

Read `sponsor-kpis-and-tieout.md` before this step.

1. Compute each KPI on the template exactly as the fund's definition in
   `fund.kpi_template.definitions` states it, in code, by running:

   ```
   python3 "${CLAUDE_PLUGIN_ROOT}/skills/board-pack-builder/scripts/kpis.py" \
     --config <pe-config.yaml> --template <KPI template> --period <period_id> \
     --close <consolidated-close file> --pl-csv <monthly P&L> --balances <ERP balances> \
     --headcount <HRIS export> --arr-movements <CRM ARR movements> --fx-rates <rates> \
     --last-period <last upload> --threshold <supplied> --board-pack <board-pack-figures file> \
     --net-income-basis before_nci|after_nci --basis-source "<fund definition | confirmed by …, date>" \
     --run-date <YYYY-MM-DD> --out "${CLAUDE_PLUGIN_DATA}/figures/board-pack-builder-sponsor-<period_id>.json"
   ```

   Name the definition used in the figures block. Never substitute a sector
   or house definition; a KPI the script has no rule for is computed in code
   per its definition, passed back with `--value KID=AMOUNT|source`.
   **A definition that does not settle an inclusion** (bookings or pipeline
   with or without one-time fees, services or multi-year terms): attended,
   ask and pass the answer with `--definition-answer`; unattended, leave the
   KPI not measured and list it as a CFO question. Never choose.
2. Compute **FTE = full-time + part-time hours ÷ standard hours**. Without
   standard hours, the part-time hours are unpriced, not converted: FTE is
   not computed, the full-time count is shown alone and labelled as only
   that, and revenue per FTE is not computed. A part-time employee with blank
   scheduled hours is not measured and left out by name; FTE is computed over
   everyone else and labelled partial, per `sponsor-kpis-and-tieout.md`.
3. Compute adjusted EBITDA from the financials and the config add-back list,
   per the fund's definition. **Each KPI's net income basis comes from that
   KPI's own fund definition — never copied from the board-pack payload**,
   which is the tie-out's comparator. Full rule (including the K03/K10
   basis-isolation and the "per the board pack" case) is in
   `sponsor-kpis-and-tieout.md` ("The EBITDA KPI's net income
   basis").
4. A KPI whose definition needs data none of the sources returned is not
   measured: its row says which input was missing. Never 0. A KPI in a
   currency other than the template's is unpriced, not converted.

### Step 13 — Check each value against last period

Read last period's values: supplied in chat, or from the prior upload file
the user provides; not supplied, every value's check reads **not checked**,
never "no breaks." Flag each value whose |change %| vs. last period exceeds
the threshold (supplied in chat), and each value that changes sign, regardless
of size. A value not measured this period runs neither check. A value that
passes both goes in the "Checked, nothing wrong" block, one line each with its
change %, never numbered and never in the flag count. Full rules, including
last-period-zero handling, are in `sponsor-kpis-and-tieout.md`
("The period-over-period check").

### Step 14 — Tie out to the board pack

Read the `board-pack-figures` payload. Absent: fill the template; the tie-out
is not checked, and the output says so. A different `period_id` blocks the
tie-out. Compare template revenue to `revenue`, and template EBITDA to the
board figure the fund's definition names (`reported_ebitda.value` or
`board_adjusted_ebitda`); where the definition names neither, show both
comparisons and flag the basis as unresolved. **Any non-zero difference is
flagged** with both figures, both bases and the sha256 of the source closes on
each side — **no tolerance is applied, and the flag never holds the KPI**. A
withheld board-pack figure, or a payload missing `upstream_checks` or
`source_closes`, leaves that comparison withheld with the same reason, never
filled from `diagnostics`. Say the board pack is unreviewed beside the tie-out
when `cfo_review_state: pending`, and repeat its `provisional_reasons` there.
A tie with no difference goes in "Checked, nothing wrong." The tie-out result
is this mode's own output; it is never written back into the board-pack
payload. Full rules are in `sponsor-kpis-and-tieout.md` ("The
tie-out").

### Step 15 — Fill the template and format the upload file

1. **Build the figures block first, in code**, then write from it. Every value
   in the template, the upload file, a flag or a reply appears in the block
   with the same value and its source. With no code execution, mark the block
   "counted by reading, not computed — verify before relying on it."
2. Fill the fund's KPI template in its own layout; never restyle it.
3. Format the upload file per `fund.upload_format`. Emit it as a draft under
   `**Draft for your review, not sent: KPI upload file, <period>**` with its
   header line, ending `**End of draft: KPI upload file**`. Do not upload it.
4. Read each draft body alone against the reject list in
   `../../../shared/secret-config.md` and reject it if it holds a flag, a tie-out
   note, the figures block, a margin the template does not ask for, another
   portco's name, or a credential. See `sponsor-template-and-upload.md`.

### Step 16 — Draft replies to ad hoc requests

1. Answer each request only from data read this session. Every figure in a
   reply cites its data and its source: system or export, "as of," and the
   query or filter.
2. Data that is not available is said to be not available, with the reason.
   A negative claim cites the query that returned nothing; where search may
   be incomplete, say "not found by search."
3. Emit each reply under `**Draft for your review, not sent: Reply to the
   fund, <request>**`, with To and Subject outside and the body alone in a
   plain `text` block, checked against the same reject list.

---

Return to SKILL.md for the Approval gates, Output, Edge cases, Degradation,
Handoffs and Reference files sections, which cover both modes.
