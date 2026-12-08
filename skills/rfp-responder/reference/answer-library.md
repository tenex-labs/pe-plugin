# The past-answer library

Loaded at Steps 2, 5 and 9.

## Where it lives

`${CLAUDE_PLUGIN_DATA}/trackers/rfp-responder-answer-library.csv`, per
[../../../shared/state-location.md](../../../shared/state-location.md) (a
proposed name; the brief fixes one file per skill and this skill keeps two).

Columns:

| Column | Holds |
|---|---|
| `answer_id` | Stable id |
| `question_text` | The question the answer was written for, verbatim |
| `answer_text` | The approved answer, verbatim |
| `first_written_for` | The customer or RFP it was first written for |
| `written_by` | The owner who wrote it |
| `approved_at` | When it was approved into the library, with zone |
| `source_rfp` | The RFP title and file it came from |

Only approved answers are in the library. There is no draft state in it.

## Match confidence

Each parsed question is compared to `question_text` in the library and given
one of three levels by similarity:

| Level | What happens |
|---|---|
| High | The library answer is drafted in |
| Medium | The library answer is drafted in, marked for review |
| Low | Not answered. Routed to an owner on the owner list |

**No fixed similarity cut-off separates high, medium and low.** Every answer's level is shown with the library answer it matched, so a
reviewer can see why. No question is answered from nothing.

**Stale and generic answers drop to medium.** A library answer that would
match high is capped at medium, marked for review, and labelled:

- `generic`: the same answer reused for two or more customers
  (`first_written_for`, or "same text on N") that names no product specifics
  (no product, module, feature, version, limit or figure).
- `stale`: older than a configured age, counted from `approved_at`. No age is
  configured yet, so this label is never applied and no age is assumed.

The label shows beside the level in the review view, never in the response.

The confidence level is internal. It appears on the internal review view and
never inside the draft body of the response.

## Reuse checks

- **Same text on N.** An answer reused across many RFPs is shown with that
  count in the review view. It is the library's text, not evidence of what
  this customer was promised, until it is in this response.
- **First written for.** Before a library answer goes into the response, its
  text is checked for the name in `first_written_for` and any other customer
  name. A name found is stripped and the reply says which answer it was in.
- **Narrative claims.** A library answer saying a feature "is live for the
  Leeds district" is per library text, not a data join to anything this
  customer is buying.

## Adding answers (Step 9)

New answers come from owners. Each is shown in full, one at a time: the
question, the answer, who wrote it, which RFP. Then stop. On an explicit yes in
a later turn, append that one row with `approved_at` set. "Add the rest" adds
only answers already shown. An answer edited after it was shown is shown again.

An unattended run never adds to the library.
