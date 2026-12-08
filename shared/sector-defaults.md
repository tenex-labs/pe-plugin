# Sector defaults (plugin layer): DRAFT STARTER SET

**Status: a draft.** Sector defaults are owned by the plugin, and this file
is a starter set. It holds only the KPIs the skills themselves
name, so no skill invents a KPI set. Every skill
that reads it says the defaults are a draft starter set. A fund-layer or
portco-layer value in the config always overrides a value here.

`onboard-portco` loads this file as the sector-defaults layer (its
step 1), after the fund's setup file. The config records which sector applies
(`sector_defaults.sector`) and copies the values below into
`sector_defaults`.

## Sector: software (SaaS)

The starter set covers software.

**Standard KPIs** (board-pack-builder, from its calculations):
- Revenue growth % (YoY, vs. budget)
- Gross margin %
- EBITDA margin %
- Cash conversion = (EBITDA − capex) ÷ EBITDA
- SaaS additions (`saas_kpis`): ARR, NRR, GRR

## Any other sector

None is defined. A portco in another sector has no sector-defaults layer:
every value comes from the fund layer or the CFO, and the skill that needs a
missing value asks for it (onboarding step 6).
