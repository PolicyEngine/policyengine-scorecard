# Tax Foundation CTC expansion notes — 2026-12-04

Source: Andrew Lautz, "Restoring the 2021 Child Tax Credit Expansion Could
Cost Hundreds of Billions" (header title "Child Tax Credit Expansion Could
Cost $553 Billion"), Tax Foundation blog, 4 December 2026. Every table's
source note: "Tax Foundation General Equilibrium Model, Dec. 2026" (the
vintage, verbatim in `publication.vintage`). Source model slug
`taxes_and_growth`, as the 2026-08-02 harvest uses for every Tax Foundation
row (`sources/harvest-2026-08-02/tax_foundation/NOTES.md`).

Fetch: one page, direct, honest user agent, robots.txt checked the same day
(only search, filter-pagination and `/wp-json/` paths are disallowed);
requests at least 5 seconds apart. The page is vendored in `raw/` under Tax
Foundation's CC BY-NC 4.0 notice (`source.json` `license`).

## Claims staged: 102 (data/externals/tax-foundation-ctc-expansion.json)

| Table | What | Claims |
|---|---|---|
| Table 1 | conventional revenue effect, 6 options x (2027 ... 2036 + 2027-2036) | 66 |
| Table 3 | 2036 percent change in after-tax income, 6 options x (5 quintiles + total) | 36 (21 suppressed bounds) |

Headline anchors (checked by the adapter against the prose): option 1 (ARPA
CTC, not indexed) -$553.2B over 2027-2036, quoted twice in the text; bottom
quintile +3.0% (not indexed) and +4.2% (indexed) in 2036.

## Conventions and encodings

Same as the harvest's Tax Foundation rows, so `ingest_tax_foundation.py`
maps both with one code path:

- `conditions.scoring` = "conventional" on every row (Table 1 is titled
  conventional; Table 3's note says all 2036 effects are conventional).
- Revenue in billions as published (`usd_billion`; negative = revenue
  loss); the ingest multiplies by 1e9. `value_verbatim` is the cell text
  exactly ("-20" stays "-20").
- Ten-year totals: `conditions.window` = "2027-2036", period 2036 (window
  end). Per-year rows carry no window key.
- Distribution: `pct_change_after_tax_income` in percent, income groups on
  the harvest's labels ("Bottom Quintile" -> "0%-20%" ... "Top Quintile" ->
  "80%-100%", "Total for All" -> "Total"), `income_measure`
  "market_income_percentile".
- Each option is its own policy world (`ingest_tax_foundation.
  CTC_EXPANSION_REFORMS`, keyed by Tax Foundation's row label). The two
  ARPA slugs say `under17`: Tax Foundation models ARPA's amounts,
  refundability, phase-out and ITIN rule, but not its extension to
  17-year-olds or its advance payments, so a score of ARPA as enacted is a
  different world.

## Parse confidence and caveats

- HIGH: plain TablePress HTML tables, strict cell parser; captions, column
  headers and notes must match exactly, and Tables 1-3 must list the same six
  options in the same order.
- Bound cells: Table 3 prints 21 cells as "<+0.05%" or "<-0.05%". No value
  is published, so they are staged `suppressed` (value null) with the bound
  verbatim and a note. The PolicyEngine result on each still carries PE's
  value, with an annotation saying whether it lies inside the bound.
- Year basis: Table 1 heads its columns 2027 ... 2036 without saying calendar
  or fiscal; per-row note, as on the harvest's OBBBA tables. Do not assume
  FY.
- Quintile measure: this page does not say how tax units are ranked. The
  rows sit on the market-income axis that Tax Foundation's other
  distribution tables state; per-row note.
- One "0.00%" cell (option 4, fourth quintile) is a published zero and is
  staged as 0.0, not as a bound.

## Not staged (and why)

- Table 2, long-run GDP, GNP, capital stock, wage rate and full-time
  equivalent jobs: macroeconomic outputs; PolicyEngine has no macroeconomic
  model, so no counterpart can exist. The adapter still parses every cell so
  a changed page fails loudly.
- The debt-to-GDP sentence (181.4 percent in 2056, dynamic, 5.5 points above
  baseline for the indexed ARPA option): a dynamic 30-year debt path, same
  reason.
- "The Joint Committee on Taxation estimates the CTC costs about $130
  billion per year": another scorekeeper, no year or table.
- Table 4 (modelling assumptions) is not a claim. `adapter.parse_spec`
  reads it, and `tests/test_tf_ctc_expansion.py` checks the PolicyEngine
  reforms encode it.

## PolicyEngine counterparts

`pipeline/campaign_us/tf_ctc_expansion.py` (module docstring has the
recipe), run on Modal through `pipeline/campaign_us/modal_run.py` on bundle
us-6.2.1; rows in `sources/campaign-20261204/us/tf_ctc_expansion.jsonl`,
run log in `pipeline/campaign_us/runs/tf_ctc_expansion__us-6.2.1.json`.
Annotations, each with its basis, are in `annotations.json`.
