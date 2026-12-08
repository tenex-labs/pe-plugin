# Scheduling — what the plugin provides, and what it does not

Recurring skills run on a schedule set at onboarding; the rest run when
someone asks. That sentence has two halves, and only one of them is
something a plugin can deliver.

**A plugin cannot schedule itself.** It ships skills — markdown that shapes how
Claude works — not a running process. Nothing inside this repository can wake
up at 7am to work the AR inbox. Pretending otherwise is how an AR team ends up
believing a priority list is being produced when nothing is producing it.

So the responsibility splits, and both halves have to hold:

| | |
|---|---|
| **The plugin provides** | A run that is safe to execute unattended: it asks nobody anything, it is idempotent, and it reports its own gaps rather than stalling on them |
| **The host provides** | The trigger — whatever starts a Claude session on a cadence, or on an event such as a closed-won deal |

The plugin never claims a run happened that the host did not trigger.

---

## The cadence

| Skill | Cadence | Kind |
|---|---|---|
| `onboard-portco` | Context refresh: scheduled (interval set by the company) | Recurring |
| `ar-collections` | Daily, each morning | Recurring |
| `close-manager` | Daily during close | Recurring |
| `variance-drivers` | Monthly, day 10 | Recurring |
| `deal-coach` | Rollup: weekly. Per call: on request | Recurring + on request |
| `customer-health-check` | Weekly | Recurring |
| `covenant-lender-reporting` | Cash tracker: weekly. Otherwise on request | Recurring + on request |
| `revenue-leakage-check` | Monthly, after close | Recurring |
| `billing-setup-validator` | On deal close | Event |
| `sales-to-cs-handoff-brief` | On closed-won | Event |
| All others | On request, tied to board, lender, fund or RFP deadlines | On request |

The cadence the portco chose is recorded in the config, and the approved
close cadence (status runs, variance day, reporting day) in its policies (see
[contracts/onboarding-config.md](contracts/onboarding-config.md), "Policies") so a skill
can say what it is meant to cover, for example which day of close it is. The
config records the intent. It does not make anything run.

---

## What "safe to execute unattended" requires

Three properties, and each is a real constraint on how the skills are written.

**It asks nobody anything.** There is no one there to answer. Where an
attended run would ask — a blank config field, an input asked for at run
time, an unconfirmed policy, which of two overlapping windows to use — the
unattended run does not ask. It reports the field or input as a gap, named in plain words, never by config path, skips only
the figure that needs it, and completes everything else. A blank field is not
written back, because nobody supplied it. A run that blocks on a question
produces nothing, and nothing is worse than a partial result, because nobody
finds out until the AR stand-up.

**It is idempotent.** A re-run for the same day, period or week replaces that
run's entry in the tracker rather than appending a second one. Someone will
re-run it — after a late export lands, or because the first run was mistrusted
— and two priority lists for one morning is worse than one, because now the AR
team argues about which is right.

**It reports gaps rather than failing on them.** If the export did not land,
the run still completes and says so at the top, per
[absent-is-not-zero.md](absent-is-not-zero.md). A missing export is a finding,
not an exception.

**And it decides nothing.** Where an attended run would get a yes, the
unattended run shows a provisional result and lists what is awaiting approval,
per [approval-gates.md](approval-gates.md). An unattended
`billing-setup-validator` drafts the exception report and stops: the ERP
billing setup waits for the approval. Every unattended output is a draft, as
every attended one is. Nothing is sent.

---

## How a portco actually triggers a run

Any mechanism that starts a Claude session on a cadence works. The plugin does
not care which, and does not ship one:

- **The host's own scheduling**, where the portco's Claude environment has it
- **The operating system** — cron, Task Scheduler — invoking Claude headlessly
  against a prompt like *"run the AR collections triage for today"*
- **A person**, which is a legitimate answer. Saying "run collections" at 8am
  produces the same output, and it is where most portcos will start

The plugin's job is to make all three produce the same output. That is what
idempotence and the no-questions rule buy.

---

## What a skill may claim

**A skill may say it is safe to run unattended,** and may describe its intended
cadence ("daily during close," "day 10"), because that shapes correct
behaviour: which period it covers, the freshness banner, which tracker entry it
replaces.

**A skill never tells a user something has been scheduled, and never reports a
scheduled run as having happened.** "close-manager is designed to run daily
during close" describes the design. A sentence saying the plugin has set up the
daily run would be false, and no skill writes it. Nor does a skill write a
denial of it ("nothing here says a run has been scheduled"): its output does
not mention scheduling at all. The trigger is the host's, and that is all a
skill says about it.

`onboard-portco` records the chosen cadence and then hands over this file's
answer: here is what each run needs, here is how to trigger it on your side.
