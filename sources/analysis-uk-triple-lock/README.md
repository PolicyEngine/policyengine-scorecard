# The government's adjusted Triple Lock vs the triple lock

The [dashboard](https://policyengine.org/uk/triple-lock) first appeared on policyengine.org
on 16 October 2026. Budget 2026 announced the adjustment on 28 October. Earlier releases
called it the Burnham plan. The record keeps the original estimate keys.

## The 30 October 2026 release

The 298 current estimates come from the [dashboard results file](https://github.com/PolicyEngine/uk-triple-lock/blob/ae18498d31d9ca4538a0a5b7eb6c9fbf967d651d/dashboard/public/data/results.json)
at `ae18498d31d9ca4538a0a5b7eb6c9fbf967d651d`. Its SHA-256 is
`22c572480c57e6fe69e5f09aa89c95c83594f7ccd077fbf1ad54466b57fa7b1c`.
The file was generated at `2026-10-30T20:36:35+00:00` with policyengine.py 6.11.1,
policyengine-uk 2.151.0, policyengine-core 3.33.3 and **Microcosm UK a6299504**
(`microcosm_uk_2024_25@a6299504`). All PolicyEngine figures below use that release, including the Great Britain subtotals.

From April 2030 the basic and new State Pension rise by at least the higher of CPI and
2.5%, with any further increase needed to maintain their 2029-30 ratio to earnings.
The comparison is with the triple lock, which pays the highest of CPI, earnings growth
and 2.5%.

The forecasting model failed its pre-set test on past OBR forecasts, so the dashboard
publishes scenarios without probability weights and no expected value. The results file
explains the decision. The release drops 21 quantities recorded earlier, comprising the
nine annual expected gross and nine expected net savings for 2031-32 to 2039-40, the
two extremes across reweightings and the expected share of households losing income.
None has a replacement.

### UK savings in cash terms on Microcosm UK a6299504

| Scenario | 2034-35 gross | 2034-35 net | 2039-40 gross | 2039-40 net |
| --- | ---: | ---: | ---: | ---: |
| OBR central path | £0.37bn | £0.25bn | £0.48bn | £0.33bn |
| OBR long-term triple lock path | £3.12bn | £2.13bn | £10.87bn | £7.34bn |
| Earnings growth +0.5 percentage points | £4.44bn | £3.05bn | £11.92bn | £8.07bn |
| Earnings growth −0.5 percentage points | £3.14bn | £2.16bn | £11.40bn | £7.79bn |

The central path takes published inputs for April 2027, the OBR October 2026 outlook
for the April 2028 to 2031 rises and the March 2026 long-term determinants thereafter.
The second path uses the OBR's long-term triple lock uprating from April 2032 while
the adjusted rule keeps its central path rises. The earnings scenarios shift annual
earnings growth from 2031. Each mean describes its own set of 160 full runs.

The table shows savings as positive. The record stores gross savings as negative
spending changes and net savings as positive Exchequer gains, both in pounds.

### Central path on Microcosm UK a6299504

The central path follows the OBR forecast. The two rules give the same rises through April
2031, so the saving is zero until 2032-33.

| UK saving, £bn | Gross | Net |
| --- | ---: | ---: |
| 2032-33 | 0.328 | 0.228 |
| 2033-34 | 0.347 | 0.237 |
| 2034-35 | 0.367 | 0.254 |
| 2035-36 | 0.388 | 0.267 |
| 2036-37 | 0.410 | 0.273 |
| 2037-38 | 0.432 | 0.296 |
| 2038-39 | 0.455 | 0.313 |
| 2039-40 | 0.478 | 0.327 |

| Current estimates | Count | Years or scope |
| --- | ---: | --- |
| Gross and net UK savings, central path | 26 | 2027-28 to 2039-40, including zeros |
| Other headline scenarios | 12 | Long-term and two earnings scenarios in 2034-35 and 2039-40 |
| Great Britain gross saving | 1 | Central path in 2039-40, shown beside DWP |
| Annual rises, central path | 26 | Both rules, April 2027 to April 2039 |
| Changes in tax and benefit spending | 12 | Six components in 2034-35 and 2039-40 |
| Households better or worse off | 8 | Shares, and mean gains and losses above £1 a year |
| Pensioner poverty after housing costs | 8 | Both rules, absolute and relative, stored as fractions |
| Household net income by group | 136 | £ per household and percentage of baseline group income for 34 groups |
| Rises in the historical replays | 41 | The adjusted rule from each replay's start to April 2026 |
| Savings in the historical replays | 16 | Gross and net in 2025-26 and 2026-27 |
| Pension level in the historical replays | 4 | Level after April 2026 as a percentage of the triple-lock level |
| Baseline model coverage | 8 | Great Britain spending and caseloads in 2026-27 |

The distribution tab groups households by income decile, household type, age of head, tenure
or region. Income losses are negative changes in the record.

The record leaves out three things that the page also shows:

- **The three individual simulated paths** in the path selector (`random`, `monthly_p50` and
  `monthly_p90` in the file). Each is one draw from PolicyEngine's own simulation, so no
  other producer can estimate it. A pin would also let an external figure be matched to
  whichever draw sits closest.
- **Past rises under the triple lock**, which are recorded facts.
- **Weekly pension rates and historical index levels.** The scorecard has no metric for a
  statutory weekly rate; `average_weekly_benefit` measures receipts.

### Historical replays on Microcosm UK a6299504

| April start dates with identical paths | 2025-26 gross / net (£bn) | 2026-27 gross / net (£bn) | 2026-27 pension as % of triple lock |
| --- | ---: | ---: | ---: |
| 2012–2015 | 6.348 / 4.580 | 7.850 / 5.628 | 93.793% |
| 2016–2018 | 5.025 / 3.622 | 6.466 / 4.631 | 94.887% |
| 2019–2021 | 4.127 / 2.976 | 5.526 / 3.957 | 95.630% |
| 2022–2023 | 4.127 / 2.976 | 5.283 / 3.781 | 95.822% |

The April 2017 headline is the second group. Starts in 2024–26 pay the same under
both rules and have no fiscal run. The replay cards use the last two model years.
The April 2022 earnings suspension applies to both rules.

## External claims and outstanding differences

The record has 64 claims, 36 from publications the October search opened and 28 from the
December search. There are 11 comparisons, 50 contextual pairings and three without a
matching metric or window. The gap is the PolicyEngine figure divided by the external figure
in the same orientation, less one.

- **DWP** estimates £15bn of direct Great Britain savings in 2039-40. On Microcosm UK
  a6299504 the central path saves £0.465bn in Great Britain, a gap of −96.90%.
  [HL4280](https://questions-statements-api.parliament.uk/api/writtenquestions/questions/1950232)
  identifies Spring 2026 OBR inputs allowing for historical volatility.
  [HL3774](https://questions-statements-api.parliament.uk/api/writtenquestions/questions/1944151?expandMember=true)
  rules out single-year assumptions. The gap is unexplained. DWP publishes neither
  its yearly uprating path nor its 2039-40 pension bill.
  [Issue #13](https://github.com/PolicyEngine/uk-triple-lock/issues/13) is pending and
  blocks promotion. The issue was last updated on 1 October, before the current release.
  Its central (£0.66bn) and expected (£8.4bn) savings come from earlier runs and no longer
  apply. The current release gives £0.465bn for Great Britain on the central path and
  publishes no expected value. Table 2 uses 2025-26 prices. Chart 1 covers
  relative poverty in Great Britain and sits beside the UK relative levels.
- **HM Treasury** cites DWP in Budget paragraph 1.29, footnote 61. Its £15bn is a
  restatement. Neither the policy costings nor Table 6.1 gives a separate score.
- **OBR** reports 2.5% increases under both rules in both 2030-31 and 2031-32 and no
  effect on forecast costs. The dashboard agrees. The guarantee for April 2032 is
  2.6% in Table A.3 and 2.7% in the model, which switches to calendar growth. The two
  rules pay different rises on the central path only in that year, so the whole central
  saving comes from it. The historical average for 1990–2025 has no matching window. The
  release publishes no expected premium over earnings to set beside the OBR's 0.56 and
  0.6 points.
- **Centre for British Progress** reports simulation means in its post and calculator.
  Each is paired with the central path in its own year. The dashboard omits the
  corresponding expectation. CBP deducts income tax alone from gross savings.
- **IFS** gives an expectation and a range without specifying a price base.
  Its historical replay starts from 2010–11 and compares with actual spending, which
  includes the 2011 RPI rise.
- **Resolution Foundation** estimates £24bn in cash if the 2030s repeat the decade
  after 2016. Its pension ends 8.3% lower. It finds no saving if the 2030s repeat
  the 1990s or 2000s. The Microcosm UK a6299504 central path
  differs only in the April 2032 rise, leaving a 0.195% pension gap and a £0.478bn
  UK saving in 2039-40. This explains the −98.01% difference. Its reconstruction of
  the government figure, earnings-link examples and 5.9% historical reduction
  (against 6.2% in the replay) are contextual. The scorecard has no metric for a
  percentage change in the pension rate yet. The Foundation's June 2026 report puts net spending
  £6.5bn a year lower now had a "smoothed" triple lock, a rule of the same design, applied since 2012.
  The April 2012 replay gives £5.63bn for 2026-27, a gap of −13.4%.
- **AJ Bell** estimates that the full new State Pension would be about £600 a year lower today, and
  the full basic State Pension about £490 lower, had the rule applied since 2011
  ([MoneyWeek](https://moneyweek.com/personal-finance/state-pensions/state-pension-triple-lock-unsustainable-changing-mechanism-overdue),
  2 October 2026). These figures are not among the 64 claims. AJ Bell's page could be read only
  through a web tool, so no copy could be saved and checked, and the scorecard has no metric for a
  change in the statutory pension rate. The April 2012 replay implies about £779 and £597 a year,
  30% and 22% more. The difference is unexplained.
- **Intergenerational Foundation** reports medians and middle 80% intervals across
  20,000 simulated paths per volatility setting. Its Table 1 uses 2025-26 prices.
  Its 2035-36 and 2039-40 figures sit beside the same-year central cash scenarios.

## Search history

The 21 October 2026 backfill covered every listed UK producer. It opened the
Resolution Foundation's June 2026 report but missed the report's £6.5bn figure, and the
December search repeated the miss. The figure was added on 22 December 2026 under the
October search. The primary hashes are in `manifest.jsonl`. The original search is
preserved with its original results pin. The 24 estimates that were rerun retain their
Enhanced FRS 1.58.0 values only as superseded estimates, dated 30 October.

On 19 December 2026 the re-harvest checked all 20 UK entries against the 30 October
results on Microcosm UK a6299504. It added 274 estimates and staged 28 new claims.
Nine came from the [October outlook](https://obr.uk/efo/economic-and-fiscal-outlook-october-2026/),
one from the [Budget](https://www.gov.uk/government/publications/budget-2026-document/budget-2026-html)
and 18 from the [November briefing](https://if.org.uk/wp-content/uploads/2026/11/IF-policy-briefing-final.pdf).
No new claim exceeded 25%. The two larger gaps above concern October claims.
The search log records the sources checked, earlier findings, access limits and exclusions.
