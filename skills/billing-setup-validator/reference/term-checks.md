# The nine terms and the checks on them

Load at Steps 4–8. Every check below is the plugin's rule, computed in code and
printed into the figures block, per
[../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## The formulas (as written)

| Check | Formula |
|---|---|
| Field match per term | exact for text and dates; amounts match within $1 |
| Contract value check | price × quantity × term months ÷ billing period = total contract value on the quote |
| Tax check | only when the deal claims an exemption: certificate found; expiry date ≥ first invoice date; certificate state = bill-to state. A taxable deal needs no certificate |
| Exception count and $ at risk | $ at risk = the signed contract's own value on any mismatched line, never the quote's total |

---

## The nine terms

| Term | Field | Kind of match | Compared to |
|---|---|---|---|
| Bill-to entity | `bill_to_entity` | Text, exact | CRM account or quote bill-to |
| Address | `bill_to_address` `{lines, state, country}` | Text, exact | CRM or quote billing address. `state` is the one the tax check uses |
| Price | `price` `{amount, currency, per}` | Amount, within $1 (one unit of a non-USD contract currency); currency code exact | Quote line price |
| Quantity | `quantity` | Exact | Quote line quantity |
| Term | `term_months` | Exact | Opportunity or quote term |
| Billing frequency | `billing_frequency` | Text, exact | Opportunity or quote field |
| Payment terms | `payment_terms` (verbatim, e.g. "Net 45") | Text, exact | Opportunity or quote field |
| PO requirement | `po_required` | Exact | Opportunity or quote field |
| Tax status | `tax_status` `{exempt, certificate}` | Exact | CRM tax field; then the Avalara check |

Which CRM field holds each term differs by portco and by CRM. Name the field
read for each comparison in the figures block. A term with no CRM or quote
counterpart is **not checked**, never matched. A field that exists but is
blank (an empty `bill_to_address`) is no counterpart: the term is not checked,
with the blank field named, never a `field_mismatch` and never an exception. A
filled sub-field (`bill_to_state`) is still used by the tax check.

**Terms held in another document.** An order form that incorporates an MSA
or general terms by reference ("payment terms per the MSA") points to
where the term lives. Read that document and cite it beside the term. Until
it is read, the term is *not checked: held in <document>, not read*, never
filled from the CRM.

**Partial first period.** The contract value formula has no proration rule.
A first period shorter than a full billing period is *partial first period:
not checked until a proration rule is given*. Never prorate on an
assumed day count.

**Exact means exact.** "Net 45" and "Net 30" differ; so do "Net 45" and
"net 45 days." The skill shows both values verbatim and does not normalize
them silently. Whether some differences (case, abbreviations) should count as
a match is not set; the skill treats them as different.

---

## The contract value check

price × quantity × term months ÷ billing period, compared to the quote's total
contract value, within $1. Billing period is read as the months the price
covers, from `price.per`: per year is 12, per quarter 3, per month 1. That is
how the approved-billing-setup contract's worked example reads it. "Billing
period" has no further definition; where `per` does not say, ask, and
an unattended run marks the check not checked.

---

## The tax check

Three tests, each its own exception of kind `tax`:

1. **Missing**: no certificate found in Avalara for the customer. Cite the
   query. Search may under-report; say "not found by search" when the
   certificate list was not enumerated.
2. **Expired before first invoice**: certificate expiry date is before the
   first invoice date. The first invoice date is asked at run time.
3. **State mismatch**: certificate state differs from `bill_to_address.state`.

Avalara unreachable is **not checked**, not missing. The check applies to
every deal; no rule is set for whether a customer the contract shows as
taxable needs a certificate. Show the contract's tax status beside the result
so the approver sees both.

---

## $ at risk

The contract's own value (price × quantity × term months ÷ billing period, computed from the signed contract in Step 6; never the quote's total contract value) on any mismatched line, each line counted once however many
exceptions it carries. A tax exception is on the contract line it concerns.
What a "line" is on a multi-line contract is not set; the run reads the deal as one contract line, $ at risk is that
line's contract value counted once, and the report states this reading.

---

## Worked example

Customer A School District, opportunity "Customer A - Core Platform -
FY27." Contract: 50 seats at $2,400 per seat per year, 36 months, annual
billing, Net 45, PO required, tax-exempt with certificate MN-EX-55821 (MN,
expires 30 June 2027). Bill-to state MN. Quote: total contract value
$360,000, payment terms Net 30, PO not required. First invoice date 15
October 2026, supplied in chat.

| Check | Result |
|---|---|
| Payment terms | Contract "Net 45", CRM "Net 30" — exception, `field_mismatch` |
| PO requirement | Contract true, CRM false — exception, `field_mismatch` |
| Price | $2,400 both, difference $0 — match |
| Contract value | 2,400 × 50 × 36 ÷ 12 = 360,000 = quote $360,000 — match |
| Tax: present | MN-EX-55821 found — pass |
| Tax: expiry | 2027-06-30 ≥ 2026-10-15 — pass |
| Tax: state | MN = MN — pass |

Exception count **2**. Both exceptions are on the one contract line, so $ at
risk is that line's contract value, **$360,000**, counted once. The matched
terms go in the "Checked, nothing wrong" block.
