# Scorecard architecture: the N-source template

The scorecard is a template for a full agentic loop: for every external score
or analysis PolicyEngine can plausibly run, put each published number next to
its PolicyEngine counterpart, classify every material difference, and turn the
classification into a fix — a PolicyEngine issue/PR when the gap is ours, an
upstream report when an open-source external model is wrong, or a documented
concept annotation when the numbers measure different things.

Instance 1 (Urban's State of the Safety Net) exercises every stage; this
document is the contract that makes instance N cheap.

## The loop

```
┌─ sources/<id>/ ─────────────┐
│ source.json   registry      │   1. fetch & pin the external data
│ raw/          as published  │
│ adapter.py    → tidy rows   │   2. one schema for every source
│ annotations.json            │   3. concept deltas, traceable
└─────────────┬───────────────┘
              ▼
 pipeline/compute_counterparts.py   4. PE metrics on the certified artifact
              ▼                        (counts only; constructions logged)
 pipeline/build_comparison.py       5. join, derive rates/deltas, attach
              ▼                        annotations, assign status
 data/comparison.json ──► app/      6. the scorecard — misses stay visible
              ▼
 diagnosis stage (agents)           7. classify material deltas, draft fixes
              ▼
 PE issues/PRs · upstream reports · new annotations · new targets
              └──────────► re-run the loop
```

## The tidy row schema (adapter contract)

Every adapter emits rows with at least these fields; nothing downstream
knows anything source-specific except the counterpart mapping:

```json
{
  "source": "urban-sotsn",
  "program": "snap",
  "metric": "participation_rate",
  "subgroup": "age_0thr17",
  "variant": null,
  "geography": "CA",
  "unit_concept": "persons",
  "period": "2023 average month",
  "value": 0.542,
  "status": "ok | suppressed",
  "source_column": "provenance pointer into raw/"
}
```

Conventions: counts in raw units (adapter undoes source scaling), rates as
fractions, `subgroup` slugs shared across sources where concepts genuinely
match (age bands, race, disability), `variant` for source-side methodological
forks (e.g. TANF with/without solely-state-funded programs, a costing's
behavioural scenario). An adapter may carry its source's own facets beside
these fields (a table and column, a fiscal-year label, the value as printed);
the lane's ingester must name every field it accepts and reject any other
(`harvest.require_fields`).

## The PE side

`compute_counterparts.py` emits **weighted counts only** — every rate, gap,
and delta is derived in `build_comparison.py`, so arithmetic has one home.
Rules (binding):

- Load through `policyengine.py` (`pe.us.managed_microsimulation()`), never a
  bare country-package Microsimulation — the certified artifact and the
  package default are different worlds.
- microdf auto-weighting only; subgroup/state cuts by boolean-array indexing
  of MicroSeries; cross-entity moves via `map_to`.
- Counterfactual runs (e.g. full participation) set inputs before any
  calculate, at the variable's own definition period (monthly variables get
  all 12 months), and verify the toggle took effect — the run log records
  post-set means.
- Every variable used gets its engine metadata (label, entity, period,
  documentation) recorded in `pe_meta.json`, so concept annotations cite the
  engine rather than memory.

## What may never become a target

Two standing rulings (Max, 2026-08-02), enforced in
`scorecard_db/relationships.py::never_calibrate`:

1. **No tax-benefit quantity from a survey — reported or computed — nor
   anything derived from such may ever be a calibration target.** Four
   quadrants: admin tax-benefit quantities = targets (SOI, FNS, SSA, ACF);
   raw survey quantities = targets (ACS population, structure, income
   margins; admin preferred for the same cell — CD income binds from SOI);
   survey tax-benefit quantities (total SNAP from the CPS) and their
   derivatives (SPM/OPM poverty above all; other models' survey-based
   estimates) = never. Microcosm replaces the survey's tax-benefit
   measurement — fitting the survey-derived version launders its error
   back in and destroys the validation signal. Release gates may fail a
   certification on a held-out regression (doctrine point 3); fitting the
   statistic is categorically different and prohibited.
2. **Deviations from official poverty metrics are never inherently
   problematic.** A model that corrects benefit underreporting should, all
   else equal, sit below survey-based rates; divergence is expected by
   construction. Scorecard and diagnosis language must treat official
   numbers as comparators, not truth — direction and composition anomalies
   are investigation flags, not "misses".

## Status taxonomy + annotation traceability

Statuses: `comparable`, `constructed`, `concept_mismatch`, `pe_gap`,
`not_computed`, `suppressed` (see README table). Two invariants:

1. **Misses stay on the page.** Gap rows render alongside hits; the coverage
   spine makes the gray structurally inseparable from the teal.
2. **No fabricated mechanisms.** Every annotation carries a `basis` that is
   one of: a section of a checked-in assessment document, engine metadata
   recorded at runtime in `pe_meta.json`, a GitHub issue, or a measured
   diagnostic in this repo's data. If a claim about how either model works
   can't cite one of those, it doesn't ship.

## The diagnosis stage

Input: comparison rows with status `comparable`/`constructed` beyond
tolerance (the app's Divergences tab is the human view of the same queue).

Each divergence gets classified as exactly one of:

| class | meaning | fix artifact |
|---|---|---|
| `pe_gap` | our eligibility encoding, data, target surface, or take-up seeding is wrong/missing | PE issue + PR sketch (parameter/variable/target) |
| `external_model_issue` | the external model's construction looks wrong | open-source external → upstream issue/PR; closed-source (ATTIS) → comparison memo |
| `concept_mismatch` | the numbers measure different things | new/updated annotation in `annotations.json` |
| `data_vintage` | period or data-year difference explains the delta | annotation; optionally a matched-year re-run |

Operating rules for the agent stage:

- Frame prompts as defensive audits of our own model first ("what would make
  our number wrong?") before touching the external's methodology.
- Grind work (per-divergence investigation across engine code, parameters,
  admin sources) is dispatched to worker agents; the main loop only
  adjudicates classifications and owns anything that becomes an outward
  artifact (issue text, upstream report).
- A classification must name its evidence: the engine file/parameter, the
  admin series, or the assessment section it rests on. Unevidenced
  classifications stay open.
- Every classified divergence lands back in the dataset (a `diagnosis` field
  on the row) so the app can show it — the queue and its resolutions are the
  same page.

## Adding source N

1. `sources/<id>/`: fetch raw data, write `source.json`, write the adapter to
   the tidy schema, seed `annotations.json` with known concept deltas.
2. Extend the counterpart mapping in `build_comparison.py` (or, when a source
   needs new PE metrics, add emission blocks to `compute_counterparts.py`).
3. Run the pipeline; the app picks up new sources from the data with no UI
   work beyond labels.
4. Run the diagnosis stage on the new divergence queue.

### Built after Urban

- **FNS state SNAP participation rates** (`sources/fns-snap-rates/`, lane
  `fns-snap-rates`, issue #2): a PDF table adapter with an
  independent-recompute QC (every published rate is rebuilt from its
  published parts), claims through `scorecard_db/ingest_fns_snap_rates.py`,
  and PE counterparts from `pipeline/campaign_us/fns_snap_rates.py`. FNS
  counts only federal-rules eligibility, so the counterpart runs in a
  BBCE-off world (`is_tanf_non_cash_eligible` forced False) and averages
  the twelve months. The rate's numerator class is a calibration target;
  the eligible count is the held-out signal.
- **IRS/Census EITC participation** (`sources/irs-eitc-participation/`,
  lane `nta-eitc`, issue #2): the ACS-based State table (TY2014-2022) and
  the CPS-based national series (CES-WP-24-75). The QC checks the current
  table against its May 2024 edition cell for cell and recomputes the
  Census paper's non-claimants and unclaimed dollars from its rates.
  Counterparts come from `pipeline/campaign_us/irs_eitc_participation.py`
  (eligibility = take-up and filing forced on). The relationship is
  source-keyed in `relationships.us_source_relationship`: us-6.2.1 targets
  SOI State EITC claims by number of children, so the rate's numerator is
  consumed; eligibility is held out.

- **Census STC State income tax collections** (`sources/census-stc/`, lane
  `census-stc`, issue #176): item T40 for 44 jurisdictions, FY2023-FY2025.
  The QC checks the US column against the 50 States on all 25 items. The
  counterpart is each State's own `<st>_income_tax` (the State government's
  tax, as Census counts it), from `pipeline/campaign_us/census_stc.py`;
  `program` carries that name, so App v3 links a State's reform only to
  that State. FY2023 is a us-6.2.1 calibration target (`consumed_as_target`).
  Collections are administrative outturns, staged as claims by decision on
  #176, a departure from the boundary rule below.
- **California fiscal notes** (`sources/ca-fiscal-notes/`, lane
  `ca-fiscal-notes`, issue #4): FTB's revenue estimates for the young child
  tax credit bills AB 397 and AB 1690, as restated in the Assembly Revenue
  and Taxation analyses (ftb.ca.gov refuses scripted fetches). The adapter
  parses each bill's age schedule, and a test checks the PE reform
  (`ineligible_age` year by year, `pipeline/campaign_us/ca_fiscal_notes.py`)
  encodes it. A fiscal year compares with the tax year filed in it. Claims
  use the registry's `ca_fiscal_note` source; the lane owns only its own
  rows (source model `ftb_revenue_estimate`).
- **State legislative tracker, 2026 state bills** (`sources/tracker-state-bills/`,
  lane `tracker-state-bills`): every state bill PolicyEngine's state
  legislative tracker scored in 2026 (73: 45 published, 28 in review),
  against each bill's fiscal note and outside analyses as the tracker
  stores them. The raw file is a read-only snapshot of the tracker's
  research, reform_impacts and validation_metadata rows; `curation.json`
  reads every stored figure, staging 54 estimates (fiscal notes as
  `<st>_fiscal_note`, governors' and revenue departments' figures as
  `<st>_executive`, sponsors' and caucuses' as `<st>_legislature`, think
  tanks by name) and giving each other figure its reason (the tracker's own
  arithmetic, PolicyEngine's own estimate, an analog bill, a level). The
  adapter checks every verbatim against its field and that every dollar
  figure is accounted for. A bill whose fiscal note the tracker does not
  store gets a fiscal-note claim without a value, so all 73 appear. Seven
  fiscal notes were read against the linked documents (six match; South
  Carolina's stored figure is not in its statement). Counterparts come from
  `pipeline/campaign_us/tracker_state_bills.py`, run on Modal by
  `modal_run.py`: each bill's stored reform against those of its stored
  baseline_params that differ from current law, on policyengine-us 2.2.1
  and the state's slice of the ACS local-area release #278 scores state
  reforms on (slice digests checked against #278's; current law reproduces
  its Georgia and Kansas totals). The tracker's own stored estimate stays as
  an earlier result. Bills whose stored reform no longer scores the bill on
  2.2.1 (Georgia's bracket-rate encodings, South Carolina's enacted H.4216,
  an inert Rhode Island switch, two bills whose stored worlds contradict
  their provisions) are `not_computed`, each with its reason.
- **State legislative tracker, approved bills from 2027**
  (`sources/tracker-state-bills-2027/`, lane `tracker-state-bills-2027`):
  each state bill the tracker approves (its review PR merged, so
  `research.status = 'published'` and `approved_at` set) and scores, except
  the bills the 2026 snapshot holds, which stay in `tracker-state-bills`.
  `.github/workflows/tracker-state-bills-pr.yml` pulls them daily after the
  tracker's pipeline: a fetch job reads the tracker read-only through
  Supabase's REST API (repository secrets `TRACKER_SUPABASE_URL` and
  `TRACKER_SUPABASE_ANON_KEY`, standard library only,
  `scorecard_db/sync_tracker_state_bills.py`); a build job with no secret
  stages each new or changed bill in a dated raw snapshot, rebuilds the
  feeds and runs CI's checks; a propose job re-stages the records with
  main's code, checks the build's commit changes only that snapshot, its
  pin and derived data, and opens the pull request with the organisation
  App's token, as `uk-replay-results.yml` does. Each
  `validation_metadata.comparisons` row (the tracker's contract, section 3)
  becomes a claim with its tier, kind and source; rows of kind `scorecard`
  are this repository's own claims for other bills and are not staged. A
  bill with no fiscal-note row gets a fiscal-note claim without a value.
  PolicyEngine's value is the tracker's published estimate, the figure the
  bill's App v3 report shows, recorded with the engine and dataset the
  tracker stored, as the 2026 lane keeps the tracker's stored estimate; a
  re-scored bill keeps its earlier estimate in the claim's history. A
  multi-year row is staged but not compared (`not_computed`), and a row for
  another year than the estimate's is `concept_mismatch`. Re-scoring these
  bills on the scorecard's pinned Modal environment is not done yet.
- **Tax Foundation CTC expansion options** (`sources/tax-foundation-ctc-expansion/`,
  lane `tax-foundation-scores`): the 4 December 2026 piece scoring six
  child tax credit options from 2027 (ARPA amounts, not indexed and
  indexed; current-law credit fully refundable; refundability from the
  first dollar; no refundable cap; the last two combined). The adapter reads
  Table 1 (conventional revenue, 2027-2036 and the total) and Table 3 (2036
  percent change in after-tax income by quintile) into the harvest's own
  Tax Foundation row schema, so `scorecard_db/ingest_tax_foundation.py`
  stages them beside the harvest, one policy world per option; 21
  distribution cells printed as "<+0.05%" or "<-0.05%" bounds are staged
  suppressed.
  Table 2 (GDP, wages, jobs) is macroeconomic and not staged. Counterparts
  come from `pipeline/campaign_us/tf_ctc_expansion.py`, one simulation per
  world and year, run on Modal by `pipeline/campaign_us/modal_run.py` on
  us-6.2.1, staged in `sources/campaign-20261204/us/` and attached by
  `ingest_campaign` (family `tf`). A test checks the reforms encode the
  page's Table 4, and the run checks PE's current law against Table 4's
  reference column before writing a row.
- **JCT tax expenditures, FY2026-2030** (`sources/jct-tax-expenditures-2026/`,
  lane `jct-reform-scores`): JCX-56-26 Table 1 for 25 individual income tax
  lines, FY2026-2030 and the printed 2026-30 total, plus six
  adapter-derived charitable sums (PolicyEngine prices the three charitable
  lines only as one joint repeal of its two charitable deductions). The PDF
  adapter reads a vendored page extract that a test re-extracts from the
  PDF. Its QC checks each line's label and budget function, Corporations +
  Individuals against the printed total within 0.2, footnote [2]'s outlays,
  and that the provisions that end read `---` where expected with an
  FY2029/FY2028 ratio between 0.2 and 0.3. That ratio is consistent with
  the family's fiscal-year split but cannot verify JCT's own weights.
  `scorecard_db/ingest_jct.py` stages the claims (metric
  `tax_expenditure`), all held out. `scorecard_db/relationships.py` names
  the eleven lines us-6.2.1 calibrates at their CY2024 JCX-48-24 values
  (`JCT_TE_CALIBRATED_CY2024`), and each claim's basis says whether its line
  is one of them, a donee part of the charitable aggregate, or neither.
  Counterparts come from `pipeline/campaign_us/jct_tax_expenditures.py`:
  one static world for each of 22 lines and one joint world for the three
  charitable lines, TY2025-2030, run on Modal on
  us-6.2.1, converted to fiscal years as 0.25 x prior TY + 0.75 x TY,
  staged in `sources/campaign-20261210/us/` and attached by
  `ingest_campaign` (family `jct`). The run stops if PE's current law
  disagrees with JCT's on when the OBBBA deductions end.
- **Tax Foundation childless EITC options** (`sources/tax-foundation-arpa-eitc/`,
  lane `tax-foundation-scores`): the 15 December 2026 piece scoring two
  ways to restore ARPA's 2021 childless EITC from 2027 (2021 dollar
  amounts, and amounts indexed from 2021; both indexed from 2028). The
  adapter reads Table 1 (conventional revenue, 2027-2036 and the total) and
  Table 3 (2036 percent change in after-tax income by quintile) into the
  harvest's Tax Foundation row schema, one policy world per option; 8
  distribution cells printed as "Less than +0.05%" are staged suppressed.
  Table 2 (GDP, wages, jobs) is general-equilibrium output and not staged.
  Counterparts come from `pipeline/campaign_us/tf_arpa_eitc.py` (childless
  EITC parameters only, Table 4's 2027 values grown on the engine's
  `gov.irs.uprating` index, and ARPA's 2021 age rules, with a current-law-ages
  sensitivity quoted in annotations), run on Modal on us-6.2.1, staged in
  `sources/campaign-20261215/us/` and attached by `ingest_campaign` (family
  `tf`). Tests check the reforms encode Table 4; the run checks PE's 2026
  current law against the page and records PE's 2027 and 2036 values beside
  Table 4's reference column.
- **US student loan payments** ([lane documentation](../sources/student-debt-payments/README.md)):
  printed monthly bills for stated households. The adapter joins case facts
  to publication and rule references. `pipeline/compute_student_debt_payments.py`
  runs household simulations with source-year poverty guidelines.
  `scorecard_db/ingest_student_debt_payments.py` compares at the printed
  precision, attaches diagnoses and stages held-out claims. Population
  figures remain in the lane's documentation as `not_computed`.
- **ASPE Welfare Indicators, Indicator 4** (`sources/aspe-welfare-indicators/`,
  lane `aspe-welfare-indicators`): TANF families and SSI adult units
  (TRIM3) and SNAP households (FNS series), participation among the
  eligible. The QC recomputes every rate from its counts and checks the
  24th and 25th editions cell for cell. SNAP participating households are
  program-operations counts and are dropped (boundary rule). TANF take-up
  is seeded from this table, so the TANF rate is `seed_source`; PE's TANF
  counts are any-time-in-year (State programs mix periods) and are marked
  `concept_mismatch`.
- **CBO publication 61367, P.L. 119-21** (`sources/cbo-pl119-21/`, lane
  `cbo-cost-estimates`): period-window claims vs CBO's January 2025
  baseline (registered as `cbo_january_2025_baseline`, because CBO
  published after enactment). The distributional letter's figure data
  gives 100 decile cells (four channels and the net effect, dollars and
  percent of income, 2026-2034 annual averages). The SNAP supplement
  gives 15 statements on sections 10102-10105, each read from its
  verbatim sentence. The QC adds the channels to the net effect, checks
  the letter's quoted deciles against the workbook, and adds section
  10102's groups to its total. Claims flow through
  `scorecard_db/ingest_cbo.py`; no PE counterparts yet.
- **CBO budget options, December 2026** (`sources/cbo-budget-options-2026/`,
  lane `cbo-budget-options`): "Options for Reducing the Deficit: 2027 to
  2036" (publication 62259). Every alternative of options 16, 37, 38, 39,
  40, 42, 45, 48 and 49: fiscal years 2027-2036 and the printed 2027-2031
  and 2027-2036 totals, 240 claims. The PDF adapter reads a vendored page
  extract that a test re-extracts from the PDF. A second test re-reads
  every number with pypdf, and the adapter checks the years add to the
  totals. Claims go through `scorecard_db/ingest_cbo_budget_options.py`,
  which the harvest step runs. The lane is its own: an options menu, CBO's
  February 2026 baseline updated through June 10, and computed counterparts,
  where `cbo-cost-estimates` holds publication 61367's estimates for
  enacted law on the January 2025 baseline. `_harvest_lane` routes the
  `cbo_options_2026_*` worlds to it, and the reform-validation registry's
  one option from the December 2024 edition (`federal.cbo_rates_plus_1pt`).
  Counterparts come from `pipeline/campaign_us/cbo_budget_options.py` on
  us-6.2.1, run on Modal: one simulation per world and tax year. The tax
  options convert tax years to fiscal years (0.25 / 0.75); option 16's
  school years go whole to the fiscal year in which they end, and its
  FY2027 is not computed. Rows are staged in `sources/campaign-20261210/us/`
  and attached by `ingest_campaign` (family `cbo`, matched on CBO's
  alternative label). Alternatives the engine cannot express are staged
  `pe_gap` with the reason. A test checks the reforms against the option
  pages.
- **UK benefit uprating** (`sources/uk-benefit-uprating/`, lane
  `uk-benefit-uprating`): the CPI rate for September 2026, which sets the
  April 2027 uprating of most working-age benefits. Two claims: the ONS
  outturn (D7G7) and OBR's March 2026 forecast for 2026 Q3 (Table 1.7,
  from a Wayback copy, as obr.uk refuses scripted fetches). The ONS rate is
  an official outturn, staged as a claim by decision (2026-10-22), a
  departure from the boundary rule below. The counterpart is a parameter-tree
  read-back with no simulation (`pipeline/compute_uk_uprating_readback.py`):
  the April rise of each rate PolicyEngine-UK holds. The lane also attaches
  read-backs to the HM Treasury and Resolution Foundation uprating claims of
  other lanes, by claim_id, without editing them. Both CPI claims are
  `consumed_as_target`: PolicyEngine-UK takes ONS September rates and OBR
  determinants as inputs, so a match checks the input, not model skill.

- **The £100,000 childcare limit (UK)** (`sources/centax-childcare-100k/`,
  `sources/cbp-rates-and-wrongs/`, lane `uk-childcare-100k`): CenTax's
  Table 4.2 (static cost, two behavioural margins and net cost; three
  scenarios; 2027-28 and 2029-30) and the Centre for British Progress
  appendix (net of behaviour, 2026-27 to 2031-32). PDF adapters read a
  vendored page extract that a test re-extracts from the PDF. Counterparts
  come from `pipeline/compute_uk_childcare_100k.py` on the certified
  Microcosm UK 2023 pair: static, the three free-hours entitlements (plus
  Tax-Free Childcare for CBP) summed for people in English households.
  Each certified variant's or certified pair's
  (`data/uk/certified_pairs.json`) artifact keeps its run in the history, and a
  claim's latest result is the newest run that computed its year. Ingest
  takes an artifact only for a pair with a `verified_pairs` entry, and an
  engine or run note attaches only to the pairs its `variants` names.
  Static against static is `comparable`; net costs are `concept_mismatch`.
  PolicyEngine's published dashboard figure (on policyengine.org from 12 to
  21 October 2026) stays as an older history row, so the published miss
  stays on the page, and the central static rows carry a `pe_gap` diagnosis
  linked to microcosm#1126 (the hours-usage draw).

- **Two-child limit child poverty** (`sources/dwp-two-child-limit-poverty/`,
  `sources/rf-no-half-measures/`, lane `uk-two-child-limit-poverty`): the
  comparison policyengine-uk's docs page used to hard-code. The source rows
  are DWP's Budget 2025 note (Tables 1-4: relative and absolute low income,
  BHC and AHC, FYE 2027-2031) and Resolution Foundation's *No half
  measures*. The Resolution Foundation figures and HM Treasury's costings
  were already Autumn Budget 2025 claims, so this lane attaches results to
  them rather than minting copies. The counterparts run on policyengine.py
  6.11.0's certified Microcosm pair (`data/uk/certified_pairs.json`) through
  the managed route and that registry's preflight
  (`pipeline/compute_uk_two_child_limit_poverty.py`, on Modal or locally),
  for every concept the sources use. The relative line comes in two forms:
  each world's own median, and the median held at the with-limit world's.
  The absolute line also comes in two: the FYE 2025 line the engine serves,
  and a constructed FYE 2011 one. When a source leaves its convention
  unstated, a result is `comparable` only if the two readings differ by no
  more than half the source's rounding unit.
  `pipeline/decompose_uk_two_child_limit_poverty.py` runs an engine x data
  grid to measure how the September 2026 estimate became October's, and
  splits the engine step by policyengine-uk release.

- **Pre-publish comparables** (`sources/analysis-<country>-<slug>/`,
  lanes `analysis-comparables-uk` and `-us`; docs/COMPARABLES.md): one
  directory per recorded UK or US analysis. It holds search logs, staged
  external figures, the analysis's own pinned figures, and explanations or
  tracking issues for gaps over the threshold. `scorecard_db/comparables.py`
  validates the records and writes `data/comparables/index.json` for the
  proposed app-v2 (#1380 there) and newsletter (#29 there) gates.

### Staged for Chronicle, not claims

Administrative outturn tables (caseloads, units, spending) are calibration
material under the 2026-08-02 boundary ruling (issue #6). They are parsed
and QC'd like any source, then written to `data/ledger/*_admin_outturns.jsonl`
with deterministic fact ids and the consuming pin (if any), never to
`external_scores`.

- **HUD Picture of Subsidized Households** (`sources/hud-psh/`, lane
  `hud-psh`, stage `cataloged`): 10,398 State and U.S. facts for 31 Dec 2024
  and 2025 in `data/ledger/us_admin_outturns.jsonl`, written by
  `scorecard_db/ingest_us_admin_outturns.py`. us-6.2.1 has no housing
  targets, so `consumed_by` is null.
- **SNAP QC household characteristics, FY 2023** (`sources/snap-qc-characteristics/`,
  lane `snap-qc`, stage `cataloged`): Tables B.1-B.2 by State — households,
  participants, benefits, and the caseload's average size, income,
  deductions and certification period (540 facts). The QC rebuilds B.2's
  household size and benefit from B.1's counts. us-6.2.1 targets FY 2024
  households and benefits but no person counts — the gap behind the FNS
  lane's 2.7 people per participating SPM unit (QC: 1.9).

### Designed-for future sources (not yet built)

| source | comparison unit | adapter shape | notes |
|---|---|---|---|
| TAXSIM (NBER) | record-level tax liability | run policyengine-taxsim on shared records; rows = aggregate match rates + named mismatch clusters | open source → upstream PRs possible; policyengine-taxsim already exists |
| SNAP QC | caseload composition | distributional rows (shares by hh type/income band) | needs a composition metric family |
| ASPE welfare indicators | TANF/SSI recipiency rates | direct table adapter | TRIM3-based — same family as Urban's TANF seed source |
| Census SPM reports | poverty rates by state/group | direct table adapter | anchors the poverty side independently of Urban |
| CBO / JCT scores | reform deltas (revenue/outlay) | per-provision adapter; needs a "reform" dimension added to the schema (`reform` column, null for baseline sources) | compares deltas, not levels |
| EUROMOD / UKMOD | UK/EU program aggregates | same schema, `country` column promoted from constant to key | requires policyengine.py UK managed sims |

Schema evolution implied: `country` and `reform` columns (constant today),
and a `composition` metric family for QC-style shares. Nothing else changes.

## Repo conventions

- Private-first; flip public only deliberately.
- `data/` artifacts are committed — the scorecard is a provenance artifact,
  and CI can re-derive them.
- App: bun + vite + react on the `@policyengine/ui-kit` shell (shared
  PolicyEngine header/footer, tokens, primitives). Views: Overview (landing),
  Comparison (`?view=scorecard`), Divergences, Reform validation, Gaps,
  Method; one country selector scopes every view. Sentence case;
  counts/rates formatted centrally.
