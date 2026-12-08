# Commitments, and checking them against the contract

Load for Steps 5–6 of `sales-to-cs-handoff-brief`.

The calculation: uncontracted commitments = commitments found
in notes − commitments found in the contract.

---

## Where commitments come from

| Source | How it is cited |
|---|---|
| CRM opportunity notes and logged emails | Note or email date and author |
| Call transcripts | Call date, speaker, and the transcript's `source` (`zoom_export`, `pasted`, or `gong` where its transcript capability is proven) |
| `last_call_recap` from a deal-coach payload | "per deal-coach recap, <call date>" |
| `commitments_in_response` from an rfp-responder payload | Question id, `answer_source`, and "from the drafted response" while `response_state` is `draft` |

"Notes" in the formula means all of these: everything that is not the signed
contract.

## The four types

The four types are features, timelines, discounts and custom terms. Every
commitment is typed as one of the four. An RFP commitment typed `other` by its
producer is shown under the closest of the four with its original type beside
it; when none is close, under custom terms, with `other` beside it.

An obligation the customer asks for and the seller accepts, on a call or in a
note, is a custom-terms commitment even when the contract carries it: a PO on
every invoice, quarterly business reviews, a data export on exit. It is
counted, then shown under "Checked, nothing wrong" with its clause. The price
terms restated on a call (seats, price, term, billing frequency, payment
terms) are not commitments.

## Evidence rules

- **Same text on N.** A note found verbatim on other opportunities ("Customer
  very engaged, strong champion") is a template. It is shown as the fixed line in SKILL.md Step 5.3,
  `- **Template note, same text on N.** ...`, with the count, and it is not this deal's commitment or stakeholder
  evidence.
- **Not a data join.** A relationship asserted only in text ("the Leeds site
  will be on the same contract") is labelled "per transcript text, not a data
  join" until the contract or the CRM carries it. Name the other party as the
  text names it ("Customer N Plumbing"), never only as "a sister
  company".
- **A library answer is not a commitment to this customer** unless the response
  drafted for them contains it.

## Matching to the contract

For each commitment, look for the clause that grants it.

**Terms incorporated by reference.** When the order form incorporates an MSA,
standard terms, a DPA or an SLA by reference ("subject to the Master
Subscription Agreement dated ..."), read that document too, and cite its
clause. Until it is read, a commitment not found in the order form is "not
found in the pages read", kind `not checked`, and the document not read is
named. It is never "not in contract" on the order form alone.

| Result | Where it goes |
|---|---|
| Found in the contract | "Checked, nothing wrong," with the clause cited |
| Not found in the contract, MSA and other incorporated terms all read | Uncontracted, flagged, kind `not in contract`, with the note line and the search made |
| Found, but on different terms (60 days promised, 90 in the contract; a % in the notes, a price in the contract) | Uncontracted as promised, kind `conflicts with contract`, with both texts verbatim. Amounts on different bases or in different currencies stay unpriced, not converted |
| Not found, and an incorporated document is not read | "Not found in the pages read", kind `not checked` |
| Contract not read | Not checked, kind `not checked` |

"Not in the contract" cites what was searched (the clause headings or terms
looked for) per [../../../shared/computed-figures.md](../../../shared/computed-figures.md);
a contract read only in part makes the result "not found in the pages read."

## Stakeholders, success criteria, red flags

- **Stakeholders and roles**: from CRM contact roles, then transcripts, each
  with its source. A role heard only on a call is labelled per transcript text.
- **Success criteria**: what the customer said would make the deployment a
  success, verbatim where possible. They also go on the milestones record so
  customer-health-check can say what "first value" was agreed to mean. A
  success criterion is not a commitment: it is never typed as a feature or
  timeline, never counted in the uncontracted formula, and never flagged
  uncontracted, even when it names a report or a date.
- **Red flags**: from notes and transcripts, plus any `deal_risk_flags` from a
  deal-coach payload, cited to deal-coach.
