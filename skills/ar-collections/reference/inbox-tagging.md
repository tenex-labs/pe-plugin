# Reading and tagging the collections inbox

Load at Step 5.

---

## Which inbox is read

| `portco.inbox_read` | What is read |
|---|---|
| `false` (the default) | The scheduled collections inbox export, from `portco.export_folders.collections_inbox`, led with its "as of" date |
| `true` | The collections inbox directly, through Microsoft 365, read-only |
| absent | Treated as off; the export is read, and the run says inbox-read is not set |

Microsoft Defender can block inbox agents, so direct reading is turned on at
onboarding only where the portco's IT allows. This skill never turns it on,
and never reads a mailbox because someone asks in chat. No other skill reads
a mailbox.

---

## The four tags

| Tag | A reply that |
|---|---|
| promise to pay | commits to paying an invoice, with a date or amount where it gives one |
| dispute | contests an invoice, an amount or the service behind it |
| contact change | names a new billing contact, address or email |
| remittance | says a payment was made, with remittance detail where it gives one |

A reply can carry more than one tag (a remittance for one invoice and a
dispute on another). Each tag is tied to the invoice the reply names.

A reply that is none of the four (an out-of-office, a "thanks," a newsletter)
is listed as untagged with the reason. There is no fifth tag; listing it
keeps tagged plus untagged equal to replies read.

---

## Templates: same text on N

Text found verbatim across unlike senders is a template. "We are processing
your invoice," sent by forty different customers' AP systems, is **same text
on 40**. It is shown with its count and never tagged as a promise to pay for
any one account.

---

## Per inbox text, not a data join

Every tag is a claim in an email. It becomes a fact about the account only
when a record carries it.

- **A promise to pay** is recorded with its date and amount. It is missed when
  the date passes and the ERP shows no payment against the invoice. Until
  then it is open.
- **A remittance** does not close an invoice. The invoice stays open until the
  ERP records the payment; the reply is shown beside it.
- **A contact change** becomes a draft ERP update, never a write.
- **A reply tied to an account only by its wording** (no invoice number, a
  sender not on the account) says "per inbox text, not a data join."

---

## Window

When the inbox export is older than the aging, the replies in between are not
tagged. State the dates and the exactly two choices from Step 2. An account
with no replies in a window the export does not cover has no searchable
replies; it does not have "no disputes."
