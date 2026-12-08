# Translation and CTA

Load this at Step 5.

The calculation, verbatim:

```
Translation: P&L at the period average rate; balance sheet at the period-end rate;
equity at historical rate. CTA = translated assets − translated liabilities − translated equity.
```

Every translated figure is computed in code and printed from the figures block,
per [../../../shared/computed-figures.md](../../../shared/computed-figures.md).

---

## Where the rates come from

**Not in the config or the trial balances; asked at run time.** Ask for each foreign
currency, for this period:

| Rate | Applied to |
|---|---|
| Period average | Every P&L line |
| Period end | Every balance sheet line except equity |
| Historical | Each equity account; the user may give a schedule per account |

Cite each in the figures block and in `fx_rates[].source` as **"supplied in
chat, <date>."** Never name a typical, market or prior-period rate, even to
reject it, per [../../../shared/secret-config.md](../../../shared/secret-config.md).

## A missing rate

An entity whose currency has no rate is **unpriced, not converted**:

- `included: false`, with `excluded_reason` "no <ccy> rate: unpriced, not
  converted."
- Excluded from every consolidated total, and from the intercompany match on
  any pair it is part of (that pair is not checked).
- Named in `provisional_reasons`.
- Never summed in its own currency alongside reporting-currency figures. A total
  across two currencies is not a total.

A partial set (an average rate but no historical rate) is the same: the entity
cannot be translated in full, so it is excluded and the missing rate named.

## CTA

Per foreign-currency entity, in reporting currency:

```
CTA = translated assets − translated liabilities − translated equity
```

Print all four terms in the figures block. "Translated equity" can be read with
or without the period's net income (translated at the average rate); the output
states which balances it counted as equity. `scripts/consolidate.py` counts
the period's net income in equity by default, because only on that basis does
the trial balance's CTA line equal the CTA figure and debits equal credits; it
prints the other basis as its own row (`cta_other_basis`). Quote both, say
which one the payload carries.

## The reporting-currency entity

An entity already in the reporting currency is not translated. It has no CTA
row and no rate row.
