# Live customers: the health score, at-risk ARR, flags and outreach

Load for Steps 3 and 5–8 of `customer-health-check`.

The calculations:

- Usage ratio = active users ÷ licensed seats (or usage ÷ segment benchmark).
- Contact gap = days since last customer touch − segment cadence target.
- Health score (0–100) = weighted sum of usage ratio, contact gap, open support
  tickets and sentiment; weights from the config. Red < 50, amber 50–70, green
  > 70.
- At-risk ARR = sum of ARR on red accounts renewing within 180 days.

Renewal proximity is not in the score: the formula leaves it out and weights
sentiment. The formula is used as written, and renewal proximity is used only
for the 180-day at-risk filter. The output says so.

All computed in code and printed in the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## The inputs no system supplies

| Input | Asked as | Not supplied |
|---|---|---|
| Sentiment | A value per account, or the source and field to read it from, with its scale | Every health score not measured |
| Scaling of the four inputs to a common scale | For each input, how a raw value maps onto the scale the 0–100 score uses, and which direction is good (a higher contact gap and more tickets are worse) | Every health score not measured |
| Retention window | Start and end dates for NRR and GRR | NRR and GRR not measured |

Each is cited "supplied in chat, <date>" and recorded in the tracker as a
definition row. A later run, attended or not, reuses a recorded definition and
cites its original date at the top of the output. Sentiment values themselves
are data, not definitions: only a named source is reused, never last week's
values. Never offer a typical scale, weight or window, even to reject it.

## The four inputs, per account

| Input | Source | Not measured when |
|---|---|---|
| Usage ratio | Active users and licensed seats; else usage and the segment's `usage_benchmark` | No usage data |
| Contact gap | Last customer touch from the CRM or CS platform; `contact_cadence_target_days` | No touch date anywhere. A templated message found verbatim on many accounts is "same text on N" and is not a touch |
| Open support tickets | Zendesk export or the CS platform | The support source was not read. An export that started recently has no history, not zero tickets |
| Sentiment | Step 3 | Not supplied |

## Score and band

1. Put each input on the supplied scale.
2. Weight with the segment's `weights` (`usage_ratio`, `contact_gap`,
   `open_tickets`, `sentiment`) and sum to 0–100.
3. Band: below 50 red; 50 to 70 amber; above 70 green.

Any input not measured: the score and band are not measured. The score is never
computed from the other three.

The config's segment `thresholds` (e.g. `red_below`, `green_above`) are shown
beside the bands. Where they differ from 50 and 70, the output names the
difference; the cut-offs above are the ones used, and the config's are shown
for comparison.

## At-risk ARR

- Red accounts with a CRM renewal date within 180 days of today. Their ARR is
  summed in code.
- Accounts renewing within 180 days with a score not measured are listed beside
  it with ARR and reason (`not_measured_renewing_180`). They are not in the sum
  and not cleared.
- ARR is in the config's ARR definition. An account's ARR in another currency is
  unpriced, not converted: listed in its own currency, out of the sum, named.
- A renewal asserted only in a note is per note text, not a data join; the CRM
  renewal date is used.

## Flags, contacts and outreach

**Flagged:** every red account, and every new customer with a late or stalled
milestone. Only red accounts are flagged on score, not amber, and the output
states it.

**Suggested contact:** the customer-side contact on the CRM account whose role
fits the issue, with the role cited, and the account manager (CRM owner) who
will send. The choice and its basis are shown for the account manager to change.

**Outreach draft:** a labelled draft, per
[../../../shared/secret-config.md](../../../shared/secret-config.md):

````
**Draft for your review, not sent: Outreach, Customer B**
To: <the suggested contact, with their role>
Subject: <subject>

For the account manager to send. Risk band: <red, or the late or stalled
milestone>. Score drivers: <the inputs that moved the score>.

```text
…
```
````

The risk band and the score drivers are for the account manager and sit
outside the email. Reject the body if it holds a health score, a band, "at risk," a usage ratio
framed as a score, another customer's name or anything from the figures block.
A fact the customer would recognise ("your go-live was planned for 29 November")
may stay. The account manager sends it.

## Checked, nothing wrong

Accounts scored amber or green and not flagged, and new customers with every
milestone on track, are shown in their own block with the count and two or
three rows. They are not in any problem count.
