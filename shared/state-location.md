# State location — where the plugin's files live

**Shared across the plugin.** Every skill that reads or writes the config, a
tracker or a saved file follows this.

**Where files are saved.** The plugin saves the config and every tracker to
its own data folder and reads them from there on the next run. Microsoft 365
is read-only by default and Teams has no write path, so the plugin never
writes to the company's shared folders (see "Never write to a connected
system" below). Saving is the plugin's job: the user is never asked to copy a
file anywhere for the plugin to work.

---

## Finding the company setup

**Every skill finds the company setup the same way, before anything else.**
It first brings in the setup page when there is one ("The setup page"
below), then runs

    python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/pe_common.py" setup [--portco "<company>"]

(if the plugin root variable is empty, the same script by its path relative
to the skill's folder, `../../shared/scripts/pe_common.py`) and reads the file
at the `config_path` it prints. `path` is the company's folder: every file in
the tables below goes under it (`<path>/config/pe-config.yaml`,
`<path>/trackers/…`, `<path>/handoffs/…`), and `data-folder` with the same
`--portco` prints the same folder.

**Where it looks, in order:**

1. **The plugin data folder** (Claude Code), `${CLAUDE_PLUGIN_DATA}`, when it
   is set and can be written. Its `config/pe-config.yaml` is the company, as
   in every earlier version. A second company set up there goes in
   `companies/<slug>/`.
2. **The folder the user connected to the task** (Cowork and other apps with
   no plugin data folder). The setup lives in a `.pe-plugin/` folder inside
   it, on the user's own machine, so it lasts from task to task with no
   upload or pasted path:
   - `.pe-plugin/workspace.yaml`, a small pointer: the companies set up there
     (`slug`, `name`) and the `default`;
   - `.pe-plugin/companies/<slug>/`, one folder per company, holding the same
     folders as the plugin data folder (`config/`, `trackers/`, `handoffs/`,
     `figures/`, `reports/`, `evidence/`, `history/`).
   The first connected folder already holding `.pe-plugin/` is used. With none
   holding one and exactly one folder connected, that folder is where
   onboarding creates it. `store` is `connected_folder` and `persistent` is
   true.
3. **Otherwise the session folder**, `persistent: false`: files last only for
   this conversation, per "No plugin data folder" below.

**Choosing the company.** With one company it is used. With several, the
plugin data folder's own `config/pe-config.yaml`, else the `default` in
`workspace.yaml`, is used unless the user names another. With several and no
default, `needs_choice` is true and `companies` lists the names: ask "Which
company: <name> or <name>?", never guess, then run `setup --portco "<name>"`
and use that company for the rest of the conversation. A company the user
names that is not set up yet gets its own folder; onboarding adds it to
`workspace.yaml` when it saves.

**Plugin upgrades keep the setup.** Neither store is inside the plugin, so
installing a new version changes nothing in them.

**History.** Before the config is overwritten, the old one is copied to
`history/pe-config-<utc>.yaml` in the company's folder
(`scripts/setup_card.py write` does it; a skill writing a field back runs
`pe_common.py keep-history <config_path>` first). History is never deleted
by a skill.

**Recovery: the connected folder is missing.** When the user says the
company was set up before, or the conversation names a saved setup, and
`setup` finds no connected folder holding it, and no setup page holds it
either ("The setup page" below is checked first): with the artifact tools,
onboard as usual and save to the setup page, never asking for the folder;
without them, say "Connect the <folder name>
folder again, then ask me again" and stop. Never start onboarding over a
setup that exists elsewhere. A connected folder that cannot be written is
said the same way, in plain words, from the `reason`.

**In the reply**, the store is "the plugin data folder" or "your connected
folder (<folder name>)". Never a session path, a variable name or the
resolver's field names, per [run-ux.md](run-ux.md).

---

## The setup page

The setup can also be kept as a **private page in the user's Claude
account**, titled `PE setup: <company>`. A new task finds it with no folder
connected. The page holds the setup file byte for byte
(`setup/pe-config.txt`, the YAML file under a name the page serves as text)
and a readable view of it. It is the shared copy;
the file in the company's folder is the working copy every script reads.
Onboarding offers the page; nothing else creates one. Trackers, handoffs and
every other file stay in the company's folder, as above.

The page is read and written with **the artifact tools**: the `Artifact`
tool (actions `list`, `read`, `publish`) in Claude Code and chat, or the
`mcp__claude-artifacts__*` tools in Cowork (list artifacts, read artifact,
read file, publish). Either set counts; the name differs by surface. Some
may be deferred (listed by name only): load them with ToolSearch before
deciding they are absent. Where the session has none of these tools, or a
call to them is refused or not permitted, skip this section for the rest of
the conversation: the folder rules above apply unchanged, and nothing is
said about the page.
`setup_page.py` below is
`python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/setup_page.py"`.

**Bringing it in, once per conversation, before `config_path` is used.**
`setup` prints this step first, as `setup_page_first`:

1. List the user's artifacts (`scope: "all"`, so a page a teammate shared
   is found too) and keep those titled `PE setup: <company>`. None: go on
   to `setup` as usual. Several companies and none named: ask "Which company:
   <name> or <name>?", as for `needs_choice`. Two pages for one company: use
   the most recently updated.
2. List the page's files and read `setup/pe-config.txt` with the artifact
   tools (an older page has `setup/pe-config.yaml` instead). The tool saves
   the file and reports where. Never retype it.
3. Run `setup_page.py install --from <that file> --portco "<company>"`. It
   checks the file is a company setup and copies it to the company's config
   path, keeping the old copy in `history/` when it differs. Then run
   `setup --portco "<company>"` and read `config_path` as usual. Later skills
   in the same conversation read that copy and do not fetch the page again.
4. `changed: true` over an existing folder copy: say once, "Using your setup
   page; the copy in your folder was older and is kept in its history."
   `kept: "local"`: the copy here was saved after the page (or they conflict),
   so nothing was replaced; do what `next` says. An older page never replaces
   a newer save. An `error`: say it in plain words and use the folder copy,
   if any.
5. Name what was read: "your setup page (<title>), updated <date>".

**Saving to it.** Whenever the config is written (onboarding's save, or a
skill writing back a value the user gave) and the setup came from a page or
onboarding was told to keep one:

1. `setup_page.py render --config <config_path> --out <session folder>/page`
   prints the publish arguments: `title`, `file_path`, `files` and `sha256`.
2. Publish with the artifact tools: `file_path` as the page and each entry
   of `files` alongside it at the printed path (never rename the file or add
   a content type), `url`
   set to the page's link when the page exists, `icon: "settings"` on the
   first publish. The page is always rebuilt from the file; never edit the
   page's HTML. First read the page itself (`read` with the `url` only;
   reading its file does not count) in a step before the publish: the tool
   refuses a publish over a page not read, or sent alongside that read. A
   refusal saying the content leaves out the live page's text is answered by
   publishing the same files once more, since the page is rebuilt on purpose.
3. Read `setup/pe-config.txt` back from the page and run
   `setup_page.py saved --from <that file> --sha256 <sha256> --title "<title>"`.
   Emit its `line` word for word, next to the folder's saved line. Never the
   saved line for a page that was not read back.
4. **The publish is refused because the page changed since it was read**
   (a teammate saved first): read the page again, run `install`, re-apply
   only the value this run is saving, and publish once more. A second refusal:
   say "Your setup page was changed by someone else while saving; ask me to
   save again" and stop.
5. **The page belongs to someone else and cannot be updated** (shared for
   viewing only): save to the folder as usual, and say "Ask <owner> for edit
   access to the setup page, or ask me to save your own copy."

**What the page says.** It is private: only the user can open it until they
share it from the page's Share menu. Edits made on the page itself are not
read; the setup changes only through Claude. Say this once when the page is
first saved.

---

## Mandatory setup preflight

**Every workflow skill other than `onboard-portco` runs this before it claims
a saved setup, names a company, or asks for a workflow input.**
`onboard-portco`'s own Step 1 is where this preflight comes from; it does not
run it on itself.

1. **Run the resolver, then read what it actually returns.** Run `setup` (and
   `--portco "<name>"` again where it prints `needs_choice`, asking the
   question it gives, never guessing) per "Finding the company setup" above,
   then read the file at the `config_path` it prints. The company is the name
   in that file — never a name recalled from this conversation, an example in
   this document or another company's setup, or a file that does not exist. A
   company the user names is confirmed only once the resolved config's own
   name matches it; a mismatch is said plainly and `setup` is re-run with the
   name the user gave, never silently substituted.
2. **No config file exists yet for the selected or requested company, and
   item 3 below finds no evidence of a prior setup needing recovery** (not a
   blank field on an existing config — no file at the `config_path` resolved
   for that company; other companies may already be set up alongside it, each
   with its own `config_path`). Check item 3 first: only once recovery does
   not apply, load `onboard-portco`, scoped to this workflow's category,
   carrying in anything the conversation already supplied (a role, an
   attached document, a named entity) so it asks only for what that scope
   still needs, never the full interview beyond it. Once its
   setup card is approved and saved — or the user explicitly accepts a
   session-only or file-handoff mode under "No plugin data folder" below —
   resume the original request from where it paused. **Say onboarding ran
   only when it ran**; a skill that found an existing config never claims to
   have set one up. **Never call `onboard-portco` a second time in the same
   run.**
3. **A setup likely exists but its connected folder is unreachable now** (the
   user says it was set up before, or this conversation names a saved setup,
   and `setup` finds no connected folder or setup page holding it): follow
   "Recovery" above. Without the artifact tools, ask the user to reconnect it,
   and stop. With them, never ask for the folder: offer to use the old setup
   file if the user attaches it (then save it to the setup page), or to set
   the company up again on the setup page. Never start onboarding over a
   setup that exists elsewhere, and never create a second one beside it.
4. **A config already exists but is missing a field this workflow needs.**
   This is not first-ever setup: do not call `onboard-portco`. Ask for and
   write back only that field, per "Read first, write last" below.
5. **An unattended run cannot interview.** With no config ever saved, it never
   calls `onboard-portco`: it reports that setup is needed and stops without
   output, per [scheduling.md](scheduling.md). A blank field on an existing
   config is still its own gap there, handled as usual.
6. **A missing attachment or export, once setup is verified, is its own gap**
   — asked for in the workflow's own steps, same as always. It never reopens
   or restarts setup.

---

## The paths

Every file the plugin writes lives in the company's folder from
"Finding the company setup" above: `${CLAUDE_PLUGIN_DATA}` in Claude Code, or
`.pe-plugin/companies/<slug>/` in a connected folder. The paths below name the
plugin data folder; in a connected folder the same paths sit under the
company's folder. In a reply it is called "the plugin data folder" (or "your
connected folder"); the variable name appears only in the support view of
[run-ux.md](run-ux.md). Where the app has neither, see
"No plugin data folder (Cowork, Claude.ai)" below.

| File | Path | Written by |
|---|---|---|
| The config (one file) | `${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml` | `onboard-portco`; any skill writing back a blank field the user supplied |
| A skill's tracker | `${CLAUDE_PLUGIN_DATA}/trackers/<skill-name>.<ext>` | The skill named |
| A handoff payload | `${CLAUDE_PLUGIN_DATA}/handoffs/<contract-name>-<period_id or record id>.yaml` | The contract's producer, every time it builds one |
| A figures file (only where the skill's Output defines one) | `${CLAUDE_PLUGIN_DATA}/figures/<skill-name>-<period_id or record id>.json`, written with `pe_common.write_json` so it carries the envelope; a re-run replaces it | The skill named |
| A report file (the full version of a long table, per [artifact-style.md](artifact-style.md) "Long tables and numbers") | `${CLAUDE_PLUGIN_DATA}/reports/<skill-name>-<what>-<period_id or record id>.csv`, a UTF-8 CSV that opens in Excel, plus the same name in `.xlsx` when openpyxl is importable; written with `pe_common.write_table`; a re-run replaces it | The skill named, where its Output names the report |
| An evidence capture | `${CLAUDE_PLUGIN_DATA}/evidence/<run_id>/<source>-<utc>-<sha8>.<ext>`, plus `manifest.jsonl` | Any skill reading a connector or file, per "Evidence captures" below |

**Every saved file carries the release envelope** of
[release-envelope.md](release-envelope.md): portco, period, scope, source and
config digests, revision, plugin version, `executed_at`, release state and
blockers. The one exception is a report file (below): a reading copy of a
table, with no envelope, that no skill reads as an input. A skill saves only the files its own Output defines; it never
writes a figures file or other file its Output does not name.

**Handoff payloads persist.** Every producer
saves the payload it builds to `handoffs/`, and every consumer
reads the latest one for its period or record from there before asking the
user to paste it. The payload itself is never shown in the reply (see
"Handoff payloads: saved, not shown" below). A re-run for the same period or record replaces the file,
never adds a second. A payload is saved even when it is provisional; its
own provisional fields travel with it. Saving a payload follows the same
saved-line rule below. A consumer names the saved file it read and its modified
date; with none saved, it asks the user to point to the file or paste its
admin export, and an unattended run lists it as a gap. Never rebuild a payload
from memory.

The file key, by contract (the config and the onboarding milestones keep their
own paths above and in the tracker table):

| Contract | File |
|---|---|
| close-status | `handoffs/close-status-<period_id>.yaml` (the latest close day replaces the earlier one) |
| consolidated-close | `handoffs/consolidated-close-<period_id>.yaml` |
| variance-commentary | `handoffs/variance-commentary-<period_id>.yaml` |
| board-pack-figures | `handoffs/board-pack-figures-<period_id>.yaml` |
| customer-section | `handoffs/customer-section-<as_of>.yaml`; the consumer reads the latest |
| approved-billing-setup | `handoffs/approved-billing-setup-<opportunity_id>.yaml` |
| won-deal | `handoffs/won-deal-<opportunity_id>.yaml`; an rfp-responder payload with no opportunity id uses the RFP file's name instead |

The trackers, by skill:

| What | Path | When or why |
|---|---|---|
| Close tracker | `trackers/close-manager.<ext>` | Read at the start of each run, updated at the end |
| Approved account mappings | `trackers/multi-entity-consolidator.<ext>` | "Approved mappings are saved" |
| Cash tracker (13-week view) | `trackers/covenant-lender-reporting.<ext>` | Updated weekly |
| Leakage tracker | `trackers/revenue-leakage-check.<ext>` | Each finding to resolution |
| AR tracker | `trackers/ar-collections.<ext>` | Updated each run |
| Health tracker | `trackers/customer-health-check.<ext>` | Updated each run |
| Weekly rollup tracker | `trackers/deal-coach.<ext>` | Weekly rollup |
| Coaching book | `trackers/deal-coach-coaching-book.<ext>` | Recurring patterns per team. A second file for this skill, alongside its tracker |
| RFP tracker | `trackers/rfp-responder.<ext>` | Due dates |
| Past-answer library | `trackers/rfp-responder-answer-library.<ext>` | Approved new answers only. A second file for this skill, alongside its tracker |
| Onboarding milestones | `trackers/sales-to-cs-handoff-brief.<ext>` | Read by `customer-health-check` (see [contracts/onboarding-milestones.md](contracts/onboarding-milestones.md)) |

Each skill's `SKILL.md` names its extension: a tracker file is a spreadsheet
or a log.

## Report files

When a table runs past 15 rows, the reply carries the summary and the rows
needing a decision, and the full table goes to a report file, per
[artifact-style.md](artifact-style.md) ("Long tables and numbers").

- **Path:** `reports/<skill-name>-<what>-<period_id or record id>.csv` in the
  plugin data folder, for example
  `reports/multi-entity-consolidator-mappings-FY26-P09.csv`. `<what>` is a
  short plain name for the table (`mappings`, `priority-list`, `contracts`).
- **Form:** a UTF-8 CSV with a byte-order mark, so Excel opens it with the
  characters intact; one header row; every identifying column on every row;
  amounts as plain numbers with the currency in the header or its own column.
  When openpyxl is importable, an `.xlsx` of the same name goes beside it,
  header row frozen and filterable.
- **How:** `pc.write_table(path, headers, rows)` in
  [scripts/pe_common.py](scripts/pe_common.py), which writes, reads back and
  returns the files written; or, with no script of the skill's own,
  `python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/pe_common.py" write-table --out <path> ...`,
  which takes the rows from a script's JSON output (`--from-json`) or a rows
  file (`--json`) and prints the saved line. The rows are the run's own
  computed rows, never retyped.
- **A re-run replaces it**, like a handoff: one file per skill, table and
  period or record.
- **The saved line names it**, after the read-back, with its row count, as
  artifact-style.md gives it. The file is the full table, not a second
  deliverable: the reply's summary and decisions are the deliverable.
- **No envelope, never an input.** A report file holds only rows the run
  already computed and shows. No skill reads one back; the figures, handoff
  and tracker files remain the record.

---

## The saved line every writing skill emits

Every skill that writes the config or a tracker says one plain sentence in
its Output, next to the file it wrote, with the destination and the time:

> Saved to the plugin data folder (<file>), <date> <time>.

For example:

> Saved to the plugin data folder (config/pe-config.yaml), 9 Oct 2026 14:05.

- `<file>` is the file's path inside the plugin data folder, as in the tables
  above (`config/pe-config.yaml`, `trackers/close-manager.xlsx`,
  `handoffs/close-status-FY26-P09.yaml`). Several files saved together go in
  one line, separated by commas:
  `Saved to the plugin data folder (trackers/close-manager.xlsx, handoffs/close-status-FY26-P09.yaml), 9 Oct 2026 14:05.`
- `<date> <time>` is the save time from the clock, never typed: day, short
  month, year, then 24-hour time (`9 Oct 2026 14:05`). Scripts get the whole
  line from `pc.saved_line(path)` in
  [scripts/pe_common.py](scripts/pe_common.py); without a script, read the
  clock with a `date` command (see [computed-figures.md](computed-figures.md),
  "Run clock").
- **In a connected folder** the line is, word for word,
  `Saved to your connected folder (<file>), <date> <time>.`, with `<file>`
  from the folder's own name down
  (`Finance/.pe-plugin/companies/example-co/config/pe-config.yaml`);
  `pc.saved_line(path)` picks the wording from where the file is. Everything
  else in this section holds for it.
- The line starts with "Saved to the plugin data folder (" word for word. No
  other wording: not "saved to SharePoint," not "uploaded," not "filed," and
  never a request that the user copy or move the file. The one exception is
  the handoff save line below, which puts what the file is for in front of
  the same sentence.

### The save confirmation: outcome first, saved line last

The saved line is the record of a save, not the whole confirmation. Every
skill that saves a file closes the save in this order, in plain words:

1. **The outcome**, one sentence on what changed for the business, never a
   path: "September close tracker updated." / "Example Co setup saved."
2. **An open link** to the main file the user will want to look at, labelled
   by what it is: "Open close tracker: [close-manager.xlsx](<the file's full
   local path>)". The link points at the file in the plugin data folder, with
   the folder's real path, never the variable name. Where the host cannot
   show a file link, give the file name in plain words instead ("Open close
   tracker: close-manager.xlsx, in the plugin data folder"). The link opens
   the local file only: it is never an upload, a share or a copy to
   SharePoint, OneDrive or Drive. A save with nothing the user opens (only a
   handoff file) has no open link.
3. **The next step**, one line naming who reuses the saved work or what to
   run next: "multi-entity-consolidator reuses these September close
   findings." / "Next: show September close status."
4. **The saved line(s), last**, word for word as above (and the handoff
   save line below), so the record and the recovery path stay intact. The
   saved line is never dropped, reworded or moved ahead of the outcome.

For example:

> September close tracker updated.
> Open close tracker: [close-manager.xlsx](/Users/…/trackers/close-manager.xlsx)
> multi-entity-consolidator reuses these September close findings.
> Saved the close tracker and the close status for the consolidation: Saved to the plugin data folder (trackers/close-manager.xlsx, handoffs/close-status-FY26-P09.yaml), 9 Oct 2026 14:05.

A run that saved nothing has no confirmation, and a failed read-back is
handled as below, never with an outcome sentence.

## Handoff payloads: saved, not shown

A producer builds its handoff payload and saves it to `handoffs/` exactly as
its contract defines it: same fields, same file name, same envelope, checked
with `shared/scripts/validate_handoff.py`. Consumers read that saved file.
**The payload (the fenced YAML with its contract name, version and machine
fields) is never shown in the reply.** In its place the reply carries one
plain line naming what the file is for and where it was saved:

> Saved the <what it is> for <who reads it>: Saved to the plugin data folder (handoffs/<file>), <date> <time>.

For example:

> Saved the consolidated close for the board pack and sponsor KPIs: Saved to the plugin data folder (handoffs/consolidated-close-FY26-P09.yaml), 9 Oct 2026 13:55.

- The part after the colon is the saved line above, built the same way
  (`pc.saved_line(path)` or the clock), and only after the read-back matches.
  Other files saved in the same run may share the line.
- Everything a reader needs from the payload is already in the reply in
  plain words: totals and other figures in the figures block; provisional
  reasons, withheld or blocked figures with their reasons, and open
  decisions in the reply's own sections. The saved file adds nothing the
  user must read.
- A payload that was not built (blocked, or before an approval) is not
  saved and gets no line; the reply says why in plain words, as the skill
  defines.
- The save line is the only thing the reply says about the payload. It never
  adds the contract name or version, the validator or runner check that
  passed, the payload's machine state (`draft`, its blocker list), or the
  envelope; a blocker is already in the reply in plain words. For example,
  only: "Saved the customer section for the board pack: Saved to the plugin
  data folder (handoffs/customer-section-2026-10-05.yaml), 9 Oct 2026 14:24."
- The full payload is given only when someone asks for it, as an **Admin
  export** (below).
- When the data folder cannot be written, the payload is handed over per
  "When the data folder cannot be written" below, labelled as the admin
  export, so the next run can be given it.

**Write, then read back.** After every save, the skill reads the file back
(scripts use `pc.write_json`, which does this) and compares it with what it
meant to write. The saved line is emitted only after the read-back matches.
A read-back that fails is handled as below.

## Admin export

The config, the close-status file and every handoff payload are YAML. YAML
is never the main deliverable: the main deliverable is the card or report the
skill shows, and the file is written from the same values. The YAML is
offered only when someone asks for it ("show me the config file", "export the
setup", "give me the YAML", "show the handoff file", "show the payload"),
labelled:

> Admin export (for support, migration or recovery)

It goes in the support view of [run-ux.md](run-ux.md), as a fenced block or a
downloadable file where the host offers one. Offering it changes nothing on
disk and is not an approval.

---

## Never write to a connected system

**Never call a SharePoint, OneDrive or Google Drive write or upload tool, even
if one exists in the session.** That covers create, update, upload, copy,
move, share and delete tools on any file connector. Microsoft 365 and Google
Workspace are read for inputs only (see "What this does not change" below).
A connector write is never attempted, so it is never retried; when the data
folder cannot be written, the file is handed over by the fallback below.

## When the data folder cannot be written

If `setup` finds no folder that lasts (no plugin data folder and no
connected folder), the write fails, the read-back does not match, or the
folder will not persist past this session (the files are first written to the
session folder, per "No plugin data folder" below):

1. Do not retry, and do not try another location on a connected system.
2. Give the file to the user in the reply: inline as a fenced block for a
   small file (a config, a payload), or as a downloadable attachment where the
   host offers one. A handoff payload given this way is labelled as its
   Admin export (for support, migration or recovery); this is the only case
   it appears unasked.
3. Say, word for word, next to it:

   > Not saved: the plugin data folder could not be written. Keep this copy; the next run will ask for it.

4. Never emit the saved line for a file that was not written and read back.
5. A later run that needs the file asks the user for it (paste or path), per
   "Read first, write last" below. An unattended run lists it as a gap.

## No plugin data folder (Cowork, Claude.ai)

Some apps give the plugin no data folder that lasts past the conversation.
There, a folder the user connects to the task is the store ("Finding the
company setup" above). This section covers the case with neither. It covers
every skill and every path in this file.

1. **Check before the first write.** Every skill that writes runs
   `python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/pe_common.py" data-folder`
   once, with the same `--portco` as `setup` (if the plugin root variable is
   empty too, the same script by its path relative to the skill's folder,
   `../../shared/scripts/pe_common.py`) and uses the `path` it prints in
   place of the plugin data folder for every file in the tables above
   (`<path>/config/pe-config.yaml`, `<path>/trackers/…`,
   `<path>/handoffs/…`). Never pass a path that still holds the variable
   name. A connected folder prints `persistent: true`: save there as usual,
   with the connected-folder saved line.
2. **With `persistent: false`**, write to that session folder anyway, read
   back as usual, so later skills in the same conversation read the files
   there. Never stop with an error, and never stop the run to ask for a
   folder or a setting.
3. **At the end of the turn**, hand over the config (unless the setup page
   holds it, saved and read back, per "The setup page") and every file the
   next session needs (trackers, handoff payloads), each as a downloadable file
   where the host offers one, otherwise as a fenced block, each with the
   sentence from "When the data folder cannot be written" above, word for
   word. Never the saved line for these files: they last only for this
   conversation. Then, once per reply and never as a question, say word for
   word:

   > Nothing from this task is kept after it ends. To keep your setup and files, connect your finance folder (or the folder you set the company up in) to your next task.

   When the setup page holds the setup, say this instead, word for word:

   > Your setup is kept on your setup page. Trackers and other files from this task are not kept after it ends; to keep them, connect your finance folder to your next task.

   Onboarding asks the user to connect a folder for the company only when
   the session has no artifact tools, per its own step. With them, the setup
   page is where the setup is saved, and no folder is asked for.
4. **The next session** asks for the file, attached or pasted, per step 5
   above.
5. **In the reply**, say it in plain words ("this app keeps no files between
   conversations, so keep this copy"), never the folder's variable or path
   names, per [run-ux.md](run-ux.md).

---

## Evidence captures

Raw inputs are kept as history; handoffs and trackers are kept as latest
state. They follow different rules on purpose.

- **Path:** `${CLAUDE_PLUGIN_DATA}/evidence/<run_id>/<source>-<utc>-<sha8>.<ext>`,
  where `<utc>` is the extraction time in compact UTC (`20261008T141502Z`) and
  `<sha8>` the first eight hex characters of the content's sha256.
- **Append-only.** An evidence file is never overwritten or deleted by a
  skill. A re-read of the same source is a new file next to the old one.
- **Manifest.** Each capture appends one line to
  `evidence/<run_id>/manifest.jsonl`:
  `{source, item_id, modified, extracted_at, sha256, path}`. `modified` is the
  source's own modified time where the connector gives it, else null.
- **How:** scripts call `pc.snapshot(...)` from
  [scripts/pe_common.py](scripts/pe_common.py). Later steps compute from the
  saved file (see [computed-figures.md](computed-figures.md), "Input
  snapshots").
- **A long read is captured as it goes.** A data-room root or section listing,
  an inbox page or an export batch is captured as soon as it is read, so a
  later step (or a session that lost its context) reads the file, not memory.
- **Handoffs and trackers keep replace-on-rerun**: the latest payload for a period or record replaces the
  earlier one. A tracker that needs history records it as a status-history
  row within the file, not as a second file.

---

## Read first, write last

- **Step 1 of every skill reads the config** at the `config_path` from
  "Finding the company setup" above, once the "Mandatory setup preflight"
  above has verified the company and confirmed a config file exists. A blank
  field the skill needs is asked for, then written back to the config (old
  copy kept in `history/` first, `pe_common.py keep-history <config_path>`), per
  `onboard-portco` step 6. After the value is written, run
  `pe_common.py stamp <config_path> --by <skill-name> --filled <field path>`:
  it sets the saved date and removes the field from the blank list, so the
  setup (and its page) shows when it last changed. Any `confirmed_by`
  written with the value is a role ("CFO, Example Co"), never a name or
  email address. Never defaulted
  silently. An unattended run lists it as a gap instead (see
  [scheduling.md](scheduling.md)).
- **A tracker is read at the start of a run and updated at the end.** If the
  tracker is not there, the skill says so and starts a new one. It does not
  read a missing tracker as "nothing open": the first run of
  `revenue-leakage-check` has no prior findings because none were recorded, not
  because there were none.
- **Name the file read.** A skill states which config or tracker file it read
  and its modified date, in plain words, so a reader can tell which saved copy
  the run used and how recent it is.

## Where inputs come from

Every figure, record and document a skill uses is the company's own, read from
one of these, in this order:

1. a connected system (the connector the config names for that role);
2. a folder the config records for that system (`portco.export_folders`). A
   relative path is read from the folder the user works in: the connected
   folder in Cowork, the working directory in Claude Code. Never from the
   plugin's own folder;
3. a file the user attaches or names in this conversation, or a transcript the
   user pastes.

**Never read an input from the plugin's own folder** (where its skills and
scripts live, `${CLAUDE_PLUGIN_ROOT}`). Nothing there is the company's data:
any file there that looks like an export, a config, a tracker, a workbook or a
setup file belongs to someone else and is never read, listed or copied for a
run. When none of the three routes above has the input, it is missing: say so
in the decision form of [run-ux.md](run-ux.md), and ask for the export or the
connection. Do not search elsewhere on the machine for a stand-in.

**Route 3 needs neither a connector nor a configured export folder, on the
first run or any other.** A one-off attachment or pasted transcript is a
complete, standalone input: nothing about the config, `portco.export_folders`
or a connector's reachability is checked or required before a skill reads it.
Where the file states its own as-of date or period, use that; where it does
not, ask the user for it and record what they say, in plain words, as that
file's as-of. A skill never waits for a scheduled export, or tells the user to
set one up, before it will read a file already attached or pasted in front of
it — that instruction belongs only where no file or connector has the input at
all (rule above). Every other rule in this file still applies to a one-off
file: its as-of leads the output, what it does not cover is named as missing,
and absent data in it is never read as zero, per
[absent-is-not-zero.md](absent-is-not-zero.md).


---

## What this does not change

- **Microsoft 365 and Google Drive are read for inputs**: export folders,
  source documents, the data room folder, and the collections inbox only where
  inbox-read is on. They are never written to.
- **No skill claims it posted, sent, uploaded, filed or wrote to a system of
  record.** The ERP, the CRM and the fund's platform receive drafts a person
  enters, per [approval-gates.md](approval-gates.md).
- **The config never holds a credential**, per [secret-config.md](secret-config.md).
