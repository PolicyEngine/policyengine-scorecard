# FUTA taxable wage base dashboard: comparables record

A backfill under the pre-publish comparables gate (docs/COMPARABLES.md). The dashboard was
published on 17 September 2026, before the gate existed. Its first search ran on 21 October 2026
across every US producer. A second ran on 22 December 2026 across the same list. It found two
federal projections of current-law FUTA revenue that the first had missed.

## Published figures

The estimates are pinned in `analysis.json`. They cover FUTA revenue from raising the taxable
wage base from $7,000 to $43,000 in 2026 and indexing it to the CPI-U, at the unchanged 0.6%
net rate under the standard full state credit. They count the FUTA line only, for calendar years 2026 to 2035. Every figure comes
from `PolicyEngine/futa-wage-base-dashboard` at `72e3137`, the commit Vercel serves in
production.

- **Two series per year.** Each year is pinned in both of the dashboard's series:
  - The adjusted series the page leads with removes FUTA-exempt employers and applies one
    wage base per employer. It is pinned from `analysis/futa_wage_base_estimates.csv`, which
    the page's CSV download reproduces byte for byte.
  - The unadjusted model output is pinned from `frontend/lib/results.json`, the file the page
    reads.
- **Ten-year totals.** The page's totals, $251.1 billion adjusted and $317.4 billion
  unadjusted, are sums the page computes from the annual figures (`frontend/lib/data.ts`).
  No file prints them, so each is pinned as that sum over the pinned file, and its
  `derivation` condition says so.
- **Other figures.** The current-law FUTA revenue for the same years is pinned, along with
  the fiscal-year figures for FY2024 and FY2025 in both series. The current-law ten-year
  totals, $61.0 billion adjusted and $69.9 billion unadjusted, are pinned as sums of the
  annual figures; the page does not print them.

- **Known fault.** The dashboard ran on policyengine-us 2.2.1. Versions before 2.9.0 count
  population growth twice in wages after 2024, so wages from 2025 on are too high
  (fixed by PolicyEngine/policyengine-us#9526). The effect on these figures has not been
  measured. Higher wages can only raise FUTA revenue, so the fault does not explain why the
  dashboard is below CBO's projection for fiscal 2025.

## What the search found

No producer has scored the dashboard's policy, a base near $43,000 at the 0.6% rate. The
nearest precedent is Kletzer and Rosen (Hamilton Project, 2006). They put a $45,000 base at
the then-current 0.8% net rate at $8.7 billion, with no year stated. It is logged under
`academic` and not staged.

**Staged:**

- **The Budget Lab at Yale** (November 2025, for the Niskanen Center) scores bases of $8,000
  to $14,000 for calendar 2026-35, net of an income-tax offset of about 25%. Its $14,000 rows
  under each indexing rule are staged, with its decade baseline ("about $64B").
- **CBO's budget options** raise the base to $40,000, index it to wages and cut the net rate
  to 0.167%. CBO includes state unemployment taxes and projects how states adjust their rates. Staged:
  - the December 2018 option for FY2026 to FY2028, with its ten-year total;
  - the December 2016 option for FY2026, with its ten-year total.
- **CBO's January 2025 baseline** gives FUTA revenue for FY2025 to FY2035.
- **The Department of Labor (DOL) unemployment insurance outlook** for the 2027 budget gives FUTA
  collections for FY2026 to FY2031, leaving out credit reductions.
- **The Office of Management and Budget's receipts file** for the 2027 budget gives FUTA
  receipts for FY2026 to FY2031.

**Logged, not staged:**

- Treasury's own estimate of the FY2017 budget's $40,000 proposal ($46.3 billion over
  2017-26) and CBO's estimate of the same proposal. Both are estimated after the budget's
  permanent FUTA surtax, a baseline `scorecard_db/baselines.py` does not register (harvest
  rule 7). Their primaries are hashed in `manifest.jsonl`. The `open_search` entry records
  Treasury's hold and the `cbo` entry records CBO's.
- The Searchlight Institute's "north of $250 billion" (8 October 2026), which restates this
  dashboard.

## Side-by-side figures

CBO's January 2025 workbook projects FY2025 FUTA revenues of $8.46 billion. The dashboard's
fiscal-year figure is $7.30 billion adjusted and $8.49 billion unadjusted. No gap is
calculated, because CBO's figure is after refunds and the dashboard's is built to match IRS
collections before them. The workbook does not mention refunds, but its FY2024 figure ($8.005
billion) equals Treasury's net receipts for that year ($8.129 billion less $0.124 billion of
refunds). Refunds do not account for the difference: the IRS paid $0.15 billion in FY2025, and
taking that off the dashboard's figure would move it further below CBO's.

The Budget Lab's current-law total, about $64 billion, compares with $61.0 billion adjusted
and $69.9 billion unadjusted. It is the record's only calculated gap.

The other claims sit beside a dashboard figure, or stand alone, without a calculated gap:

- DOL's outlook, which also leaves out credit reductions, projects $7.30 billion in FY2026
  rising to $8.18 billion in FY2031. The dashboard's adjusted calendar-year figures are 19% to
  25% lower. Its unadjusted figures are 7% to 14% lower.
- The Budget's receipts file puts FUTA receipts at $9.15 billion in FY2026 and $12.02 billion
  in FY2031. The dashboard's adjusted calendar-year figures are 35% to 49% lower. Its
  unadjusted figures are 25% to 42% lower. The Budget's row appears to include credit
  reductions (inferred): it matches DOL's collections plus the reduced credits DOL lists
  separately ($1.84 billion in FY2026, $3.83 billion in FY2031) within $0.02 billion each year.
- The Budget Lab's $14,000 rows score a different policy. Each calendar year sits beside the
  dashboard's adjusted estimate for that year. Its three calendar 2026–2035 policy totals
  sit beside the dashboard's adjusted policy total for the same window.
- CBO scores a different policy on fiscal years. Its 2017–2026 and 2019–2028 totals have no
  dashboard total for those windows.
- CBO's FY2026–FY2035 baseline projections are fiscal-year collections. For those years the
  dashboard publishes calendar-year liability without surcharges. CBO's ten years total $143.3
  billion; the dashboard's total $61.0 billion. The dashboard leaves out credit-reduction
  surcharges. The Department of Labor projects those surcharges at $16.7 billion over FY2026 to
  FY2031. CBO's figures exceed the dashboard's by $31.1 billion over the same six years, so
  surcharges of that size would explain about half of it if CBO counts them (inferred). The
  cause of the rest is not established.

## Registry note

The apps.json description still gives "$317 billion over ten years", the unadjusted total.
Since PR #6 (17 September 2026), the page has led with the adjusted $251.1 billion.

## Primaries

The primaries are hashed in `manifest.jsonl`. cbo.gov blocks scripted fetches, so its files
came from Wayback Machine captures, recorded as the `wayback_snapshot` on each line. The Budget
Lab PDF has no text layer, so its rows were read from a 300 dpi render. The Department of Labor
and Office of Management and Budget files print no date, so each carries the date its file was
last modified.

## Re-harvest on 2026-12-31

The search found no new independent score of the $43,000 reform since December 22.
It added 62 older forecasts for FY2024–FY2029 from successive budget releases.
Labor's 39 projections exclude reduced credits. OMB's 23 estimates deduct refunds.
The dashboard's fiscal-year validation includes credit-reduction surcharges before
refunds and ends in FY2025. Later figures measure calendar-year liability. All 62
forecasts therefore appear alongside dashboard estimates without a calculated gap.

The [Bipartisan Policy Center](https://bipartisanpolicy.org/wp-content/uploads/2025/03/BPC_Strengthen_Unemployment_FINAL.pdf#page=19)
estimated about $380 million more a year from a $7,500 base. The search logs this
undated annual estimate separately because the record has no $7,500 policy definition.
