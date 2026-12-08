# Call prep and call scoring

Load for Steps 3–6 of `deal-coach`.

The calculations:

- Methodology score per call = criteria met ÷ criteria applicable for that
  stage (e.g. MEDDICC: metrics, economic buyer, decision criteria, decision
  process, paper process, pain, champion).
- Talk ratio = rep speaking time ÷ total call time; question count; next step
  set (yes/no, dated).

Each is computed in code and printed into the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## Which methodology

The methodology is the team's, from the config's `sales_methodology` row for the
deal owner's team: `methodology`, `criteria_by_stage`, `call_guides` and
`economic_buyer_stage`. It is adapted by team, product line, segment and
deal stage. The config holds criteria by stage per team; product line and
segment come from the deal and `company_definitions`, and are stated on the
prep sheet and score so a reader sees which version was applied. The config
does not hold a separate criteria set per product line or segment; where a team
uses one, it is not in the config yet and the skill asks for it rather than
inventing one.

A deal whose owner's team has no row is not scored. Another team's criteria are
never borrowed.

## The prep sheet

Three inputs, and only these: the deal (stage, amount, close date, close-date
history), the stakeholders with their roles, and the last-call recap.

| Part | Drawn from |
|---|---|
| Questions | Each criterion applicable at the stage and not yet met on prior calls, phrased as a question for this deal |
| Inspection points | Each gap a manager would inspect: a criterion unmet, a stakeholder with no role, a next step with no date, a risk flag from Step 7 |
| Last call | The recap: what was agreed and the next step it set |

Each question and point cites its source record. The prep sheet is internal.

## Marking a criterion met

A criterion is met on a call when the transcript shows it, and the line that
shows it is quoted beside the mark. A criterion that is "met" only because a
CRM field says so, with nothing on the call, is marked not met for the call and
the CRM field is noted; the score is about the call.

A criterion the config marks not applicable at the stage is excluded from the
denominator and listed as excluded. Excluded is not met.

The config marks a criterion not applicable by leaving it off the stage's list.
So the excluded criteria are the team's full set (every criterion named at any
stage of `criteria_by_stage`) minus the stage's list, named one by one. The
stage is the CRM stage on the call date (SKILL.md Step 4), never the meeting
title. Example
with an example config: at `3 - Solution` the applicable criteria are pain,
metrics, champion, economic_buyer and decision_criteria; decision_process and
paper_process are excluded. "None excluded" is written only when that
difference is empty. The fixed slot is in SKILL.md Step 4.

## Talk ratio and question count

Both need the rep's turns told apart from everyone else's.

- **Talk ratio** needs speaker labels and timing, and is computed by
  the skill's script `scripts/talk_ratio.py`. It reports one of two
  fields, never both:
  - `talk_ratio_measured`: every cue has a start and an end (a Zoom VTT, or a
    Zoom text export with `[start - end]` cues). Rep time is the sum of the
    rep's cue durations.
  - `talk_ratio_proxy`: cues carry a start time only. Each turn runs to the
    next turn's start, and the last turn runs to the stated call end (or is
    not counted, and named, when no end is stated). The method is printed
    beside it, and it is never called measured.
  Total call time is the stated duration when the file gives one, otherwise
  00:00:00 to the last cue end; the basis is printed. A file the script cannot
  parse is **not measured**, with the reason. Most pasted transcripts carry no
  timing: the ratio is not measured.
- **Question count** needs speaker labels. It counts the questions on the rep's
  turns, and the figures block says so.
- **Which speaker is the rep.** The rep is the opportunity owner in the CRM.
  Matching a speaker label to the owner's name is a match on text; where the
  label is not the owner's name, ask. An unattended run leaves both figures not
  measured.

## Next step

Yes when the call ends with an agreed next action; dated when that action has a
date or a day named. "Let's reconnect soon" is yes, undated. No next step is no.

## The follow-up email

A labelled draft, per
[../../../shared/secret-config.md](../../../shared/secret-config.md):

````
**Draft for your review, not sent: Follow-up email, Customer A**
To: <the contact on the call>
Subject: <subject>

<anything the rep should check before sending, outside the body>

```text
…
```
````

It restates what was agreed and the next step. It never carries a methodology
score, a deal-risk flag, a discount basis or another customer's name.
