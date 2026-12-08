# Release envelope: what every saved file carries

**Shared across the plugin.** Every file a skill saves (a handoff payload, a
figures file, a tracker export) carries this envelope.
A report file (the full copy of a long table, in `reports/`) is the one
exception: a reading copy no skill reads as an input, per
[state-location.md](state-location.md) ("Report files"). It
is rule 11 in [contracts/README.md](contracts/README.md).

A file outlives the conversation that made it. A month later, someone opens
`board-pack-figures-FY26-P09.yaml` and has no way to tell which portco, which
inputs, which revision, or whether anyone approved it. The envelope answers
those questions from the file alone.

---

## The fields

| Field | What it holds | Where it comes from |
|---|---|---|
| `envelope_version` | `"1.0"` | Fixed |
| `portco` | The portco the file belongs to | The config's `meta.portco` |
| `period` | The fiscal period id (or the record id, for a record-keyed file) | The run |
| `scope` | `consolidated`, an entity id, an account, an opportunity, or a named subset | The run. A partial scope names what it covers |
| `skill` | The skill that wrote the file | Fixed per skill |
| `plugin_version` | The plugin version | `.claude-plugin/plugin.json`, read by code |
| `executed_at` | When the run executed, with zone | The system clock, read by code. Never typed (see [computed-figures.md](computed-figures.md), "Run clock") |
| `run_date` | The date the run treats as today | `--run-date`, or the date part of `executed_at` |
| `source_digests` | `{file name: sha256}` for every input file read, `"not read"` for one named but not readable | Code |
| `config_digest` | sha256 of the config file read, or `"not read"` | Code |
| `revision` | 1 for the first file for this period or record, then +1 on each re-run that replaces it | The previous file's envelope |
| `release_state` | `draft`, `review_only` or `approved` | The run and its gates. See below |
| `blockers` | List of strings, each a reason the file is not releasable. Present even when empty | The run |

Source "as of" dates and extraction times stay in the payload's own sources
rows (contract rule 7). The envelope records *which bytes* were read; the
payload records *how current* they were. Both are needed: two files with the
same as of date can still hold different bytes.

## Release states

| State | Means | A consumer may |
|---|---|---|
| `draft` | Built, not yet shown for approval, or built with open provisional reasons | Read it and repeat its blockers and provisional reasons |
| `review_only` | Shown to a person, or held for a decision, and not approved. Every withheld figure and failed check is in `blockers` | Read it to review; never present it as final |
| `approved` | A person approved exactly this file, per [approval-gates.md](approval-gates.md). The approval record (rule 9 approval digests) matches the file and its inputs | Treat it as approved for the scope named |

An `approved` file carries no blockers. A file with any blocker is `draft` or
`review_only`. A consumer never upgrades a release state; only the producer's
own gate does, and only with an approval record whose digests still match.

## How a skill writes one

Scripts build the envelope with `pc.envelope(...)` and save with
`pc.write_json(path, payload, env)` from
[scripts/pe_common.py](scripts/pe_common.py). `write_json` writes
`{"envelope": ..., "payload": ...}`, reads the file back, and fails if the
read-back differs. For a YAML handoff payload, the envelope is a top-level
`envelope:` block above the payload fields.

Before saving, and again when a consumer reads the file, run:

```
python3 "${CLAUDE_PLUGIN_ROOT}/shared/scripts/validate_handoff.py" <file> --contract <name>
```

It fails on a missing envelope field, an unknown release state, or a
canonical figure that should have been withheld (rule 10). A failure is
fixed before the file is saved; a consumer that sees a failure treats the
file as `review_only` and says why.

## Files a skill may write

A skill writes only the files its own `## Output` section defines, plus its
evidence captures (see [state-location.md](state-location.md), "Evidence
captures"). It never writes a figures file, a scratch export or a summary file
that its Output does not name. A figures file a reader finds on disk with no
Output behind it has no contract, so nobody can tell what it claims.

## Where earlier files had none

A file saved before the envelope existed has no `envelope` block. A consumer
reads it, says "no release record: revision and inputs not recorded", and
treats it as `draft`.
