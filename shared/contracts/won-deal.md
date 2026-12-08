# Contract: the won deal

**Emitted by** `deal-coach` and `rfp-responder`
**Consumed by** `sales-to-cs-handoff-brief`
**Contract version** 1.1

Rules that govern every contract are in [README.md](README.md).

---

## Why this shape

Two producers feed one consumer, and they hold different things.

**deal-coach** has worked the deal call by call. It holds the CRM deal it read,
the stakeholders, the transcripts it scored and the last-call recap. Those are
exactly the "deal notes and call transcripts" the handoff brief turns into a CS
brief.

**rfp-responder** holds the response: what the portco said it would do, in
writing, question by question. Those are commitments the handoff brief must
check against the signed contract, the same way it checks commitments from
notes.

So the contract has a common header and two bodies, one per producer. A field
that only one producer can write is on that producer's body only.

**Won status is a snapshot, not the trigger.** Both producers emit before the
deal is won: deal-coach after a call, rfp-responder when the response is
drafted. Neither can write "won" at emit time unless the CRM already said so
when it read it. So the payload carries the CRM stage *as read*, with its
time, and the consumer confirms closed-won from the CRM itself, its own input.
`sales-to-cs-handoff-brief` continues only on a won deal; that check belongs
to the consumer, at the moment it runs.

---

## Fields

### Common header

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `contract_version` | string | Required | `"1.1"` |
| `portco` | string | Required | Rule 8 |
| `producer` | enum | Required | `deal-coach` or `rfp-responder` |
| `emitted_at` | timestamp with zone | Required | Read from the clock by code, never typed (rule 6). The saved file carries the release envelope (rule 11) |
| `account_name` | string | Required | As the producer read it |
| `opportunity_id` / `opportunity_id_verbatim` | string or null | Required from `deal-coach`; Degrades from `rfp-responder` | rfp-responder's inputs do not include the CRM, so it usually has no id. The consumer then asks which opportunity the RFP belongs to |
| `crm_stage_at_emit` | `{stage, read_at}` or null | Degrades | The CRM stage the producer saw, and when. Null from rfp-responder. Never treated as won status by the consumer |

### Body from `deal-coach`

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `stakeholders` | list of `{name, role, source}` | Degrades | As read from the CRM and transcripts. `source` cites which |
| `transcripts` | list of `{call_date, source, ref}` | Degrades | `source` is `zoom_export`, `pasted`, `zoom_connector` or `gong`. `ref` is the file path or "pasted in session, <date>" |
| `last_call_recap` | `{call_date, text}` or null | Degrades | |
| `deal_risk_flags` | list of `{flag, detail}` | Optional | The flags deal-coach raised; the consumer may use them as red flags, citing deal-coach |

### Body from `rfp-responder`

| Field | Type | Behavior | Notes |
|---|---|---|---|
| `rfp_ref` | `{title, issuer, due_date, file}` | Required | |
| `response_ref` | `{file, drafted_at}` | Required | The assembled response draft |
| `commitments_in_response` | list | Required | Present even when empty. Each: `question_id`, `text` (verbatim from the response), `type` (`feature`, `timeline`, `discount`, `custom_term`, or `other`), `answer_source` (`library` or `owner`), and `library_entry` (v1.1) |
| `commitments_in_response[].library_entry` | `{id, approved_by, approved_at, sha256}` or null | Degrades | v1.1. For a `library` answer: the past-answer library entry used, who approved it and when, and the sha256 of the entry's text as used. Null for an `owner` answer. A library answer with no approval record is unapproved, and the consumer says so |
| `open_questions` | list of `{question_id, owner}` | Required | v1.1. Present even when empty. Every RFP question still waiting on an owner's answer, with the owner named |
| `mandatory_unresolved` | list of `{req_id, status}` | Required | v1.1. Present even when empty. Every mandatory requirement not shown as met: `status` is `unassessed` or `not met` |
| `confidence_counts` | `{high, medium, low, not_assessed}` | Required | v1.1. Counts of answers by the producer's confidence label, from code |
| `opportunity_mapping` | `{opportunity_id, confirmed_by, confirmed_at}` or null | Degrades | v1.1. Which CRM opportunity this RFP belongs to, as confirmed by a person during the producer's run. Null when nobody confirmed it then. A mapping inferred from names is never recorded here |
| `response_state` | enum | Required | `draft` at emit. The plugin does not know whether a person submitted it, or with what edits |

---

## What is deliberately not on this contract

- **Authoritative won status.** Covered above: it is the consumer's CRM check.
- **CRM notes and emails.** The handoff brief reads them from the CRM itself,
  per its own step 1. Copying them here would make two versions.
- **The signed contract.** The consumer reads it from Docusign or file export.
- **Coaching notes and methodology scores.** They are about the rep, not the
  customer, and the consumer does not read them.
- **Uncontracted commitments.** The consumer computes them (commitments found
  in notes − commitments found in the contract) on its own output.

---

## Worked examples

From deal-coach, after the final call:

```yaml
contract: won-deal
contract_version: "1.1"
portco: "Example Co"
producer: deal-coach
emitted_at: 2026-09-24T16:05:00-06:00
account_name: "Customer A"
opportunity_id: "006Hx0000RZ8Q1"
opportunity_id_verbatim: "Customer A - Core Platform - FY27"
crm_stage_at_emit: {stage: "Negotiation", read_at: 2026-09-24T16:01:00-06:00}
stakeholders:
  - {name: "Customer CFO", role: "Economic buyer (CFO)", source: "Salesforce contact role"}
  - {name: "IT director", role: "Champion (Director of IT)", source: "transcript 2026-09-24"}
transcripts:
  - {call_date: 2026-09-10, source: zoom_export, ref: "Sales/Exports/Zoom/2026-09-10-customer-a.vtt"}
  - {call_date: 2026-09-24, source: pasted, ref: "pasted in session, 2026-09-24"}
last_call_recap:
  call_date: 2026-09-24
  text: "Agreed pricing; customer asked for SSO by go-live and a 30-day pilot extension. Next step: legal review of order form, dated 2026-09-30."
deal_risk_flags:
  - {flag: "close date pushed 2+ times", detail: "moved from 2026-08-31 to 2026-09-15 to 2026-09-30"}
```

From rfp-responder, when the response was drafted:

```yaml
contract: won-deal
contract_version: "1.1"
portco: "Example Co"
producer: rfp-responder
emitted_at: 2026-08-18T11:30:00-06:00
account_name: "Customer A School District"
opportunity_id: null
opportunity_id_verbatim: null
crm_stage_at_emit: null
rfp_ref: {title: "RFP 2026-114 Student Information Analytics", issuer: "Customer A School District", due_date: 2026-08-29, file: "Sales/RFPs/Customer A-RFP-2026-114.pdf"}
response_ref: {file: "Sales/RFPs/Customer A-response-draft.docx", drafted_at: 2026-08-18T11:20:00-06:00}
commitments_in_response:
  - {question_id: "3.4", text: "Single sign-on via SAML 2.0 is available at go-live.", type: feature, answer_source: library, library_entry: {id: "LIB-0142", approved_by: "IT director", approved_at: 2026-05-12T09:30:00-06:00, sha256: "9b1e4c2d7a3f5e6b8c0d1e2f3a4b5c6d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b"}}
  - {question_id: "5.1", text: "Implementation completes within 60 days of contract start.", type: timeline, answer_source: owner, library_entry: null}
open_questions:
  - {question_id: "7.2", owner: "Head of Security"}
mandatory_unresolved:
  - {req_id: "M-09", status: unassessed}
confidence_counts: {high: 41, medium: 9, low: 3, not_assessed: 1}
opportunity_mapping: null
response_state: draft
```

The two payloads name the same customer differently ("Customer A" in the
CRM, "Customer A School District" on the RFP). The consumer does not join
them on the name; that would be per RFP text, not a data join. It asks which
opportunity the RFP belongs to, then reads both.

---

## Missing behavior for the consumer

| Situation | What `sales-to-cs-handoff-brief` does |
|---|---|
| The CRM does not show the opportunity closed-won when the consumer runs | Required. Blocks. The brief is not drafted ahead of the win |
| No payload at all | Degrades. Build the brief from the CRM, notes, emails, transcripts and contract it reads itself, and say no deal-coach or RFP context was received |
| `opportunity_id` null (rfp-responder) | Degrades. Ask which opportunity the RFP belongs to. Never match on account name |
| `transcripts` empty | Degrades. Say no transcripts were available; commitments come from notes, emails and the contract only |
| A transcript `source` is `pasted` | Degrades. Cite it as pasted, with its date |
| `commitments_in_response` absent as a field | Required for an rfp-responder payload. Blocks: the response's commitments cannot be checked against the contract |
| `commitments_in_response` present and empty | Degrades. Say the response made no commitments the producer extracted |
| `response_state` is `draft` | Degrades. Say the commitments are from the drafted response; the version a person submitted may differ |
| `deal_risk_flags` absent | Optional |
| `open_questions` or `mandatory_unresolved` not empty | Degrades. Carry each into the brief's red flags with its owner or status; a commitment resting on an unresolved mandatory requirement is not confirmed |
| A `library` commitment with `library_entry` null or without `approved_by` | Degrades. Say the answer came from an unapproved library entry |
| `opportunity_mapping` null | Degrades. Ask which opportunity the RFP belongs to, as for a null `opportunity_id`. The answer is recorded on the consumer's own output, never written back here |
| `confidence_counts.low` or `not_assessed` above zero | Degrades. Repeat the counts beside the commitments |
| The same note text appears on many opportunities | Degrades. Label it "same text on N" and do not cite it as this deal's commitment |
