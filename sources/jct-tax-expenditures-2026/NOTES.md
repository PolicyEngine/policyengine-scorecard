# JCT tax expenditures, FY2026-2030 (JCX-56-26)

Joint Committee on Taxation, *Estimates of Federal Tax Expenditures for
Fiscal Years 2026-2030* (JCX-56-26), 8 December 2026. Table 1 ("Tax
Expenditure Estimates By Budget Function", printed pages 23-33) in billions
of dollars, Corporations and Individuals by fiscal year, and a 2026-30
total. Law enacted through 30 September 2026, on the February 2026 CBO
revenue baseline (printed page 1; footnote [1]).

jct.gov refuses scripted fetches, so the PDF was downloaded in a browser and
vendored as received (`raw/x-56-26.pdf`, sha256 in `source.json`).
`raw/pages_layout.txt` is `pdftotext -layout` of the eighteen pages the
claims and notes cite; the test re-extracts each page from the PDF. Every
staged value was also read from a 150 dpi render of its page
(`pdftoppm -r 150`) and agrees with the text layer.

## What is staged

25 lines, the individual income tax provisions PolicyEngine-US models as
something it can remove (`pipeline/campaign_us/jct_tax_expenditures.py`):
SALT, mortgage interest, the three charitable lines, medical expenses, QBI,
self-employed health insurance, HSAs, student loan interest, Keogh plans,
traditional IRAs, the CDCC, the four OBBBA deductions (tips, overtime,
vehicle loan interest, seniors), the CTC, the EITC, the premium tax credit,
untaxed Social Security, the additional standard deduction, the education
credits, the saver's credit, and the reduced rates on dividends and capital
gains.

* Individuals cells, FY2026-2030: 118 claims. A `---` cell is not staged
  (the report does not define the marker; the harvest convention in
  `sources/harvest-2026-08-02/jct/NOTES.md` never stages `---`, `--` or
  `[n]`). It is zero in the checksum.
* The printed "Total 2026-30" of each line: 25 claims. It adds the
  Corporations cells where a line has any, which among these lines is only
  the three charitable lines, so their totals carry taxpayer
  `corporations_and_individuals`.
* Six adapter-derived claims (`row_kind` `sum_of_lines`): the three
  charitable lines' Individuals cells added by fiscal year, and their
  fifteen cells added for 2026-2030. PolicyEngine has one charitable
  deduction and no split by donee, so this is the only charitable figure
  it can be compared with. `value_verbatim` spells out the addition.

Corporations cells are read only for the checksum. Footnote [2]'s outlay
effects (the refundable portions) of the tuition credits, the CDCC, the
CTC, the PTC and the EITC travel in each row's note and `outlays_verbatim`.

## How JCT measures

A tax expenditure is the difference between present-law liability and the
liability redetermined without the provision, with taxpayer behavior
unchanged (printed page 13). It is reported as revenue forgone: the
liability without the provision minus present-law liability, so a deduction
that lowers tax from $100 to $90 is a $10 tax expenditure. Each is
calculated separately, with all other tax expenditures left in the Code, so
a joint repeal can be smaller or larger than the sum of the lines (page 14).
The estimates concern reported liabilities, not the timing of receipts
(page 15). JCT's Individuals column includes estates and trusts (printed
page 3, footnote 6), which PolicyEngine does not model.

The PolicyEngine side follows the same rules: one static world per line,
everything else at current law. Its measure is federal income tax net of
every refundable credit, the premium tax credit included
(`income_tax_excluding_ptc`, because PE-US's `income_tax` leaves that
credit out), in every world: JCT's lines include refundable portions
(footnote [2]), and a repeal that raises AGI also changes the credit. Five
lines move by it: self-employed health insurance, HSAs, student loan
interest, Keogh plans and traditional IRAs. The EITC moves too, for a
different reason: PE-US 2.2.1 pays the credit only to filers and counts
the EITC, but not the credit itself, as a reason to file, so units that
stop filing when the EITC goes lose it. PE-US main counts taking up the credit as filing
(policyengine-us#10140), so that part belongs to the pinned release. The
run log keeps both parts of every value (`side_effects`).

## Fiscal years

JCT reports liabilities by fiscal year but does not publish how it splits
a tax year across fiscal years. The table implies a split for provisions
that end. The four OBBBA deductions are deductible through TY2028, read
`---` in FY2030, and their FY2029 cell is about a quarter of FY2028:

| line | FY2028 | FY2029 | FY2029 / FY2028 |
|---|---|---|---|
| Deduction for tips | 9.3 | 2.4 | 0.26 |
| Deduction for overtime pay | 28.1 | 7.1 | 0.25 |
| Deduction for interest on personal vehicle loans | 6.1 | 1.6 | 0.26 |
| Enhanced deduction for seniors | 22.8 | 5.7 | 0.25 |

The saver's credit line ("Credit for certain individuals for elective
deferrals and IRA contributions") reads 1.4 in FY2026, 0.3 in FY2027 (0.21
of FY2026) and `---` from FY2028. The PolicyEngine family assumes FY_t =
0.25 x TY_(t-1) + 0.75 x TY_t, which needs TY2025-2030. That split is
PolicyEngine's assumption, consistent with these ratios; JCT does not state
it. The adapter's QC 5 checks the OBBBA ratios stay between 0.2 and 0.3.

## PolicyEngine current law against JCT's

Checked in the run, before any row is written:

* The OBBBA deductions: PE-US 2.2.1 carries them in both deduction lists
  for TY2025-2028 and drops them from TY2029, as JCT does (hard stop if
  not). PE-US main keeps tips and overtime in the lists and ends them with
  their own `in_effect` parameters (policyengine-us#10397), so this check
  needs rewriting before the family runs on a newer release.
* SALT: PE's cap is $40,400 (joint) in 2026 and $10,000 from 2030, which
  matches JCT's FY2030 drop (59.1 to 33.9 by FY2030).
* The saver's credit: JCT's line, named for elective deferrals and IRA
  contributions, reads `---` from FY2028 (printed page 31). From 2027
  section 25B covers only ABLE contributions by the designated beneficiary,
  which the line's label does not name, and JCT lists SECURE 2.0's Saver's
  Match (section 6433) among tax expenditures for which quantification is
  not available (printed page 21, footnote 37). This is a gap in
  the pinned release, not in current PolicyEngine-US: policyengine-us#10590
  (merge 3fb8e8f672, 2026-11-03) added the 2027 rule on main, after the
  September 2026 PE-US 2.2.1 that us-6.2.1 pins. 2.2.1 keeps the full
  credit, so rows whose fiscal year reaches TY2027 are `pe_gap` for this
  release. policyengine-us#5199 stays open only for the Saver's Match,
  which PE-US doesn't model.
* The CDCC is non-refundable in PE (in `gov.irs.credits.non_refundable`),
  while JCT's line, which also covers the employer child care exclusion,
  reports an outlay part (footnote [2]).

## Statuses

* `comparable` (one variable, one concept): SALT, mortgage interest,
  medical, QBI, self-employed health insurance, student loan interest, the
  four OBBBA deductions, CTC, EITC, additional standard deduction, and the
  saver's credit through FY2026.
* `constructed`: the PTC (the credit switched off; its value is the
  credit removed plus any `income_tax` change), untaxed Social Security
  (thresholds and cap moved so all benefits are taxable), reduced rates
  (four switches, regular tax and AMT), and the charitable sum.
* `concept_mismatch` (PE removes a narrower item than the line names): HSAs
  (employer contributions through cafeteria plans are in JCT's line,
  footnote [14]), Keogh plans (a net exclusion of contributions and
  earnings, by its heading), traditional IRAs (listed under "Individual
  retirement arrangements", separately from that heading, with no stated
  method; that the line also nets earnings and distributions is an
  inference), and the CDCC (combined with the employer child care
  exclusion, footnote [11]).
* `pe_gap`: the three charitable lines (no donee split), the saver's
  credit from FY2027 (a gap in the pinned release, fixed on PE-US main),
  and the education credits. PE-US models the credits,
  but us-6.2.1 carries almost no qualified tuition expenses
  (microcosm#253), so its value is kept and not compared.

## Calibration

us-6.2.1 (populace-us-2024-spm-20260915) calibrates to the CY2024 values of
eleven JCX-48-24 lines (`jct.tax_expenditures.cy2024.*`): SALT, medical,
charitable, mortgage, QBI, self-employed health insurance, HSAs, student
loans, Keogh plans, traditional IRAs and the CDCC. JCX-56-26's fiscal years
are not targets, but for those lines they are the targeted quantity two to
six years on. The claims stay `held_out` with that basis
(`scorecard_db/relationships.py`), and every PE row on those lines opens
with the CY2024 target, PE's calibrated value and the fit. The charitable
target is the individual aggregate (the sum-of-lines rows); the three
donee lines have no target of their own and carry a basis that says so.
The other lines have no target in the JCT tax-expenditure series.
