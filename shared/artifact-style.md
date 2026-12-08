# Artifact style — the house look

**Shared across the plugin.** One plain style so every draft a skill produces
reads as the same product. These are working documents for a CFO, a controller,
an AR team or an account manager. Legible and defensible beats decorated: no
hero banners, no illustrations, no marketing copy.

**Every output is a draft, produced in the conversation.** Microsoft 365 is
read-only by default and Teams has no write path, so the user places every
draft themselves. Files the plugin keeps go to the plugin data folder, per
[state-location.md](state-location.md).

---

## Which form

| Output | Form |
|---|---|
| A short answer or a single figure | The chat reply. No page |
| A report, ranked list or status note (AR priority list, close status note, variance commentary, health flags, readiness gaps) | Markdown by default; an HTML page in this style when the user will refer back to it, print it or take it into a meeting |
| A tracker | The skill's tracker file (spreadsheet or log), per [state-location.md](state-location.md) |
| A document in someone else's template (board pack, KPI template and upload file, compliance certificate) | **The recipient's own template**, from the config. Never restyled into the house look |
| An email (dunning, outreach, kickoff, follow-up, ad hoc reply) | A labelled draft: the label, To and Subject outside, the body alone in a plain `text` block, per [secret-config.md](secret-config.md) |

That template row matters. The board pack follows the sponsor's template, and
the compliance certificate follows the credit agreement. House styling either
would be wrong, not nicer.

**State the delivery format at the start**, in the opening lines of
[run-ux.md](run-ux.md), before any work. A template document is delivered as
a native file (.pptx, .xlsx, .docx) **only when the template's bytes are
available** to the run (read as a file, not as extracted text). Otherwise the
header says, word for word, *delivered as text: template bytes unavailable*,
and the draft follows the template's sections and order as text, cell by cell
or slide by slide. It never claims to be the template file.

---

## The order every report follows

1. **Header**: the portco, the job of the page in one line, the period, the
   delivery format, and when it was generated. `generated_at` and
   `executed_at` come from the clock in code (`pc.now()`, or a `date`
   command), never typed (see [computed-figures.md](computed-figures.md),
   "Run clock").
2. **Sources, with "as of" dates** — required on anything built from an
   export or a connector, before any number, per
   [absent-is-not-zero.md](absent-is-not-zero.md). One row per source: as of,
   window covered, connector or export. A stale or missing source is listed
   first. A source that could not be read is a row, never an omission.
   Each source is named in plain words ("your saved setup", "the SAP export
   folder"), never by config path, per [run-ux.md](run-ux.md).
3. **The figures block**, per [computed-figures.md](computed-figures.md).
4. **Findings**, each with two or three example rows, never only a count. Then
   the "Checked, nothing wrong" block where the skill has one. A long table
   follows "Long tables and numbers" below: summary and decisions in the
   reply, the full table in a report file.
5. **Drafts awaiting a yes**, each labelled *awaiting approval*, per
   [approval-gates.md](approval-gates.md).
6. **Outbound documents**, each as its own labelled draft, per [secret-config.md](secret-config.md).

Around that body, the run opens and closes per [run-ux.md](run-ux.md): four
opening lines, progress at saved milestones and up to three owner decisions,
all in customer language. Admin and support detail is given only on request,
in the support view of [run-ux.md](run-ux.md); it is never appended by default.

**The close exception.** `close-manager` leads every run with the controller update: reporting cutoff, completion, deadline risk, the sign-off blockers with their owners, the labelled review counts and the priority actions. Reconciliation detail and audit support follow.

**The onboarding exception.** `onboard-portco`'s wrap-up reverses the
order above. It leads with a **readiness summary**, one line per chosen
workflow (built from the source readiness records in
[contracts/onboarding-config.md](contracts/onboarding-config.md)), then the
top decisions. The approval turn shows a compact **setup card** in plain
language (what was found and confirmed, entities, approved policies,
remaining decisions, next action), with every other value the file will hold
in its **details** view, shown on request. A yes covers what the card and its
details show; every value stays bound to the card, so a changed value is
never written on that yes (see [approval-gates.md](approval-gates.md)). The
two-turn approval is unchanged.

**YAML is an admin export, never the deliverable.** The config file and a
close-status file are written from the same values the card or report shows,
so the two cannot drift. The YAML itself is offered as an **Admin export
(for support, migration or recovery)**, per
[state-location.md](state-location.md), and shown only when asked for. The
main deliverable is always the card or the report.

## Long tables and numbers

A reviewer must be able to read every row of a table as entity, source
account (or invoice, contract, item), amount and result, without a line break
splitting a value or a header scrolled out of view. Four rules, for every
table a skill shows, in the reply, a page or a report file:

1. **A table of more than 15 rows never leads a reply and is never printed
   whole in it.** In its place, in this order:
   - a short **summary**: counts by entity (or currency, or section) and by
     status, in one small table;
   - **the rows needing a decision**, exceptions first (unmapped, open,
     flagged, not checked, unresolved), grouped by entity, at most about 15
     rows. More than that: the first 15 by the skill's own order, then one
     line `<n> more in the report file`;
   - the **full table saved as a report file**, per
     [state-location.md](state-location.md) ("Report files"), and named with
     its saved line and row count:
     `Full <what> (<n> rows): Saved to the plugin data folder (reports/<file>), <date> <time>.`

   Only rows that need no decision move out of the reply; decision rows past
   the first 15 are shown in the next turn, never dropped. Every
   figure, check, count, gate and fixed sentence a skill pins stays in the
   reply; a total is never replaced by "see the file". A table of 15 rows
   or fewer is shown whole, as before; a skill whose team works from the
   file (the AR priority list, the account mapping) saves it every run all
   the same. Two tables a skill keeps apart (by
   currency, by section) are counted separately. A financial statement the
   skill delivers (a trial balance, P&L or balance sheet) is a statement,
   not a review list: it is shown whole, after the decisions, under rules
   2 to 4. When the data folder cannot
   be written, the full table is given as a downloadable file where the host
   offers one, else in the reply after the decisions, with the "Not saved"
   line of [state-location.md](state-location.md).
2. **Amounts.** Amount columns are right-aligned (markdown `---:`). Money
   always has 2 decimals and thousands separators (`1,234.00`); a negative
   is `-1,234.00`, never in brackets and never as a positive with a note.
   Rates, percentages and counts keep one precision per column. Scripts
   format with `pc.money(x)` from [scripts/pe_common.py](scripts/pe_common.py).
   In a report file, amounts are plain numbers (`-1234.00`) so a spreadsheet
   can sum them, with the currency in the header or its own column.
3. **A currency code is never split from its amount.** In a table, put the
   currency in the column header (`Amount (CAD)`) or in its own `Currency`
   column, never in the amount cell. Inline in a sentence, join code and
   amount with a non-breaking space (U+00A0): `CAD 341,220.00`, as
   `pc.money(x, "CAD")` returns it. A column mixing currencies carries the
   `Currency` column; amounts in different currencies are never summed.
4. **The columns that identify a row are on every row**: entity, source
   account (or invoice, contract, item id), amount, and the result (mapped
   account, status, finding). Never "same as above", a blank for a repeated
   value, or a value carried only by a group heading.

## HTML pages

When a page is warranted: one column, max width about 900px, content in
bordered panels, hairline table rules, numbers right-aligned in a monospace
face with tabular figures. Colours are CSS custom properties on `:root`, with
a dark-mode override under `prefers-color-scheme: dark` and an explicit
`[data-theme]` override. Status uses three semantic colours — good, warn,
critical — and never an accent colour. Red/amber/green health bands use the
same three.

## What not to do

- Do not house-style a template document.
- Do not render a count without an example row.
- Do not print a table of more than 15 rows whole in a reply, or lead with one.
- Do not split a currency code from its amount, or blank out a repeated entity or account.
- Do not skip the sources block on anything built from an export.
- Do not deliver the same content twice (a page and the same page as a file).
- Do not let this file grow a `SKILL.md`. A skill's delivery step is one line
  linking here.
