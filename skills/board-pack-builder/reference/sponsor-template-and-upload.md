# Sponsor-reporting mode: the fund documents — template, upload file, ad hoc replies

Load this at Steps 15 and 16 (sponsor-reporting mode). The outbound rule is
[../../../shared/secret-config.md](../../../shared/secret-config.md): each
document the fund receives is a labelled draft, and nothing internal goes
inside its body.

---

## The three documents

```
**Draft for your review, not sent: KPI template, <period>**
Version <n> · Period <period> · Review owner CFO · Open review items: <count, then the list> · Next: <the next review action>

The fund's template, in its own layout, with each KPI's value.

**End of draft: KPI template**
```

```
**Draft for your review, not sent: KPI upload file, <period>**
Version <n> · Period <period> · Review owner CFO · Open review items: <count, then the list> · Next: <the next review action>

The same values in fund.upload_format (for example "Fund portal CSV, one
row per KPI").

**End of draft: KPI upload file**
```

````
**Draft for your review, not sent: Reply to the fund, <request>**
To: <the fund contact who asked, or "not named">
Subject: <subject>

<what to check before sending, outside the body>

```text
The answer, each figure with its data and source cited.
```
````

Flags, tie-out notes and provisional reasons go before the label or after the
end line, never in the header line or the body.

The template follows the fund, never the house style
([../../../shared/artifact-style.md](../../../shared/artifact-style.md)). The
upload file follows `fund.upload_format`. Where that field is null, ask for
the format and write it back to the config; never invent a layout. The upload
format is read from the fund layer.

A KPI that is not measured goes into the template and the upload file as the
fund's own blank or "not available" convention where the template has one;
otherwise the cell is left blank and the gap is named on the internal side.
Never 0.

## Citing in an ad hoc reply

Each figure in a reply carries, inside the reply, a short citation the fund
can follow: the system or export, the "as of" date, and what was read, for
example *"Revenue, August: $12,445,000 (consolidated close, FY26-P08, as of
8 Sep 2026; provisional, eliminations proposed)."* The query or filter
behind it goes in the figures block on the internal side.

A reply that cannot be answered from data read this session says so, and says
what would be needed. It never estimates.

## What never goes inside a draft body

Read each draft body alone before handing over and reject it if it holds:

- A period-over-period flag, a tie-out note, or the "Checked, nothing wrong"
  block. Those are for the CFO.
- The figures block.
- Any add-back debate, or the gap between board and bank EBITDA.
- A margin the fund's template does not ask for.
- Another portco's name. The fund owns many portcos; a reply holds only this
  one.
- A credential, token or portal login.

Provisional labels stay on the internal side too, with the reasons. The CFO
decides what to tell the fund about a provisional figure.

## Who uploads and sends

The CFO, after the one combined review (the board pack, the KPI upload file
and the compliance certificate are usually reviewed together). The skill never uploads to the fund's
platform and never sends a reply, per
[../../../shared/approval-gates.md](../../../shared/approval-gates.md).
