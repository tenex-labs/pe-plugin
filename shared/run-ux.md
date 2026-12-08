# Run UX: how a run talks, opens, shows progress and closes

**Shared across the plugin.** Every skill's delivery step follows this. It
sets what the CFO, controller or account manager sees, in what order, and in
what words, while a run is working and when it ends. The report body itself
follows [artifact-style.md](artifact-style.md).

The reader is a finance or commercial owner, not an engineer. They need to
know what this run covers, whether to trust it, and what they must decide.
Diagnostic detail for an administrator or a support person exists, but it is
given only when someone asks for it (see "Support view" below).

---

## Customer language

Everything the plugin says to the user is in the user's language: replies,
drafts, cards, status notes, figures-block labels shown to the user, and the
text of every draft body (see [secret-config.md](secret-config.md)). It never contains:

- talk about the plugin's own design documents or how they were written
  ("the spec", "beyond the spec", "pending a question", a "reading" of a
  rule);
- backlog or tracking ids of any kind: question numbers, assumption ids,
  requirement ids, rule numbers;
- internal names used as jargon: contract names and versions ("close-status
  contract 2.1"), "release envelope", rule numbers from the plugin's own
  files;
- config paths (`portco.…`, `meta.…`, `systems.erp`), environment-variable
  names, or the plugin data folder's variable name.

- the plugin's own tooling: never "the script", "the script's top three",
  "the tool says" or a field name used as a heading. Say what the result is
  ("Priority actions", "The balances tie"), not what produced it. This
  covers progress notes between tool calls too: "Reading the reconciliation
  results", never "Run the script" or "from the script's output";
- raw values glued into a sentence, never "subledgers_closed false",
  never "netsuite (export)", never "0.05 of the gl balance", never "not
  read: not measured", never "except none", never "Ready with limits". Say
  it as a sentence ("subledgers not closed yet", "the NetSuite export", "5%
  of the GL balance", "not supplied", "Canada: trial balance received; bank
  statements and supporting schedules needed to reconcile", "Close tracking
  ready; reconciliations need the tolerance").

Sources and blanks are named in plain words ('your saved setup: add-backs'), never by config path.

**Finance terms are explained on first use.** The reader may not be an
accountant. The first time a reply uses one of these, it adds a short
parenthetical, then uses the term plainly:

| Term | First use |
|---|---|
| GL | GL (general ledger, the company's books) |
| TB | TB (trial balance, every account's balance at period end) |
| Accrual | accrual (a cost recorded in the month it was incurred, before the bill arrives) |
| Deferred revenue | deferred revenue (cash billed for service not yet delivered) |
| Reconciliation | reconciliation (checking a ledger balance against an outside record, such as the bank statement) |
| BD | BD8 (the 8th business day after period end) |

Once per reply is enough; a term the user used first needs no gloss.

Plain words replace them. Naming a saved file's location in plain words is
fine ("Saved to the plugin data folder (config/pe-config.yaml), 9 Oct 2026
14:05."). A label that is part of the output (`not measured`, `not checked`,
`withheld`, `policy_pending`, `provisional`) stays as the skill defines it.

**A gap is a decision, not a citation.** When a value, rule or source is
missing, say it in the decision form below: what is needed, why it matters
(what it blocks), who owns it (a role), and how to continue. For example:
"No first invoice date yet: needed to check the first bill. Ask your billing
lead, or give it here." Where the plugin has no rule for something, say "Not
set for <company> yet", "Not configured" or "No rule given", never why the
plugin's design lacks it.

This rule covers the support view too: the support view may show config
paths, file names and environment-variable names, but never backlog ids or
talk about design documents.

## Opening

Before the first long read, print one line each:

1. **Scope**: the company, the period or record, and what this run covers
   (e.g. "Example Co, FY26-P09, consolidated, 3 entities").
2. **Delivery format**: what the user will get and in what form, stated per
   [artifact-style.md](artifact-style.md) (e.g. "a status card and a saved
   tracker" or "delivered as text: template bytes unavailable").
3. **Input coverage**: which sources the run will read and which it already
   knows are missing, stale or future-dated (per
   [absent-is-not-zero.md](absent-is-not-zero.md)).
4. **Earliest owner decision**: the first point where the run will need a
   person, and who (e.g. "the controller approves account mappings before the
   consolidation is saved"). "None expected" when there is none.

Where the skill reuses an approved company policy (materiality, the
reconciliation tolerance, the close cadence), the opening names it in plain
words with who confirmed it and when, e.g. "Using your approved materiality:
flagged only if over both 5% and USD 25,000 (confirmed by the CFO, 29 Sep)."
It is not asked again unless the value or its source changed (see
[contracts/onboarding-config.md](contracts/onboarding-config.md), "Policies").

## Progress: at named, saved milestones

Progress is reported at milestones, never as a running percentage. A
milestone is a point where something was **saved** or **shown**: an input read
and captured (per [state-location.md](state-location.md), "Evidence
captures"), a figures block computed, a draft shown, an approval received, a
file written and read back.

- Each skill names its milestones in its own delivery step.
- A milestone is marked done only when it has happened, in the turn it
  happens. Never mark one done ahead of time, and never leave a finished one
  showing as pending.
- A long read (a data room, a batch of exports) prints a milestone after each
  section is captured, so a stopped run shows how far it got.
- After a milestone, say what comes next in one line.

## Decisions

The run ends with **at most three** decisions for a named person, most
consequential first. Each decision carries:

| Part | Example |
|---|---|
| What is needed | Approve the AO-CA 4850 mapping to Other income |
| Proposed value | Platform account 7900, Other income |
| Why it matters (what it blocks) | Consolidated revenue and the board pack's P&L; CAD 18,500 balance, same account name on EX-US |
| Owner | The controller |
| How to continue | Say "approve the mapping", or give the account it should map to |

More than three open items: the rest are listed briefly after the three,
grouped by owner, each in the same plain form. A run with no decision says
"No decision needed from you on this run."

**A skill's required asks and lists stay in the main reply; the
three-decision cap orders them, it never removes them.** The cap applies only
to optional open items. Anything a skill's own steps require in the reply is
never moved to the support view and never dropped, whatever the decision
count:

- a question the skill must ask on an attended run (e.g. close-manager's
  blank days-to-close target): asked as a plain question after the
  decisions, in the same turn;
- the blank fields onboard-portco must list, each with the workflows it
  limits: in plain words in the reply (the field paths are in the support
  view, on request);
- the gaps an unattended run must list (not measured, not checked, CFO
  questions): listed in the reply.

**A question asked with the question tool (AskUserQuestion) stands on its
own.** The question box shows only the question and its options, not the
reply above it. So the values being confirmed are printed in the reply
before the call, in the same turn. The question names them in plain words
("Calendars: 12 calendar-month periods (Jan–Dec), close target BD8. Confirm
these?"), never "does the section above look right?" or "for every
period-based figure". Each option's description says what that choice saves
or leaves blank.

## Support view

Detail an administrator or support person may need goes in an optional
**support view**. The skill gives it **only when the user asks**: "show the
admin detail", "how do I set this up", "show me the config file", "what's the
environment variable", "show the support view", or the same in other words.
It is never appended to a reply by default.

When asked, it goes under the heading **Support view**, after the main reply,
and holds what the request needs from this list:

- config field paths and blank fields, grouped by the workflow each blocks;
- connector setup rows from [connector-setup.md](connector-setup.md);
- for NetSuite or Salesforce, the note for the administrator from
  [connector-setup.md](connector-setup.md), "Connector tools the plugin never
  calls": set the tools that create or update records to "always ask";
- file names, paths, digests, validator output and handoff file names;
- the YAML files themselves (the config, a close-status file, any handoff
  payload a skill saved), offered as an
  **Admin export (for support, migration or recovery)** per
  [state-location.md](state-location.md). A handoff payload is never in the
  main reply: the reply names what was saved, and for whom, in one line
  (state-location.md, "Handoff payloads: saved, not shown").

Field paths and environment-variable names never appear in the main reply,
except inside a quoted file name the owner has to act on. When the main reply
mentions that more detail exists, it says so in one line, e.g. "Ask for the
support view to see the setup detail."

## What this does not change

- The pinned phrases, the sources block and the figures block are still
  required where the skill's rules require them. This file sets the order,
  the wording and the framing around them.
- Approval gates are unchanged: a decision listed in the close is a request,
  never an approval (see [approval-gates.md](approval-gates.md)). A yes covers
  exactly what was shown; when the approval is given on a setup card, a yes
  covers what the card and its details show, and every value that will be
  written is on one or the other.
