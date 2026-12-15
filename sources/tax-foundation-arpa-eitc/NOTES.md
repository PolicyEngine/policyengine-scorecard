# Tax Foundation childless EITC notes — 2026-12-15

Source: Andrew Lautz and Garrett Watson, "Restoring the 2021 Earned Income
Tax Credit Expansion Could Cost $80 to $140 Billion" (page title "Restoring
the ARPA's Expanded EITC Could Cost $80-$140 Billion"), Tax Foundation blog,
15 December 2026. Every table's source note: "Tax Foundation General
Equilibrium Model, December 2026" (the vintage, verbatim in
`publication.vintage`). Source model slug `taxes_and_growth`, as the
2026-08-02 harvest and the December 2026 CTC-expansion piece use
(`sources/tax-foundation-ctc-expansion/NOTES.md`).

Fetch: robots.txt first, then the page once, 7 seconds later, with the
scorecard's honest user agent (`policyengine-scorecard-research/1.0`);
robots.txt disallows only search, filter-pagination and `/wp-json/` paths.
HTTP 200, 118,333 bytes, byte-identical (same SHA-256) to a copy fetched
earlier the same day with a browser user agent. The page is vendored in
`raw/` under Tax Foundation's CC BY-NC 4.0 notice (`source.json` `license`).

## Claims staged: 34 (data/externals/tax-foundation-arpa-eitc.json)

| Table | What | Claims |
|---|---|---|
| Table 1 | conventional revenue effect, 2 options x (2027 ... 2036 + 2027-2036) | 22 |
| Table 3 | 2036 percent change in after-tax income, conventional, 2 options x (5 quintiles + total) | 12 (8 suppressed bounds) |

Headline anchors (checked by the adapter against the prose): -$80.1B and
-$143.2B over 2027-2036, the first quoted three times; the larger option's
41,000 full-time-equivalent jobs (Table 2, not staged).

## Conventions and encodings

The CTC-expansion piece's, so `ingest_tax_foundation.py` maps both with one
code path:

- `conditions.scoring` = "conventional" on every row (Tables 1 and 3 are
  titled conventional).
- Revenue in billions as published (`usd_billion`; negative = revenue
  loss); the ingest multiplies by 1e9. `value_verbatim` is the cell text.
- Ten-year totals: `conditions.window` = "2027-2036", period 2036 (window
  end). Per-year rows carry no window key.
- Distribution: `pct_change_after_tax_income` in percent, income groups on
  the harvest's labels ("Bottom Quintile" -> "0%-20%" ... "Top Quintile" ->
  "80%-100%", "Total for All" -> "Total"), `income_measure`
  "market_income_percentile".
- Each option is its own policy world (`ingest_tax_foundation.
  EITC_EXPANSION_REFORMS`, keyed by Tax Foundation's row label):
  `eitc_childless_arpa_2027_2021_amounts` and
  `eitc_childless_arpa_2027_indexed_from_2021`. Table 4 lists no change to
  the age limits, so the worlds are Table 4's parameters only; ARPA as
  enacted for 2021 also changed the ages (IRC 32(n)(1)).

## Parse confidence and caveats

- HIGH: plain TablePress HTML tables, strict cell parser; captions, column
  headers and notes must match exactly, and Tables 1-3 must list the same two
  options in the same order.
- Bound cells: Table 3 prints 8 cells as "Less than +0.05%". No value is
  published, so they are staged `suppressed` (value null) with the bound
  verbatim and a note. The PolicyEngine result on each still carries PE's
  value, with an annotation saying whether it lies inside the bound.
- Year basis: Table 1 heads its columns 2027 ... 2036 without saying calendar
  or fiscal; per-row note. Do not assume FY.
- Quintile measure: this page does not say how tax units are ranked. The
  rows sit on the market-income axis that Tax Foundation's other
  distribution tables state; per-row note.
- 2027 parameters: "As of early December 2026, we had not yet incorporated
  the IRS' 2027 inflation adjustments into our model." Table 4's current-law
  column is Tax Foundation's projection, not the IRS's 2027 values.

## Not staged (and why)

- Table 2, long-run GDP, GNP, capital stock, wage rate and full-time
  equivalent jobs: general-equilibrium outputs; PolicyEngine has no
  macroeconomic model, so no counterpart can exist. The adapter still parses
  every cell so a changed page fails loudly.
- "The Joint Committee on Taxation estimates the EITC costs about $67
  billion per year": another scorekeeper, no year or table.
- Table 4 (modelling assumptions) is not a claim. `adapter.parse_spec`
  reads it, and `tests/test_tf_arpa_eitc.py` checks the PolicyEngine reforms
  encode it.

## PolicyEngine counterparts

`pipeline/campaign_us/tf_arpa_eitc.py` (module docstring has the recipe),
run on Modal through `pipeline/campaign_us/modal_run.py` on bundle us-6.2.1
(policyengine 6.2.1, policyengine-us 2.2.1, populace-us-2024-spm-20260915):
50 simulations, Modal call `fc-01M9XHWNVQ91QH2736PHRDGQHB`, Volume
`scorecard-campaign-us:/tf_arpa_eitc/20261215T191155Z/`. Rows in
`sources/campaign-20261215/us/tf_arpa_eitc.jsonl`, run log in
`pipeline/campaign_us/runs/tf_arpa_eitc__us-6.2.1.json`. Annotations, each
with its basis, are in `annotations.json`.

Construction: only the childless (bracket 0) EITC parameters change.
Phase-in and phaseout rates 7.65% -> 15.3% from 2027; maximum credit,
phaseout start and joint bonus set year by year from Table 4's 2027 values
(PE's current-law joint bonus is $7,410 against the $7,460 that Table 4's
joint thresholds imply, so it is set too), grown from 2028 on the engine's
chained CPI-U index `gov.irs.uprating`, the index PE's current-law maximum
grows on. Amounts round to $10 (IRC 32(j)(2)); the maximum is 15.3% of the
earned income amount. Nothing is scaled to Table 4's 2036 row.

Checks the run makes before writing a row: PE's 2026 current law equals the
page's prose ($664, 7.65%, $10,860 / $18,140); every world's read-backs
equal the schedule, with the brackets for children and (outside the
sensitivity) the ages unchanged; the current-law jobs reproduce the
tf_ctc_expansion family's current-law income_tax for every year and its 2036
quintile after-tax income exactly (relative difference 0).

### Current law, PE and Tax Foundation

| | PE 2027 | Table 4 2027 | PE 2036 | Table 4 2036 |
|---|---:|---:|---:|---:|
| Maximum credit | $684 | $681 | $815 | $816 |
| Phaseout start, single | $11,070 | $11,140 | $12,960 | $13,350 |
| Phaseout start, joint | $18,480 | $18,600 | $21,630 | $22,290 |

PE's 2036 thresholds are its 2035 values: `phase_out.start` and
`phase_out.joint_bonus` carry CBO's forecast through 2035 and no uprating,
so they are not indexed in 2036 (annotation `tf-eitc-2036-thresholds`).

### PE's implied 2036 parameters against Table 4

| | Option 1: PE | Option 1: Table 4 | Option 2: PE | Option 2: Table 4 |
|---|---:|---:|---:|---:|
| Maximum credit | $1,792 | $1,801 | $2,246 | $2,257 |
| Earned income amount | $11,710 | $11,770 | $14,680 | $14,750 |
| Phaseout start, single | $13,850 | $13,910 | $17,360 | $17,450 |
| Phaseout start, joint | $22,750 | $22,850 | $26,260 | $26,390 |

The 2027 values equal Table 4's exactly. PE's index grows by a factor of
1.1926 from 2027 to 2036; Tax Foundation's earned income amounts imply
1.1986 (option 1) and 1.1982 (option 2), so every PE value sits 0.4% to
0.5% below Table 4's.

### Revenue, PE and Tax Foundation (billions; difference = PE / TF - 1)

Option 1 is "2021 dollar amounts, indexed after 2027"; option 2 is "amounts
indexed from 2021". PE is calendar-year federal income tax net of
refundable credits, reform minus current law.

| Year | Option 1: PE | Option 1: TF | Option 1: diff | Option 2: PE | Option 2: TF | Option 2: diff |
|---|---:|---:|---:|---:|---:|---:|
| 2027 | -3.2 | -7.3 | -56% | -6.8 | -13.2 | -49% |
| 2028 | -3.2 | -7.6 | -57% | -6.8 | -13.6 | -50% |
| 2029 | -3.2 | -7.7 | -58% | -6.7 | -13.9 | -52% |
| 2030 | -3.2 | -7.8 | -59% | -6.6 | -14.2 | -53% |
| 2031 | -3.2 | -7.8 | -59% | -6.6 | -14.3 | -54% |
| 2032 | -3.2 | -8.0 | -60% | -6.6 | -14.6 | -55% |
| 2033 | -3.2 | -8.3 | -61% | -6.5 | -14.6 | -55% |
| 2034 | -3.2 | -8.5 | -62% | -6.5 | -14.8 | -56% |
| 2035 | -3.2 | -8.5 | -62% | -6.5 | -14.9 | -56% |
| 2036 | -3.3 | -8.6 | -62% | -6.5 | -15.1 | -57% |
| 2027-2036 | -32.1 | -80.1 | -60% | -66.1 | -143.2 | -54% |

### Age-rule sensitivity

ARPA's 2021 childless age rules as policyengine-us 2.2.1 encodes them
(minimum 19, 24 for full-time students, no maximum; the age-18 rule for
former foster and homeless youth is not modelled), added to each option:

| | Current-law ages (attached) | ARPA ages (sensitivity) | Tax Foundation |
|---|---:|---:|---:|
| Option 1, 2027-2036 | -$32.1B | -$55.2B | -$80.1B |
| Option 2, 2027-2036 | -$66.1B | -$106.5B | -$143.2B |

Only the current-law-ages construction is attached as the claims' result;
the sensitivity value for each cell is quoted in the `tf-eitc-ages`
annotation, as tf_ctc_expansion quotes its engine-index variant.

### Distribution, 2036 (percent change in after-tax income)

| Group | Option 1: PE | Option 1: TF | Option 2: PE | Option 2: TF |
|---|---:|---:|---:|---:|
| Bottom quintile | +0.410% | 1.0% | +0.833% | 1.5% |
| Second quintile | +0.016% | Less than +0.05% (inside) | +0.032% | 0.2% |
| Middle quintile | +0.002% | Less than +0.05% (inside) | +0.003% | Less than +0.05% (inside) |
| Fourth quintile | 0.000% | Less than +0.05% (zero edge) | 0.000% | Less than +0.05% (zero edge) |
| Top quintile | 0.000% | Less than +0.05% (zero edge) | 0.000% | Less than +0.05% (zero edge) |
| Total for all | +0.013% | Less than +0.05% (inside) | +0.027% | 0.1% |

PE's fourth and top quintiles change by exactly zero: no tax unit there
gains. Tax Foundation's bound says a positive change below 0.05%.

### What the run measures about the gap

Measured, not modelled (run log `childless_counts`, CY2027): PE pays the
childless EITC to 6.1 million tax units under current law ($2.5B); option 1
entitles 9.1 million and pays 6.7 million ($5.7B), option 2 entitles 12.3
million and pays 8.9 million ($9.2B). The unpaid entitled units are those
whose `takes_up_eitc` flag is off in the data (73% of the entitled are
paid). PE's cost is flat over the decade while Tax Foundation's rises:
policyengine-us 2.2.1 grows each person's earnings with aggregate SOI
employment income (x1.40, 2027-2036) and the EITC parameters with prices
(x1.19), and its current-law count of entitled childless units falls from
8.3 million in 2027 to 6.2 million in 2036. The page does not describe Tax
Foundation's take-up, ages or population, so the gap is not attributed
further here.
