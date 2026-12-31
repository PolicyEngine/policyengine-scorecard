# Child poverty impact dashboard: comparables record

A backfill under the pre-publish comparables gate (docs/COMPARABLES.md): the dashboard was listed on
policyengine.org on 15 September 2026, before the gate existed. Searched on 21 October 2026, every US
producer.

- **What is pinned.** The page has no default reform and no static results: the report wizard starts
  empty and every figure is computed on demand on the dashboard's Modal backend. The record pins the
  figures the dashboard's own repository publishes, at the commit policyengine.org served on 21 October 2026
  (`PolicyEngine/child-poverty-impact-dashboard` at `d918ca2`):
  - `analysis/reform_scores/results.json`, its scorecard of seven representative reforms for 2026
    (restoring the 2021 CTC amounts, a $3,000 child allowance and the Working Parents Tax Relief Act,
    each scored for California; a $2,000 Young Child Tax Credit and a 100% CalEITC adjustment factor in
    California; a $2,000 Empire State Child Credit for children under 4 and repeal of the dependent
    exemption in New York). For each: net budget cost and the change in child and all-ages SPM poverty;
    for the six expansions, children lifted out of poverty too.
  - `analysis/state_audit/ANALYSIS_BUILDP.md`, an audit of the dashboard on Build P (the dataset it moved
    to on 20 August 2026), which gives -4.2 percentage points of child poverty for restoring the 2021
    CTC in California. The same note gives -6.5 points on an earlier PolicyEngine dataset (the "sparse
    Populace" file), used before 20 August 2026. That figure is not recorded here, because the note gives
    neither its model version nor its run and the dashboard no longer uses that dataset.

  Both files are byte-identical at the launch-day production deployment (`dfd03a8`, 15 September) and
  at `d918ca2`. The repository's state audit also sets the dashboard's 2026 baseline child poverty rates
  and state credit costs beside Census and official figures; those are baseline levels, which belong in
  producer-level sources, so this record holds only reform effects.
- **Vintage.** results.json records no model version or dataset. Its runs used the version deployed on the
  dashboard's Modal backend, not the version named in the repository: SWEEP.md at the same commit says
  the deployment was behind the repository, predates policyengine-us 1.731.0, and labels it about
  1.729.5, and the New York dependent-exemption row matches that sweep to every digit. The backend loaded
  state files built from the Current Population Survey from 29 May to 7 July 2026, then the sparse
  Populace file, then Build P from 20 August. The About page says results from before
  the August switch are not comparable with what the live page computes (live backend on 21 October:
  policyengine-us 1.825.2, Build P release `592ae5d6`). The Build P figure was the only pinned one on that
  dataset. child-poverty-impact-dashboard#148 (merged 17 December 2026) moves the backend to
  policyengine-us 2.147.3 on the 17 October ACS-local release, so once that is deployed no pinned figure
  is on the dataset the page computes on.
- **Known fault.** policyengine-us versions before 2.9.0 count population growth twice in most
  dollar incomes after 2024, so incomes in 2026 are too high (fixed by
  PolicyEngine/policyengine-us#9526). Every figure here predates that fix. The effect on them
  has not been measured.
- **Side-by-side figures.** ITEP's Working Parents Tax Relief Act table scores federal income
  tax in California, including the refundable EITC. The dashboard pins a combined budget
  effect across federal income tax, state income tax, and benefits. The two appear without
  a gap calculation. The New York tax expenditure and combined budget effect also remain
  side by side because their tax and population coverage differ. For the Working Parents Tax
  Relief Act, ITEP has $2.52 billion and the dashboard $2.40 billion. For the New York dependent
  exemption, the state's report has $264.0 million and the dashboard $265.9 million; the two
  cover different taxes and filers, so the closeness is not a check on either.
- **Staged, not compared.** The rule: a producer's own estimate of the same reform at the geography the
  dashboard publishes (California for the federal and California reforms, New York for the New York
  ones), the latest vintage of each quantity, plus the two national estimates the dashboard's own prior
  file (`analysis/reform_scores/priors.yaml`) cites beside its scenarios. Estimates of
  similar but different reforms, and other national figures, are in the search log's notes.
  - California estimates of the 2021 CTC design against the $2,000 credit: CBPP (34% fewer children in
    poverty in tax year 2021; 318,000 children lifted in 2024), Urban (-6.8 points, -33.3%, 613,000
    children, 2018), PPIC (32% on the California Poverty Measure, 2018 data) and ITEP ($10.7bn in 2023).
  - CPSP's California row for the whole 2021 credit against no credit (7.5 points, 41.6%, 2021).
  - The priors: CPSP's national 43% (the whole 2021 credit against none) and Garfinkel et al.'s national
    $96.8bn (2018 incomes).
  - Each is for an earlier year, another baseline or another geography, so none is compared, and each
    says why. Urban's three figures, ITEP's $10.7bn and Garfinkel et al.'s $96.8bn appear beside the
    dashboard's nearest figure, without a gap calculation.
- **The California poverty effects differ.** CBPP, Urban and PPIC put the 2021 design's effect,
  against the $2,000 credit, at about a third of child poverty (34%, 33.3%, 32%), against 14.1% in
  the June scorecard; Urban's 6.8 points compare with 3.4 in June and 4.2 on Build P. Counts of
  children are mixed: CBPP's later estimate is 318,000 children in 2024 and Urban's is 613,000 on
  2018 data, against 300,940 in the June scorecard. One difference is in the dashboard's code: in
  the pinned runs its "Restore 2021 expanded CTC" option set only the ARPA amounts, refundability
  and phase-out and left the credit's age limit at 17, so the restoration gave 17-year-olds nothing
  (they kept the $500 credit for other dependents), although the option's description said ages
  6-17. child-poverty-impact-dashboard#147 (merged 16 December 2026) fixed the option; every pinned
  figure predates it. In Florida, the one state that pull request gives figures for, the fix raised
  the number of children lifted out of poverty by about 2% and the cost by about 10%, so it is
  unlikely to explain most of the California poverty gap (inferred from Florida and from Urban's
  national table, where counting 17-year-olds adds about 4% to the number of children lifted out of
  poverty). The 2021 design covered 17-year-olds, and the texts of all four producers of the
  2021-design estimates (CBPP, Urban, PPIC, ITEP) say their estimates do. The years, baselines and
  datasets also differ. This record does not compare figures for different years, so it does not
  size those differences.
- **No estimate for California or New York** was found of the $3,000 child allowance, the $2,000 Young
  Child Tax Credit, a 100% CalEITC adjustment factor or the $2,000 young-child Empire State Child Credit,
  in any year. National $3,000 allowances that replace the CTC (Shaefer et al. 2018, the National
  Academies 2019) and a 2017 Tax Policy Center estimate of the total cost of the 2015 CalEITC design at a
  100% factor are in the search log's notes.
- **Search limits.** The session's web-search allowance ran out part-way; the remaining searches used
  producers' own site search, sitemaps and Internet Archive indexes. HTML pages on cbo.gov, jct.gov,
  cbpp.org and ppic.org refuse scripted requests; the manifest names each Internet Archive capture it
  holds. CBPP's analysis of the Working Parents Tax Relief Act, cited in the sponsor's press release, was
  not found.

## Re-harvest on 31 December 2026

Searched all 14 US producers, including a check of CRFB’s federal work. The
[PPIC and Stanford appendix](https://www.ppic.org/wp-content/uploads/1023cdf-appendix.pdf#page=23)
reports that removing the federal Child Tax Credit from fall 2021 resources
would raise California poverty by 4.5 percentage points for children and 2.0
points overall (Table A6). The earlier search had noted a child count.
These rates use the California Poverty Measure and exclude advances paid
before October. Both sit beside the dashboard’s 2026 expansion from current
law without a calculated gap. No other new estimates surfaced.
