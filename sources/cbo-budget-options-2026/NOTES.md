# CBO budget options notes — 2026-12-10

Source: Congressional Budget Office, "Options for Reducing the Deficit: 2027
to 2036" (publication 62259, December 2026; PDF CreationDate 2026-12-07).
cbo.gov refuses scripted fetches, so the PDF comes from the Wayback Machine's
raw capture of 2026-12-10 (`source.json` `fetch_route`; `url` is CBO's
landing page), pinned by sha256. The
estimates for the revenue options are by the staff of the Joint Committee on
Taxation (option 49 jointly with CBO); option 16 is CBO's.

## Claims staged: 240 (data/externals/cbo-budget-options-2026.json)

| Option | Table row | Alternatives | Claims |
|---|---|---|---|
| 16 school meals above 185% FPL | Change in mandatory outlays | 1 | 12 |
| 37 rates on ordinary income | Decrease (-) in the deficit | 3 | 36 |
| 38 surtax on AGI | Decrease (-) in the deficit | 3 | 36 |
| 39 head-of-household status | Decrease (-) in the deficit | 2 | 24 |
| 40 itemized deductions | Decrease (-) in the deficit | 4 | 48 |
| 42 education preferences | Decrease (-) in the deficit | 2 | 24 |
| 45 capital gains and dividend rates | Decrease (-) in the deficit | 1 | 12 |
| 48 new payroll tax | Decrease (-) in the deficit | 2 | 24 |
| 49 all earnings subject to Social Security tax | Decrease (-) in the deficit | 2 | 24 |

Each alternative has 12 cells: fiscal years 2027 to 2036 and the printed
2027-2031 and 2027-2036 totals.

## How the numbers were read and checked

- `raw/pages_layout.txt` is `pdftotext -layout` (poppler 26.11.0) of the 13
  PDF pages the rows and annotations cite. The test suite re-extracts each
  page and compares byte for byte, where poppler is installed.
- The adapter checks each table's header, title, year columns, the labels
  (joined across wrapped lines, verbatim), the row count, the data-source
  and effective-date lines and the table notes. The years must add to the
  printed totals within rounding (0.30 for five years, 0.55 for ten).
- All 240 values were checked by eye against 150-dpi renders of the nine
  table pages. A test re-reads every number from the PDF with pypdf, a
  second extractor that does not use the vendored text.
- Printed page = PDF page - 6 (PDF page 7 is printed page 1). PDF page 2 is
  the unnumbered "Notes About This Report".

## Conventions

- Values in billions as printed (`usd_billion`), with the table's sign. The
  ingest multiplies by 1e9. Revenue options are `primary_deficit_change`,
  since CBO leaves out effects on interest on the debt (printed page 3).
  Option 16 is `benefit_cost_change`. Both rows' sign conventions read
  SAME in `signs.py`: a negative value reduces the deficit or outlays, as
  PolicyEngine's reform-minus-baseline values do.
- Each alternative is its own policy world, keyed by CBO's label
  (`ingest_cbo_budget_options.BUDGET_OPTION_REFORMS`). The claims carry the
  null current-law baseline. CBO's counterfactual is its February 2026
  baseline updated for legislation through June 10, 2026
  (`conditions.data_vintage`).
- Fiscal years run October to September. The counterpart converts tax years
  with FY t = 0.25 x TY(t-1) + 0.75 x TY t, TY2026 = 0. Option 16 maps PE
  year t, which carries school year (t-1)-t, to FY t; that school year's
  July to September fall in FY t-1, which PolicyEngine's annual variables
  cannot place, so option 16's FY2027 is not computed. See
  `annotations.json`.
- Option 48's first alternative is a new tax. CBO says it would not change
  existing payroll taxes; holding every other tax fixed too is the
  scorecard's static construction. PolicyEngine's figure is 2 percent of
  payroll-tax wages plus taxable self-employment income in the current-law
  simulation. Raising the existing Medicare rates instead runs
  as a sensitivity (annotation construction-48a).
- Option 39's first alternative sets filing status in the run, after the
  eligibility inputs are calculated and before taxes are measured:
  separated taxpayers with a qualifying child, unmarried under section
  7703(b), file as single. The rule is the model's proxy for 7703(b)
  (annotation construction-39a).

## Not staged

- The report's other 55 options (`source.json` `not_staged`).
- Appendix tables A-15 to A-18 (printed pages 94-97): option 49's long-term
  and distributional effects.
- Table 1-1's savings ranges: rounded restatements of the option tables.
