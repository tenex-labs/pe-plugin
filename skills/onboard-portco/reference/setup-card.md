# The setup card, the save and the handoff to close

Loaded at Step 7. The setup card is the approval turn. A finance employee
reads a compact card in a short scan, opens the full setup details if they
want them, says yes, and the config is saved from exactly the values the card
and its details show. The YAML is never the deliverable.

## 1. Build the values, then the card, in code

1. Put every value the config will hold into one draft values file (JSON, in
   the shape of
   [../../../shared/contracts/onboarding-config.md](../../../shared/contracts/onboarding-config.md),
   without `contract`, `contract_version`, `meta.written_at` and
   `meta.written_by`), named `onboarding-draft.json`, in a working folder for
   this session, never in the plugin data folder. A later turn reuses the
   same file; if it is gone, rebuild it and show the card again.
2. Run `python3 scripts/setup_card.py card --values <draft.json> --modules "<the chosen modules, comma-separated>"`. It prints
   the compact card in plain words: the headline, what was found and
   confirmed, readiness per workflow (computed by the rules in section 3),
   the approved policies, the remaining decisions, a summary of every value
   the file will hold for the chosen modules, the details line, the next
   action and the ask. Show it as printed. Never retype, lengthen, shorten or
   contradict it: a readiness state, a policy shown as approved or a decision
   that differs from the printed card is a defect. The card carries no id,
   marker or comment; the script records the card's id next to the draft
   file, out of sight. That id binds every value, on the card and in the
   details.
3. **The details, on request.** When the user asks for them ("show setup
   details", "show the full calendar"), run `python3 scripts/setup_card.py
   details --values <draft.json>` and show it under **Setup details**: every
   record the file will hold (each fiscal period, every close task with its
   owner and due day, every folder with its check, the add-backs, the fund's
   file, the documents used, who confirmed what, every blank). It writes
   nothing and is not a second approval. **A yes covers what the card and its
   details show.** A value changed after either was shown means a new card.
4. On a later yes, run `python3 scripts/setup_card.py write --values
   <draft.json> --out <path>/config/pe-config.yaml`, where `<path>` is the
   folder `pe_common.py data-folder` printed (§6 when it is not
   persistent). It reads
   the id recorded when the card was shown and refuses values that differ
   from that card (or when no card was shown); then show the card again and
   ask again. It writes, reads back and prints the saved line (or, outside
   a lasting data folder, `persistent: false` and the Not saved sentence).

Without Python, build the card and the details by hand from the same values
and the same rules, and write the YAML from the same values: the card
summarises every value written, the details list each one, and no policy
missing a part is shown as approved.

## 2. The card, in this order

The card is one reply. No config paths, no environment-variable names, no
YAML in it.

1. **Headline:** the company and what this setup covers.
   *"Example Co: setup for company basics and month-end close."*
2. **Found and confirmed**: one line per system the chosen modules read,
   saying what was confirmed and what it enables, each with its scope.
   *"NetSuite: connected; EX-US matches the entity list; the close reads its
   ledger directly."* *"Sage Intacct export folder for AO-US located; the
   ledger is checked when its files are read."* *"Microsoft 365: connected;
   3 export folders located through it."* A located folder proves where the
   files are, never that the ledger in it was checked; a folder not checked
   is "recorded but not checked"; a shared account is "Partial: shared
   account". The folder checks, timestamps and the documents block are in
   the details and the support view, never on the card.
3. **Readiness, per selected workflow** (section 3).
4. **Approved close policies**: only complete ones, each with its worked
   example and who confirmed it, on which day. A policy missing any part is
   not here.
5. **Remaining decisions** for the selected modules only (section 4).
6. **What will be saved**, summarised for the chosen modules: the company
   and each entity on one line; the systems the chosen modules use; the
   export folders as a count; *"12 calendar-month periods (Jan–Dec)"*;
   *"24 close tasks; target BD8"*; the run schedule of the chosen workflows;
   the chosen modules' other settings as counts; the fund's file and the
   sector starter set only when a chosen module reads them; the blanks that
   limit a chosen module; and one **Set up more workflows** line for every
   other module. **Every value is summarised on the card and listed in full
   in the details**; no period dates, task list or folder paths on the card.
   The earlier materiality setting is not shown beside an approved exception
   materiality test (it stays in the details, marked as the earlier setting).
7. **Setup details line**: how to open the details, and that a yes covers
   what the card and its details show.
8. **Next action:** the first useful thing to run once saved, e.g. *"Once
   saved: Show September close status."* The script prints a plain next
   action; you may name the period in it.
9. **The ask**, last, one line: *"Reply yes to save this setup, or tell me
   what to change."*

The system checks (answers, records read, company confirmed, customer and
invoice IDs line up, data covers) are in the support view, on request, never
on the card.

**Plain words for every value.** No field name and no raw system value
reaches the card: a system read by export is "Sage 50, read by export", the
key check is "Customer and invoice IDs line up", the % base is "of the GL
balance" or "of the comparison balance", close days are "BD8" (or "calendar
day 8" for an earlier file).

## 3. Readiness per workflow

Computed by `setup_card.py` from the values, never judged in prose, so two
runs on the same values give the same lines. One line per part of each
selected module. A part is **Ready** only when every required item for it is
set, complete and confirmed and its sources ready. A required item that is
unresolved makes that part **Not ready**, with the failed rule named;
"ready" never sits beside it. An optional item missing leaves the part
ready with its follow-up named: **"Task tracking: Ready; follow-up: no close
target, so days to close is shown without a target."** A part's state is
never a vague label ("ready with limits" is not used). A policy counts only
when it is complete (every part set and confirmed).

**Month-end close** has three parts:

| Part | Not ready while | Ready, with a follow-up named, while |
|---|---|---|
| Task tracking | No close calendar; no fiscal calendar with 12 or 13 periods | No close target |
| Reconciliation coverage | Reconciliation tolerance, any materiality test, or (more than one entity) the intercompany tolerance not complete; an entity's ERP returned no records or shows another company | An ERP holds the company only as part of a shared account, or which company it shows was not checked |
| Downstream reporting (board pack, fund KPIs, covenants, consolidation) | No entity list; **any entity's ownership blank**; **any entity's legal name not set** (no named source); an entity not matching the ERP; reporting currency or platform entity blank; materiality, close cadence or (more than one entity) intercompany tolerance not complete; the ERP source failures above | An entity not checked against its ERP; a shared account |

**Lender reporting** and **Board and fund reporting** follow the downstream
reporting rules, plus: no credit agreement (lender, Not ready); no board-pack
or KPI template from the fund (board and fund, ready with the follow-up:
asked on first run). **Collections**, **Revenue and customers** and **RFPs** are Not
ready while a setting they cannot run without is blank (dunning steps;
company definitions, sales methodology, health settings, onboarding
milestones; the RFP bid decision). Collections is also Not ready when no
source of current invoices is usable: no entity ERP returned records and no
AR aging export folder was found. The reason names the file to attach on the
first run.

Example:

> **Month-end close**
> - Task tracking: Ready.
> - Reconciliation coverage: Not ready: no approved reconciliation tolerance, so every non-zero difference shows as not checked.
> - Downstream reporting: Not ready: ownership not set for Add-on Co.

Other selected modules get one line each, named by what they let the user
run (*"Lender reporting: Not ready: no credit agreement yet, so covenant tests
can't run."*).

## 4. Remaining decisions

Only items that affect the selected modules, most consequential first, each
in the decision form of [../../../shared/run-ux.md](../../../shared/run-ux.md)
(Decisions): what is needed, what it blocks, who owns it (a role), how to
continue.

> - **Exception materiality (Monthly entity test).** Still needed: what the % is measured against (the GL balance or the comparison balance). Blocks flagging exceptions in the close and the variance review. Owner: Controller. Choose what the % is measured against, or drop the % test.

An incomplete policy is always a decision, never an approved policy, with its
missing part named in plain words and what is set so far. Blank ownership and
a legal name with no named source are decisions too, as are failed checks: an
entity in the ERP but not in the list, a calendar without 12 or 13 periods, a
folder that does not exist.

**Later modules.** Modules not selected are not listed field by field on the
card or in the write turn: not their settings, folders, blanks, the fund's
file or the sector set (unless a chosen module reads them). One line offers
them: *"Set up more workflows: lender reporting, board and fund reporting,
… Say which one when you need it."* A blank fund file is said once ("the
fund's setup file was not supplied"), never as a row of "not set" lines.

## 5. The write turn

Only after an explicit yes given in a later turn, with the card on the
screen. Then, in this order:

1. **The headline result**, by selected module, naming the capability that
   is ready and its follow-up: *"Example Co close tracking is ready."* when all
   three close parts are ready; otherwise the same opening words, then what
   is ready and what is not (never "partly ready"; a part ready with a
   follow-up counts as ready, with the follow-up named):
   *"Example Co close tracking is ready; reconciliations need the tolerance."*
   The headline is the first line `setup_card.py wrapup` prints, copied word
   for word; never reworded ("partly set up", "not fully ready").
2. **Who reuses it**, one line: *"close-manager and the other skills read
   this setup from now on; nothing is asked again."* The config has no open
   link: it is not a file the user opens (per
   [../../../shared/state-location.md](../../../shared/state-location.md),
   The save confirmation).
3. **The saved line**, last in the save confirmation, from the write, word
   for word:
   *"Saved to the plugin data folder (config/pe-config.yaml), 9 Oct 2026 14:05."*
   In a connected folder the write prints the connected-folder wording
   instead (*"Saved to your connected folder (Finance/.pe-plugin/companies/example-co/config/pe-config.yaml), 22 Oct 2026 09:30."*);
   copy whichever it prints. When the setup page was saved, its line from
   `setup_page.py saved` follows, word for word: *"Saved to your setup page
   in Claude (PE setup: Example Co), 9 Oct 2026 14:05."* On the first save
   only, add: *"Only you can open it until you share it from the page's Share
   menu. Change the setup by asking me; edits made on the page are not read."*
4. **The specific gaps**: the blanks that limit a chosen module, from
   `python3 scripts/setup_card.py wrapup --values <draft.json> --modules
   "<the chosen modules>"`, in plain words, each with the skills it limits
   and the owner, one line each:
   *"Close target: not set. Limits close-manager (days to close is shown without a target). Owner: CFO."*
   *"Executive recruiting fees: no FY26-P09 amount. Limits board-pack-builder and covenant-lender-reporting. Owner: controller."*
   None of these is cut to keep the reply short. Every other module folds
   into the one **Set up more workflows** line the command prints; its blanks
   stay in the saved file's blank list and in the support view, and are
   asked when that workflow is set up.
5. **Sources found**: the documents and folders the chosen modules read (never the fund's setup file or the sector set unless a chosen module reads them), each
   with its location or link and modified date, so they can be opened from
   here.
6. **Progress**: *"Setup done: 6 of 7 milestones. Last milestone: start a new
   task and say 'show my saved setup' to check it is found there."* The
   seventh, "found in a fresh task", is marked done only when that new task
   shows the saved setup; nothing checks it automatically.
7. **The suggested next action**, one offer:
   *"Next: Show September close status for Example Co, using NetSuite and the
   Add-on Co export, with your approved materiality, tolerance and cadence?"*
   It carries the company, the period, the sources and the approved policies
   into close-manager, which reads them from the saved config and does not ask
   for them again.

## 6. When the save does not go through

**No lasting folder** (`setup` printed `persistent: false`, as in Cowork or
Claude.ai with no folder connected), per
[../../../shared/state-location.md](../../../shared/state-location.md)
(Finding the company setup; No plugin data folder):

0. **With the artifact tools, the setup page instead** (`Artifact`, or
   `mcp__claude-artifacts__*` in Cowork; load them with ToolSearch if
   deferred). The card is shown
   with `--page`, and on a yes (not "folder only") the setup is written to the
   session folder (step 1) and then saved to the setup page, per
   state-location.md ("The setup page"). With the page saved and read back,
   steps 2–4 are skipped: its saved line replaces them, followed by the
   page variant of the end-of-turn reminder. A "folder only" yes, or a page
   that fails to save, continues with steps 1–4.
   **Without any artifact tools, ask for a folder first.** The turn that shows the card adds one line
   before the ask for a yes: *"Connect a folder for <Company> (your finance
   folder, for example) so this setup is there next time."* When a folder is
   connected, run `setup --portco "<company>"` again and save there, with the
   connected-folder saved line. Only when none is connected does the save
   below run. A saved setup the user attaches in a task with a connected
   folder is offered to be saved there, on a yes.
1. Run `python3 scripts/setup_card.py write --values <draft.json> --out
   <session folder>/config/pe-config.yaml`, the session folder being the
   `path` that `data-folder` printed. Later skills in this conversation read
   it there. Never an error, and never ask the user to set anything up.
2. Offer the file as a download where the host offers one (otherwise the
   YAML in a fenced block), labelled as the Admin export (for support,
   migration or recovery).
3. Next to it, the `not_saved_line` the write printed, word for word:
   *"Not saved: the plugin data folder could not be written. Keep this copy;
   the next run will ask for it."* Never the saved line.
4. Then: *"Next time, attach this file and say 'use my saved setup'."*

**The write fails** (the script exits with one "not saved" line): the
folder cannot be written or the read-back does not match. Follow [../../../shared/state-location.md](../../../shared/state-location.md)
(When the data folder cannot be written): the card again as the readable
summary, the file as an Admin export, its fixed sentence, and one recovery
action: *"Reply 'save again' to retry once."* Never a write to a connected
system.

## 7. Support view and Admin export (on request only)

Only when the user asks ("show the admin detail", "how do I set this up",
"show me the config file"), under the heading **Support view**:

- `python3 scripts/setup_card.py support --values <draft.json>`: the system
  checks per source (including "Partial: shared account"), each export
  folder's check, the blank fields by config path and each policy's
  completeness;
- each system's row from
  [../../../shared/connector-setup.md](../../../shared/connector-setup.md),
  word for word, including "not connected yet" for a hosted server not
  added as a connector;
- the blank fields by config path, each with the skills it limits;
- keys in an existing config this setup does not read, named "not read";
- the config itself, labelled **Admin export (for support, migration or
  recovery)**: `python3 scripts/setup_card.py yaml --values <draft.json>`, as a
  fenced block or a downloadable file. Offering it is not an approval and
  writes nothing.
