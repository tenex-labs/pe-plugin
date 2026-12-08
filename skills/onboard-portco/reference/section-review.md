# Prefill, then confirm by section

Loaded at Step 4. Setup reads first and asks second. Everything the
onboarding workbook, the fund's file and the connected systems already say is
put to the user as a short review per section, confirmed once. Individual
questions are kept for the few things that need a person's judgement.

## 1. Read before asking

Before the first section review, read, in this order:

1. **The onboarding workbook or fund file** the user named or that sits in
   the company's setup folder (an onboarding workbook, the fund's pre-filled
   setup file, a close calendar spreadsheet). Ask where it is only if none was
   named and none is found ([data-location-questions.md](data-location-questions.md)).
2. **The connected systems the selected modules need** (Step 2): the ERP's
   entity list, the files platform's folders and documents.
3. **The existing config**, on a reconfigure.

Each value read keeps its source: the document's name and modified date, or
the system and the time it was read. A value with no source is not prefilled;
it is a missing input.

## 2. The sections

Show one short review per section, only for the sections the selected modules
use (see the module map in [cfo-interview.md](cfo-interview.md)):

| Section | What it shows |
|---|---|
| Entities | Each legal entity: name, legal name **with its source** (or "not set"), currency, ERP, parent, ownership; the reporting currency and platform entity; and the ERP check result per entity |
| Systems | The system for each role the selected modules use, and which are connected or read from an export folder (with the folder and whether it exists) |
| Calendars | Fiscal calendar (number of periods, first and last period), close calendar (task, owner, due day as a BD number), run schedule. The close target and holidays go to the policy review with the close cadence |
| Policies | Not confirmed here. Policies always go to the policy review ([policy-review.md](policy-review.md)); this section only says which policies were found and where |
| Documents | Each document setup will rely on: name, where it is, modified date |

**Format of one section review.** A heading, then at most 8 rows, each with
its value and source, then the choice:

> **Entities** (from the onboarding workbook, modified 2 Oct 2026, and NetSuite, read today)
> - Example Co US: Example Co Inc. (trial balance header, Sep 2026), USD, NetSuite, 100%. Matches NetSuite.
> - Add-on Co: legal name not set (NetSuite shows "AO"; no document names the legal entity), USD, Sage Intacct, read by export, 80% owned by Example Co US. Not checked against its ERP: no connection.
> - Reporting currency USD; platform entity Example Co US.
>
> **Entities (2 entities, reporting currency USD): Confirm all · Edit · Skip**

A section with more than 8 rows is split (Entities 1 of 2, 2 of 2), so
nobody confirms rows they did not see.

**The choice.** With AskUserQuestion, one question per section, options
**Confirm all**, **Edit** and **Skip**; up to four section reviews may go in
one call. The section's rows are printed in the reply before the call, and
each question names its section and key values on its own, per
[cfo-interview.md](cfo-interview.md) rule 5: the question box does not show
the reply above it. Without the tool, the same choices written out as plain text,
sections in order. On an unattended run nothing is asked: every value read is
recorded as read but unconfirmed, and the gaps are listed.

- **Confirm all** confirms every row shown in that section, and only those.
  Each row is recorded as confirmed by the user, now, from its shown source.
- **Edit** asks which row; that row alone is asked again (free text for a
  name, path or amount), then the section is shown again with the change.
- **Skip** leaves the section's unconfirmed values out of the config: each is
  blank, on the "Not set yet" list, and asked by the skill that needs it.

**A legal name only from a named source.** A trial balance header, a
contract or a registry document, named beside it. An ERP label, a short code
or a placeholder is never a legal name: with no named source the row says
"legal name not set" and it is a remaining decision on the card.

**Never a number the plugin chose.** A row shows a value read from the
company's own source, with that source. A row never shows a typical figure,
a sector default as if it were the company's, or a guess.

## 3. What gets its own question

Only these are asked one at a time, outside the section review:

1. **A conflicting value.** Two sources disagree (the workbook says 12
   periods, the ERP shows 13; two files claim to be the close calendar). Ask
   once, showing both values with their sources and dates. Nothing in
   conflict is put in a Confirm all.
2. **A consequential policy.** Exception materiality, the acceptable
   reconciliation difference and the close cadence: always through the policy
   review, even when only one source gives a value.
3. **A required input that is missing.** A field a selected module requires
   with no source at all. Open with what it unlocks; Skip is always allowed.
   Name the sources read and that none gives it ("not in the workbook or the
   NetSuite list, both read in full"), never a bare "no source gives it", per
   [../../../shared/absent-is-not-zero.md](../../../shared/absent-is-not-zero.md) rule 10.
4. **A file that is not the latest or not the right one.** In the Documents
   section each file shows its name and modified date. A file gets its own
   question only when there is a reason to doubt it: a newer file of the same
   kind in the same folder, a modified date before the period being set up,
   or two candidates. Then: *"Found '<name>', modified <date>. Is this the
   latest?"* (Yes / There's a newer one / Wrong file). A modified date later
   than the date in the file's name or text is not a reason: files are
   re-saved after they are dated.
5. **A failed check.** An entity list that does not match the ERP, a fiscal
   calendar without 12 or 13 periods, a folder that does not exist: shown with
   the reason, never inside a Confirm all.
6. **A legal definition taken verbatim** (a covenant from the credit
   agreement, a sales stage's criteria): each one on its own, Yes / Correct it
   / Skip, because each one changes a reported figure or score.
7. **A system's identity.** The company name a connected system shows is a row
   in the Systems section; if it differs from the company being set up, it is
   a conflict (1). When the system holds the company only as part of a shared
   account (a Class or department inside another company's account), say so
   in the row: "Partial: shared account". It is never recorded as confirmed.

## 4. Progress

After each section is confirmed, one line: what is done and what is next.

> Setup: entities and systems confirmed (2 of 5). Next: calendars, then the policy review.

The milestones for a first setup: sections reviewed, policy review done, setup
card shown, approved, saved, first close view offered, found in a fresh task
(the user starts a new task and says "show my saved setup"). A milestone is marked
done only when it has happened.

## 5. What is recorded

A value confirmed in a section is recorded in `meta.field_confirmations` with
`confirmed_by` (the confirming person's role with the company, e.g. "CFO, Example Co"; never a name or email address, and "the person who ran setup" when no role was given), `confirmed_at` (now) and `source`
(the document name with its modified date, or the system and read time).
`identity_confirmed` for a system is `true` only when the company is its own
company or subsidiary there and its name was a row in a confirmed Systems
section; a shared account is `"partial: shared account"`. Documents confirmed in the Documents
section go into `meta.source_documents` with `location`, `captured_at` and
`modified_at_capture`. With no live files connector, a location is `not
checked` and no file is shown as found.

Confirming a section is not approving the config. The approval is the yes on
the setup card, in a later turn (Step 7).
