# Free childcare hours and a 75% subsidy: comparables record

A backfill under the pre-publish comparables gate (docs/COMPARABLES.md): the dashboard was
listed on policyengine.org on 3 September 2026, before the gate existed.

- **Published figures** (pinned in `analysis.json`): 21 estimates from
  `PolicyEngine/free-childcare-reform` at `1a832f1` (the commit of the live Vercel deployment,
  29 September 2026), `dashboard/public/data/free_childcare_reform_results.json`, the file the
  dashboard fetches (byte-identical to `data/free_childcare_reform_results.json`). They are the
  static cost and the cost with the central labour supply response of the free-hours leg
  (England), the 75% subsidy leg (UK, and its England share) and both legs together, for
  2027-28 to 2029-30: £1.97bn, £4.84bn and £6.64bn static in 2027-28. The free-hours leg is
  costed from age 1, not 9 months: FRS ages are whole years, so the 9-month floor binds at 1
  (`reforms.py`, which puts the missing cohort at about £0.44bn). The file's own
  provenance block says it was generated on 2 September 2026 from code that included changes
  not yet committed after `5150486`; it has not changed since `ba56ebb`.
- **Not pinned**: net employment entrants (the scorecard has no registered employment-change
  metric), distributional gains, the take-up, Universal Credit scope and fee-base
  sensitivities, and the extended-entitlement take-up variant. No producer published a
  figure comparable to any of them.
- **What the search found** (2026-10-21, every UK producer): no external estimate of either
  leg or of both together. Four near analogues are staged, none compared:
  - CenTax's row "Abolish the threshold for the first 15 Hours to Under-3s": one group the
    free-hours leg also reaches (under-3s of working parents above £100,000), static and net,
    central scenario, 2027-28 to 2029-30, on both of the report's income tests: actual ANI
    (Table 4.3, its primary results, and Table B.1) and today's expected ANI (Table B.2). The
    rows match the free-hours estimates on metric, unit, period and time basis, so each names
    its nearest estimate, and the record says why the two differ.
  - IPPR, Towards a childcare guarantee (September 2022): the only costing found of a 75%
    childcare subsidy (read as a scheme total; 95% for families on means-tested benefits;
    replacing Tax-Free Childcare and the UC element), and universal 15 hours for under-twos
    and for two-year-olds, all on the 2022 system.
  - NEF, The Universal Family Childcare Promise (July 2025): the analysis's own "closest
    published analogue", a replacement of the whole system with 15 hours from 9 months plus
    an earnings cap.
  - CASE and the Early Education and Childcare Coalition (EECC), Reform of Childcare Subsidies
    for Working Parents in England (October 2026): four ways of merging Tax-Free Childcare and
    Universal Credit childcare support into one subsidy for working families. CASE and the EECC
    model current spending on the two schemes in England at £0.73bn, and at £0.84bn to £1.19bn
    under four reforms at current take-up. The report cites official spending of about £1.5bn on the two schemes; its model covers England only and leaves out some older children. CASE chose the options' rates to keep spending close to current levels, so their small extra cost is partly by design. That is £0.11bn to £0.46bn more a year in 2026-27.
    The analysis's 75% subsidy costs £4.04bn in England in 2027-28; it has no work test or cap
    and keeps the Universal Credit element. The search found the report through LSE's release;
    the report could not be opened on 21 October 2026 and was read on 22 December 2026.
- **Not staged, other reforms**: the analysis's other listed comparables (the IFS costing for
  the Sutton Trust, 2021; HM Treasury and OBR on the 2023 expansion; the Women's Budget
  Group, 2017) score reforms the analysis does not make. Each is logged in `search_log.json`.
- **Gaps**: no claim is compared, so none is over the threshold.
- **Not read**: The OBR's site blocked automated reading, so the OBR entry rests on search
  results; IFS web pages were read through a text-only copy.

Primaries were downloaded and hashed on 2026-10-21, and the CASE report on 2026-12-22, outside
the repository; `manifest.jsonl` holds their SHA-256s. The CenTax PDF is the same file as in
`sources/analysis-uk-childcare-100k-threshold/`.
