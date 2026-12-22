# US student loan payments

[All 17 differences](docs/differences.md) link to the publications. Of 342
monthly payments, 325 agree at the printed precision. The scorecard class
describes the comparison, independent of agreement.

| Class | Cases | Agree | Differ |
|---|---:|---:|---:|
| comparable | 286 | 278 | 8 |
| constructed | 52 | 45 | 7 |
| concept_mismatch | 4 | 2 | 2 |

The lane uses external claims and counterparts. The case battery has a
published-example oracle, but no database writer for these cases, no loan
inputs and a fixed $0.52 currency tolerance. Here the last printed cent
can matter. The existing comparison export carries the monthly USD amount,
source link, assumptions, run and diagnosis. The only new metric is
`monthly_student_loan_payment`. These hypothetical examples inherit the
published-example oracle's held-out relationship.

## Coverage and evidence

[Cases](cases.csv) use the ID prefix to join [publication details](source.json),
including dates, links and reuse terms. Blank guideline fields mean the
formula does not use poverty guidelines. Trailing zeros in the monthly
payment give the precision. The source files contain facts and short labels.

* All 287 comparable records are represented. Education Data Initiative
  gives two amounts for the same $20,000 loan at 6.39%. EDPAY-014 carries
  the more precise prose amount and cites the conflicting EDPAY-001 table
  value in its annotation. Independent publishers retain separate rows.
* The other 56 cases cover the remaining ranked comparisons and known
  differences. This includes 43 earlier-guideline IBR examples, two
  family-of-four illustrations, two separate-return illustrations and
  nine differences outside the comparable class. The other 79 of the 422
  candidate examples are outside this selection.
* [465 deferred population figures](docs/not_computed.csv) have only an
  external value. They stay in documentation as `not_computed`. This
  includes administrative controls, survey figures, medians and zero-bill
  shares. No observation from this list enters the database or calibration.

The ranked cells were checked against [FSA slides 24–25](https://fsapartners.ed.gov/sites/default/files/attachments/2026-03/The%20Future%20of%20Federal%20Loan%20Repayment%20-%20Servicing%20and%20System%20Impacts.pdf),
[CRS pp. 15–16](https://files.eric.ed.gov/fulltext/ED678628.pdf),
[RISE Table 3.4 and the joint and separate return examples on p. 23866](https://www.govinfo.gov/content/pkg/FR-2026-05-01/html/2026-08556.htm),
[SBPC notes 3, 12 and 15–16](https://protectborrowers.org/resource/deep-dive-the-obbba-law-makes-paying-for-college-more-expensive-and-risky/),
[Century Foundation scenarios 1–4](https://tcf.org/content/commentary/as-save-ends-millions-of-student-borrowers-could-face-higher-payments-and-difficult-choices/)
and [Brookings between figures 2 and 3a](https://www.brookings.edu/articles/capping-the-wrong-problem-why-parent-plus-loan-limits-may-miss-the-mark/).

## What the run measures

Use July 2026, the first month of RAP, for a scheduled payment before
payoff. The simulation receives AGI and family composition per return.
Only borrowers need person records. A single return stands in for
unstated filing status in the one-debtor grids. Standard payments need
only the loan terms. Parent PLUS has its own balance, outside RAP.
SBPS-021 uses the new tiered standard plan.

* The 48-state poverty guideline enters the engine directly for the
  specified year. RISE uses 2024, CRS uses 2025. For AEI and SBPC the
  assumed year is 2025. RISE's first open income band uses $5,000.
  For the other bands we use the round $5,000 midpoints implied by the table.
* Assume one debtor unless the source splits a couple's bill. Without a
  stated principal, $300,000 keeps the balance and ten-year IBR cap above
  every modeled payment even at zero interest. This is a technical input
  only. For the four Century Foundation households, use the given balances
  and rates at entry. In scenarios 3 and 4 the modeled IBR cap binds.
* RISE gives two borrowers with equal earnings and debt. Sum both engine
  payments before rounding, using one joint unit or two separate units.
  The separate-return figures retain `concept_mismatch` because they
  cannot answer the comparison with unmarried partners.
* [SAVE as codified in 2023](https://www.govinfo.gov/content/pkg/FR-2023-07-10/pdf/2023-13112.pdf#page=82)
  is a counterfactual. A federal court vacated most of that
  rule on March 10, 2026 (Missouri v. Department of Education, cited in
  [footnote 2 of the RISE final rule](https://www.govinfo.gov/content/pkg/FR-2026-05-01/html/2026-08556.htm)).
  AEI's graduate mix is uncertain. Those all-graduate cases are sensitivity
  checks. The four AEI SAVE differences remain unresolved.

## Precision and provenance

The raw payment vector in [pe.json](pe.json) is keyed by case ID and a
digest of the resolved inputs. The run records UTC time, US, core and
NumPy versions, variables and IBR caps. The ingester compares each total
directly at printed precision with half-up rounding and displays cents.
It rejects a changed set of differences pending review.

Two extra differences are numerical. For EDSLIDES-003 the exact amount
under 34 CFR §685.209(b)(2) and (f)(5) lies on the half cent, and the
engine float lies just below. For EDPAY-012 the 120-month annuity under
§685.208(b)(1) on $39,546.73 at 6.39% lies just below the half cent, and
single-precision amortization lies above it. The payments use the engine
outputs unchanged before display rounding. Neither observation establishes
a different regulatory formula. The other 15 differences have individual
notes in [annotations.json](annotations.json). A discrepancy alone does
not establish fault.

## Reproduction

From the repository root with policyengine-us 2.201.4, policyengine-core
3.40.0 and NumPy 2.5.4, run the following. The first command refreshes
the run timestamp. The replay test compares every payment without
rewriting the run.

```sh
python -m pipeline.compute_student_debt_payments
python -m scorecard_db.ingest_student_debt_payments > sources/student-debt-payments/docs/differences.md
nice -n 10 python -m pytest --noconftest -q tests/test_student_debt_payments.py
```

In a full checkout with no existing database, the build refreshes
`data/lanes.json`, the exporter writes `data/populations.json`, and the
last command updates the two matching deployed copies. No other feed
changes for these cases.

```sh
python -m scorecard_db.build_db data/scorecard.db
python -m scorecard_db.export_populations data/scorecard.db
cp data/lanes.json data/populations.json app/public/data/
```
