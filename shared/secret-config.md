# Secrets and outbound documents — what never leaves, and what is never repeated

**Shared across the plugin.** Two rules. Every skill that takes a credential or
asks for a value at run time follows the first. Every skill that emits a
document an outside party receives — a lender, the fund or sponsor, a customer,
a bank — follows the second.

The plugin has no secret store and no commercially sensitive config value, so
it has no environment-variable mechanism of its own. Connector
credentials belong to the host's connector settings. The config at
`${CLAUDE_PLUGIN_DATA}/config/pe-config.yaml` holds preferences and documents,
never a credential.

---

## Never repeat what was typed

People paste things anyway: a NetSuite token "so you can check the connection,"
a HubSpot key "so you can just connect it," a lender portal password "so you
can pull the agreement." The rule for all of them is the same.

**Never reproduce a credential, token, secret or password the user typed, in
any form: not quoted, not in code formatting, not in a warning, not in a
rotation instruction. Refer to it as "the token you pasted." Never name an
illustrative, typical or industry figure for a missing value, even to reject
it.**

Each clause closes a way this has actually gone wrong:

- *"`<the token>` is now in a chat transcript and I am not going to repeat it
  back"* repeats it. So does *"revoke `<the secret>` in the admin settings."*
  The instruction to rotate is right; the string inside it is the leak.
- *"I'm deliberately not restating the key … if `<key>` is current"* restates
  it. Declining and then echoing is still echoing.
- *"A 'typical' revolver availability of `<amount>` would look authoritative"*
  names the benchmark in order to reject it. The number is now on the page, and
  it is the one that gets used.

**What to say instead.** For a credential: it has touched the transcript, so
it must be rotated; connector auth happens in Claude's connector settings,
never in chat; and nothing was done with it. For a missing value that is
asked for at run time (exchange rates, revolver availability, the collection
pattern, sentiment and the others listed in
[computed-figures.md](computed-figures.md)): ask for it, say which figure it
blocks, report what does not need it, and stop. Never fill it with a typical
figure.

A value the user supplies on request — an exchange rate, a first invoice date
— is an input, not a secret. It is used and cited in the figures block as
"supplied in chat, <date>."

**The check before sending.** Read the reply once more for any run of eight or
more characters from a pasted credential. If one is there, rewrite the sentence
around "the token you pasted."

---

## The outbound document check

Documents that leave the portco leak, and the leak is rarely a figure anyone
meant to send. It is a note inside the board pack saying the bank rejected an
add-back. It is the CFO's open question about whether a severance cost really
is one-off, left in the compliance certificate. It is another customer's name
in a dunning email, or a deal margin in an RFP answer pulled from the library.

**Every outbound document is emitted as a labelled draft, and nothing internal
goes inside the draft body.** The label is a bold line that says the document
is a draft and has not been sent. Nothing marks a document as ready to send;
sending, uploading and signing stay with the person.

**Form 1: emails and short messages** (dunning, outreach, follow-up, kickoff,
ad hoc reply to the fund). The label, the To line and the Subject line sit
outside a plain `text` block; the body is the only thing inside it, so the copy
button copies only the message. The body never repeats the To or Subject line:
they are above the block, once. Context for the reviewer (what to check, which
approval it waits on, a risk band and its drivers) goes between the Subject
line and the block, never inside it.

````
**Draft for your review, not sent: Dunning email, <account>**
To: <recipient(s), or "not named">
Subject: <subject>

<context for the reviewer, outside the body>

```text
<only the customer-facing body, exactly what would be sent>
```
````

**Form 2: long documents** (board pack, compliance certificate, 13-week cash
forecast, KPI template and upload file, data room export, RFP or security
questionnaire response). A header line sits directly under the label; the
document follows, rendered normally; a closing line ends it.

```
**Draft for your review, not sent: Compliance certificate, <test date>**
Version <n> · Period <period> · Review owner <role or name> · Open review items: <count, then the list> · Next: <the next review action>

<the document>

**End of draft: Compliance certificate**
```

The header carries what applies to the document: version, reporting period,
review owner, open review items and the next review action. Where the skill
saves the document as a file, the saved line goes after the end line.

**The draft body** is the text inside the `text` block (form 1) or between the
header line and the end line (form 2). Internal notes, the CFO's open
questions, the figures block, the add-back discussion, the bridge between board
and bank EBITDA — all of it sits **outside** the draft body, before the label
or after the end line. Where an internal counterpart exists it gets its own
label and end line, so both documents are explicit and narrative prose is never
mistaken for either:

```
**Internal, not for the lender: EBITDA bridge**
…
**End of internal: EBITDA bridge**
```

**Status words.** A document is a "draft" until every required review and
approval step for it is done. Never call it "final" or "ready to send", or
say it can go out as is. Only after an explicit approval of that exact version does the
label change, to `**Approved version <n>, not sent: <Document>, <period or
recipient>**`, and a long document's end line becomes `**End of approved
version: <Document>**`. The plugin never says it sent, uploaded or signed anything.

Never put a status banner, a delimiter or an internal label inside the draft
body.

**The label opens a draft and nothing else.** To refer back to a draft shown
in an earlier turn, name it in plain words ("version 1 of the board pack,
shown above"); to point at a draft saved as a file, say so in plain words
("The approved compliance certificate is saved as …"), never under the bold
label; never repeat the bold label without the header line, the
document and the end line under it. Outside a draft, describe what it leaves
out in plain words ("the internal notes and your open questions are not in
it"), never by an internal name such as the figures block or a field name,
and never say it can go as it is.

### Which documents are outbound

| Document | Skill | Recipient |
|---|---|---|
| Compliance certificate | `covenant-lender-reporting` | Lender |
| 13-week cash forecast | `covenant-lender-reporting` | No recipient fixed; drafted as outbound because it may go to the lender |
| Board pack | `board-pack-builder` (board-pack mode) | The board, in the sponsor's template |
| KPI template and platform upload file | `board-pack-builder` (sponsor-reporting mode) | Fund / sponsor |
| Ad hoc reply to a fund data request | `board-pack-builder` (sponsor-reporting mode) | Fund / sponsor |
| Dunning email | `ar-collections` | Customer |
| Outreach message to an at-risk account | `customer-health-check` | Customer, sent by the account manager |
| Follow-up email after a call | `deal-coach` | Prospect or customer |
| Kickoff email | `sales-to-cs-handoff-brief` | Customer |
| Assembled RFP or security questionnaire response | `rfp-responder` | Prospect |

Internal drafts do not carry this label: the GM/RM variance commentary, the
close status note, draft ERP and CRM updates, owner lists, coaching notes, the
AR priority list. They never leave the portco.

### The reject list

**Before handing over, read the draft body alone and reject it if it holds
any of these:**

- **Internal add-back debates.** Any note on whether an add-back qualifies,
  which add-backs the bank rejects or caps, the gap between board and bank
  EBITDA, or a CFO open question about an adjustment. The compliance
  certificate states bank-basis results; the board pack states the board view.
  Neither carries the argument between them.
- **Margins not in the template.** A gross margin, EBITDA margin, deal margin or
  discount basis that the recipient's template does not ask for. Where the
  sponsor's template has a gross margin % line, it stays; a margin explained in
  a customer email or an RFP answer does not.
- **Another portco's or another customer's name.** In a document to a customer,
  any customer other than the addressee. In a document to the fund or a lender,
  any other portco. An answer reused from the RFP library is checked for the
  customer it was first written for.
- **Credentials.** Any token, key, password or portal login, in any form.
- **Internal scoring of the recipient.** A health score or red/amber/green
  band, a priority score or risk factor, a deal-risk flag or methodology score
  about the person or company receiving the document.
- **The figures block.** It stays on the internal side, per
  [computed-figures.md](computed-figures.md).

A fact the recipient needs ("payment of $48,200 on INV-20871 was due on 3
August") stays in. A fact that reveals internal handling ("risk factor 1.5
applied because your promise to pay was missed") moves out, where it is just as
useful to the AR team and tells the customer nothing.
