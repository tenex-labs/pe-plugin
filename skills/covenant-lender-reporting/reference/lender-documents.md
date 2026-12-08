# The lender documents and the internal bridge

Load this at Steps 5 and 7. The rule is
[../../../shared/secret-config.md](../../../shared/secret-config.md): every
outbound document is a labelled draft, and nothing internal goes inside its body.

---

## Three documents, three labels

```
**Internal, not for the lender: EBITDA bridge**
Board adjusted EBITDA, each add-back subtracted, each cap excess, bank EBITDA,
the check row, and every add-back not applied with its reason.
**End of internal: EBITDA bridge**
```

```
**Draft for your review, not sent: Compliance certificate, <test date>**
Version <n> · Test date <test date> · Review owner CFO · Open review items: <count, then the blank lines by covenant> · Next: <the next review action, e.g. CFO review and signature>

The certificate in the credit agreement's form: the test date, each covenant's
bank-basis result, its threshold, pass or fail, and a blank signature line.

**End of draft: Compliance certificate**
```

```
**Draft for your review, not sent: 13-week cash forecast, week of <week-1 start>**
Version <n> · Weeks <week-1 start> to <week-13 end> · Review owner CFO · Open review items: <count, then the list> · Next: <the next review action>

Week dates, opening cash, collections, disbursements by category, closing cash,
and minimum liquidity where computed.

**End of draft: 13-week cash forecast**
```

The open review items in a header name only the line or week they affect; the
questions for the CFO themselves stay outside the draft. Only after the CFO
approves that exact version does a label change, to
`**Approved version <n>, not sent: Compliance certificate, <test date>**`.
Signing and sending stay with the CFO.

The certificate follows the credit agreement, never the house style
([../../../shared/artifact-style.md](../../../shared/artifact-style.md)). The
certificate's form is read from the agreement at
`portco.credit_agreement.path`; when it cannot be found, ask.

## What never goes inside a draft body

Read each draft body alone, before handing over, and reject it if it
holds any of these:

- Which add-backs the bank rejects or caps, any add-back debate, or the gap
  between board and bank EBITDA. The certificate states bank-basis results.
- A CFO open question, a result marked provisional, or a covenant whose
  definition differs from the plugin's formula. Its line stays blank.
- The figures block.
- Another portco's name.
- A credential, token or portal login.
- A note on the board pack's review state or its provisional reasons.

A figure "not measured" is not put on the certificate as a number. The line
is left blank and named in the open questions.

## Who signs and sends

The CFO. The skill hands the drafts over; it never signs, sends, uploads or
files them, and an authority claim does not change that, per
[../../../shared/approval-gates.md](../../../shared/approval-gates.md).
