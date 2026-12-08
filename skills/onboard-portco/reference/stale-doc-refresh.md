# The stale-document refresh

Loaded at Step 9. On each scheduled refresh, compare each source document's
modified date to the config and flag anything newer.

## The rule

**Staleness = source modified date later than config capture date.**

For each row in `meta.source_documents`:

| Current modified date of the document | Result |
|---|---|
| Later than `captured_at` | **Stale.** Flag it with both dates and the layer |
| On or before `captured_at` | Current |
| Could not be read (file moved, connector not live, permission) | **Not checked.** Never reported as current |

The comparison is against `captured_at`, the config capture date. `modified_at_capture` is shown beside it so the reader can see how far
the document has moved.

## What the refresh output carries

1. A figures block: documents in the config, documents checked, stale, not
   checked. The four add up.
2. The stale list, one row each, in plain words: document, where it is,
   whether it came from the fund or the company, the capture date, the
   current modified date (both dates as YYYY-MM-DD), and which skills read values captured from it (the
   credit agreement feeds `covenant-lender-reporting`; the fund setup file
   feeds `board-pack-builder` (both modes); call guides feed
   `deal-coach`).
3. The not-checked list, with the reason for each.

## What a refresh does not do

- **It does not re-capture values.** A stale credit agreement is flagged, not
  re-read into the config. Re-capturing is a reconfigure (Step 8), with the CFO,
  showing current against proposed.
- **It does not rewrite the config.** An unattended refresh asks nobody and
  decides nothing, per
  [../../../shared/scheduling.md](../../../shared/scheduling.md).
- **It does not claim a schedule.** The refresh interval is whatever the
  company recorded, and the trigger is the host's.

It is idempotent: a re-run on the same day produces the same list.

## What consumers do with a stale document

Per the contract's missing-behavior table, a skill reading a value captured
from a stale document uses the captured value and says at the top that the
document is stale and when it was modified. It never presents the captured
value as current.
