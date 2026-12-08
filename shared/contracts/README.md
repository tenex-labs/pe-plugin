# Handoff contracts

**A handoff is not the skills on either side of it. It is the join between
them, and the join is where the wrong answers live.**

Each file here defines the shape one skill emits and another consumes. They
exist as their own files, separate from either skill, because a contract owned
by its producer drifts toward whatever the producer found convenient, and the
consumer discovers it at the board meeting.

All nine were written before either side was built, on purpose: defining a
handoff after both sides exist means one of them is wrong.

---

## The nine contracts

| Contract | Emitted by | Consumed by |
|---|---|---|
| [onboarding-config.md](onboarding-config.md) | `onboard-portco` | Every skill |
| [close-status.md](close-status.md) | `close-manager` | `multi-entity-consolidator` |
| [consolidated-close.md](consolidated-close.md) | `multi-entity-consolidator` | `board-pack-builder` |
| [variance-commentary.md](variance-commentary.md) | `variance-drivers` | `board-pack-builder` |
| [customer-section.md](customer-section.md) | `customer-health-check` | `board-pack-builder` |
| [board-pack-figures.md](board-pack-figures.md) | `board-pack-builder` (board-pack mode) | `board-pack-builder` (sponsor-reporting mode, the tie-out), `covenant-lender-reporting` |
| [won-deal.md](won-deal.md) | `deal-coach`, `rfp-responder` | `sales-to-cs-handoff-brief` |
| [onboarding-milestones.md](onboarding-milestones.md) | `sales-to-cs-handoff-brief` | `customer-health-check` |
| [approved-billing-setup.md](approved-billing-setup.md) | `billing-setup-validator` | `ar-collections` |

These contracts line up end to end from the close through sponsor and lender
reporting: `close-manager` → `multi-entity-consolidator` → `variance-drivers`
→ `board-pack-builder` (board-pack mode) → `board-pack-builder`
(sponsor-reporting mode) → `covenant-lender-reporting`. Each skill runs on its
own, reading the saved handoff from an earlier skill's own run; nothing
orchestrates the line end to end.

The shared add-back list is not its own contract. It lives in the config, as
one list every consumer reads, so it is a section of
[onboarding-config.md](onboarding-config.md).

---

## How a payload travels

The producer builds the payload as a YAML document whose first line is
`contract: <name>` and whose second is `contract_version: "<version>"`, the
version in that contract's header.

**Every payload is saved, and none is shown**, per
[../state-location.md](../state-location.md) ("Handoff payloads: saved, not
shown"). The producer saves each payload it builds to
`${CLAUDE_PLUGIN_DATA}/handoffs/<contract-name>-<period_id or record id>.yaml`,
provisional or not. Its reply never prints the payload: in its place it states
one plain line naming what was saved and for whom, then the saved line, e.g.
"Saved the consolidated close for the board pack and sponsor KPIs: Saved to
the plugin data folder (handoffs/consolidated-close-FY26-P09.yaml), 9 Oct 2026
13:55." Anything the user needs from the payload (totals, provisional
reasons, withheld figures with reasons, open decisions) is already in the
reply in plain words. The full payload is given only on request, as an Admin
export (for support, migration or recovery), in the support view of
[../run-ux.md](../run-ux.md). The worked example in each contract file shows
the saved file's shape for maintainers and consumers; it is reference only,
never something a skill prints to the user. A
re-run for the same period or record replaces the file. Two payloads keep their
own homes: the config (`${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml`) and the
onboarding milestones (`${CLAUDE_PLUGIN_DATA}/trackers/sales-to-cs-handoff-brief.<ext>`).
The saved file carries the release envelope (rule 11) as a top-level
`envelope:` block, and is checked with `shared/scripts/validate_handoff.py`
before it is saved and when it is read (rule 10).

**The consumer reads the saved payload first.** If its producer already ran
earlier in the same session, it reads the payload built then (from the file
its producer saved). Otherwise it reads the saved file for its period or
record from `handoffs/`, naming the file and its modified date. Only when
none is saved does it ask the
user to point to the file holding it or paste its admin export. It never
rebuilds a payload from memory.

---

## The rules every contract follows

### 1. No transformation step in between

The producer emits exactly what the consumer reads. Where a translation layer
appears, one of the two skills has the wrong shape, and the fix belongs in the
skill, not in a converter.

### 2. Every field declares its missing behavior

A contract is not a list of fields. It is a list of fields **and what the
consumer does when each one is absent.** Three permitted behaviors, and no
others:

| Behavior | Meaning |
|---|---|
| **Required** | The consumer blocks and says which field is missing and which skill should supply it |
| **Degrades** | The consumer proceeds and states the limit in its output, in words |
| **Optional** | Genuinely additive; absence needs no comment |

**"Guess" and "default silently" are not permitted behaviors.** Per
[../absent-is-not-zero.md](../absent-is-not-zero.md), an absent field is never
read as a zero, an empty list or a clean result.

### 3. A contract has a direction

A field belongs on a contract only if **the producer can physically write it at
emit time.** A value the consumer works out belongs on the consumer's own
output, never written back into the payload it received. A field "carried
forward from upstream" must exist upstream and mean the same thing. Each
contract says why any expected-looking field is *not* on it, so the next reader
does not add it back.

### 4. Identifiers carry both forms

Any field holding an entity, account, customer, deal, invoice or contract
identifier carries **the normalized key and the source system's verbatim
value**, never only one. The normalized form is what joins; the verbatim form
is what the controller recognizes and searches for in NetSuite or Salesforce.

### 5. Every amount carries its currency

Money carries its ISO currency code, and a translated amount says which rate
basis it used (period average, period end, historical). A total computed
across two currencies is not a total. An amount with no rate stays
**unpriced, not converted**.

### 6. Every period and date carries its basis

A period is a fiscal period from the portco's fiscal calendar, carried as its
id with its start and end dates. A timestamp carries its zone. No consumer
infers which period a figure belongs to.

**Execution time is separate from source time.** Every payload carries when
the run executed (`executed_at` in its envelope, rule 11, and the contract's
own `generated_at`, `as_of` or `emitted_at` field), read from the system clock
by code, never typed (see [../computed-figures.md](../computed-figures.md),
"Run clock"). Each source keeps its own `as_of`. The two are never merged: a
source whose `as_of` is after the run date is future-dated, not current (see
[../absent-is-not-zero.md](../absent-is-not-zero.md), "Future-dated is not
current"), and is listed first and kept out of period figures.

### 7. Every derived field carries its provenance

Anything the producer worked out rather than read carries where it came from:
which system or export, its "as of" date, and which query or filter. A value
supplied by the user at run time says "supplied in chat" and the date. A
consumer is entitled to know which inputs were read, which computed and which
supplied, because it has to say so in its own output.

### 8. Portco and entity scope travel with the payload

Every payload carries the portco it belongs to, and every figure the entity it
belongs to (or `consolidated`). A payload that loses its scope can be read
against another portco's config or another entity's currency.

### 9. Approval state is part of the payload, not an assumption

Where a gate sits before a handoff, the contract carries the approval state,
who approved and when. A consumer must be able to tell an approved setup from a
draft one without inferring it from context. Approval follows
[../approval-gates.md](../approval-gates.md): it covers exactly what was shown.

**Approval digests.** "Exactly what was shown" is recorded, not remembered.
Every approval carries:

| Field | What it holds |
|---|---|
| `approved_by`, `approved_at` | Who said yes, and when (timestamp with zone) |
| `approved_artifact_digest` | sha256 of the artifact as it was shown: the saved draft file, or the exact text shown, saved first |
| `input_digests` | `{name: sha256}` for every input the artifact was built from: source files, the config, the mapping tracker, the upstream payload |

Scripts build it with `pc.approval_record(...)` from
[../scripts/pe_common.py](../scripts/pe_common.py). On resume, and before any
consumer acts on an approval, the current inputs are hashed again
(`pc.stale_inputs(record, paths)`). **A changed or vanished input makes the
approval stale for the descendants of that input only**: the artifacts built
from it, and the artifacts built from those. Approvals on other branches stand.
A changed contract for one opportunity makes that opportunity's billing setup
unapproved, never every opportunity's. A stale approval reads as unapproved,
the run names the input that changed, and the gate is asked again with the
new artifact shown.

### 10. A figure that cannot stand is withheld: the withheld figure

A canonical figure (one a consumer reads as the number) is emitted only when
every prerequisite holds: its sources were read, every check it depends on is
**present and its difference is zero**, its basis is confirmed, all of its
components are present, and any approval it needs is given. When any one
fails, the figure is **withheld**:

```yaml
board_adjusted_ebitda: {value: null, reason: "checks.balance_sheet difference 12.00 in consolidated-close FY26-P09", blocked_by: [checks.balance_sheet]}
```

- `reason` is required, in words a CFO can act on. `blocked_by` names each
  failed prerequisite by its field or check name.
- A check that is null, absent or `not checked` is a failed prerequisite,
  exactly like a non-zero one. A check the contract does not name is still a
  check if the producer's script emits it.
- Illustrative math (what the figure would be if the check tied) goes in a
  typed `diagnostics` object on the same payload, each entry
  `{name, value, basis, why_not_canonical}`. **A consumer never reads
  `diagnostics` as canonical**, never quotes it as the figure, and never feeds
  it into its own calculation.
- A consumer that receives a withheld figure repeats its reason and treats
  every figure it would have built from it as withheld too, with the same
  `blocked_by`.
- `shared/scripts/validate_handoff.py` fails a payload where a canonical figure
  is a bare number while a prerequisite failed, or a withheld figure has no
  reason. Producers run it before saving; consumers run it when they read.

### 11. Every saved file carries the release envelope

Every payload and figures file a skill saves carries the envelope defined in
[../release-envelope.md](../release-envelope.md): portco, period, scope,
source and config digests, revision, plugin version, `executed_at` from the
clock, `release_state` (`draft`, `review_only` or `approved`) and blockers. A
skill writes only the files its own Output defines.

---

## Versioning

Each contract carries `contract_version`, a string, given in its header. The major
number increments when the shape changes, the minor when a field is added that
consumers may ignore. A consumer reading a version it does not know reads the
fields it knows and treats the rest as absent, following the missing behavior
above.

## Adding a contract

A new one is needed whenever a skill's structured output becomes another
skill's declared input. Write it before either side. Give every field a type, a
source and a missing behavior, and include a worked example. The example is
what makes a shape mismatch obvious to a reader, which a field table alone does
not.
