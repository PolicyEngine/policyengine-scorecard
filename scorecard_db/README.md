# scorecard_db

The Scorecard database: external model scores with provenance, including scores
awaiting a PolicyEngine counterpart, in one reform-keyed SQLite file.

## Design (Max, 2026-08-01)

- **Reform-keyed.** Every row references the policy world it scores:
  `baseline` (current law) for level validation, a PolicyEngine parametric
  reform for score validation, an Axiom rulespec reference reserved. A level
  is a score of the null reform — modes 1 and 2 share one table.
- **Microcosm-targets shape.** Row = `ledger_fact` (a Chronicle
  `validation_comparator` fact id once cataloged; inline publication
  provenance until then — legacy `ledger` field/path names are frozen) + closed-vocabulary `metric` / `unit_concept` /
  `time_basis` + an open `conditions` mapping (geography, program, subgroup,
  methodological `variant`, `rate_unit`, …). Adapters fail loudly on
  anything unmapped.
- **`calibration_relationship` mandatory** (`consumed_as_target` /
  `seed_source` / `held_out`). Published validation comparisons use held-out
  rows only.
- **History, not state.** `pe_results` keeps every computation (engine
  version × certified data bundle × run); the `comparisons` view joins each
  claim to its latest result. Re-scoring on a new certified artifact appends.
- **Mission control.** `lanes` tracks live stage per source×area lane
  (registered → cataloged → ingested → computed → diagnosing → published →
  regressed); `diagnoses` records adjudications with action links.

## Use

The database is a DERIVED artifact and is not committed: build it from
the vendored sources (all inputs live in this repo; ~4 seconds,
deterministic — CI verifies two builds agree on a logical content hash).

```bash
PYTHONPATH=. python -m scorecard_db.build_db data/scorecard.db
PYTHONPATH=. python -m pytest tests/ -q
```

`build_db` is from-scratch only (it refuses to overwrite — delete the
old file first; nothing is lost, it is derived). Plain `pytest` also
works from a fresh clone: a pytest configuration hook builds the database
before collection when it is absent. Individual ingest modules (`ingest_urban`, `ingest_platform`,
…) remain runnable one at a time against an existing database, in the
dependency order documented in `build_db.py`. Each main commit's CI run
keeps the database it built and tested as its `scorecard-db-<sha>` artifact
for 30 days, and `.github/workflows/publish-db.yml` then publishes it to the
`scorecard-artifacts` Supabase storage bucket as `<sha>.db.gz` and
`latest.db.gz`. Every publish since 6 October 2026 has failed (the storage
host no longer resolves), which the workflow reports as a warning; the last
upload that worked was on 28 September.

```python
from scorecard_db import ScorecardDB

# after build_db (opening a missing path creates an EMPTY db,
# which the from-scratch builder then refuses to overwrite)
db = ScorecardDB("data/scorecard.db")
db.comparisons(program="snap", geography="US", held_out_only=True)
db.coverage()
```

## 2026-08-02 harvest population

Second population: the overnight seven-source harvest — 12,401 claims
(JCT 6,771 · Budget Lab 1,229 · CPSP 1,033 · TPC 1,057 · CBO 931 · PWBM
717 · Tax Foundation 663) from staging vendored at
sources/harvest-2026-08-02/ (claims + sha256 manifests + notes; raw
downloads stay outside the repo, pinned by the manifests). Run
everything with:

```bash
PYTHONPATH=. python -m scorecard_db.ingest_harvest data/scorecard.db
```

Schema decisions this population forced (COLLATION worklist):

- **Metric/UnitConcept extensions** for the recurring proposed metrics:
  pct_change_after_tax_income (PERCENT, 0–100 scale), avg_tax_change_usd
  and avg_change_after_tax_income_usd (USD_PER_TAX_UNIT for TPC,
  USD_PER_HOUSEHOLD for PWBM — the denominator split is load-bearing),
  share_with_tax_cut, primary_deficit_change, tax_expenditure (reserved
  for JCX-45-25), poverty_count, and the CBO baseline-detail families
  (IIT walk + program benefit statistics).
- **Period ranges**: ten-year-window claims carry period_start /
  period_end with `period == period_end` and
  conditions["window_kind"] ∈ {total, annual_average}; single-year claim
  ids are unchanged (the window keys enter the hash only when set).
- **policy_ref reforms**: named external policy worlds
  ({"policy": slug, …}) pending PE encoding, with non-current-law
  baselines as ReformRef.baseline descriptors (TCJA extension, JCT
  current policy, TPC current-law + Senate Title VII, …), mirrored to
  conditions["baseline_policy"]. Descriptors stay minimal so identical
  worlds share a reform key across sources — JCX-35-25 / TPC
  T25-0229/0236 / TF's enacted-OBBBA page all key to
  obbba_enacted_title_vii, and the JCX-30/31 manager's-amendment twins
  share a slug and differ only in baseline.
- **Conditions vocabulary** standardized in models.STANDARD_CONDITIONS
  (income_group/income_axis/income_concept, scoring, baseline_policy,
  option, statistic, window_kind, month, data_vintage).
- Deliberate exclusions, tallied in lane notes: TPC's 468
  tax-benefit-family rows (beyond the validation vocabulary).
  T26-0009's original 48 rows (staging defect verified against the
  workbook) were replaced by a coordinate-pinned per-sheet re-parse —
  135 rows, race as conditions["subgroup"] — via
  sources/harvest-2026-08-02/tpc/reparse_t26_0009.py. Same-statistic
  republication twins (68) are merged with rounding-consistency
  assertions; see sources/harvest-2026-08-02/VALIDATION.md for the
  artifact validation.

First population: Urban SotSN — 30,004 claims (24,717 published values).
`calibration_relationship` is assigned per (program, metric) from the
certified build's documented target surface and seeds
(`scorecard_db/relationships.py`), never defaulted: SNAP/SSI participation
and refundable-CTC counts are `consumed_as_target`, TANF participation is
`seed_source` (ASPE/TRIM3), everything else `held_out`. PE results: the
interchange's 678 totals (run `sotsn-first-cut`) plus the platform's 7,912
subgroup × state grid (run `platform-grid-2024`, with the real status
taxonomy and annotation ids); the `comparisons` view serves the latest per
claim. Counterfactual worlds use the `policyengine_us_inputs` framework —
input-override descriptors (forced take-up flags), not parametric reform
paths, because no such parameters exist in the engine.

## 2026-08-03 population: Microcosm reform-validation registry

Third population: the per-release external-checks registry previously
rendered as calibration-diagnostics' "External checks" tab (being retired
in favor of this scorecard). 205 claims + 675 per-release pe_results from
five certified releases (f0af251 through Build O), vendored at
sources/populace-reform-validation/raw/:

```bash
PYTHONPATH=. python -m scorecard_db.ingest_reform_validation data/scorecard.db
```

What it adds that the other populations don't: **regression history** —
each artifact was computed at its release's exact engine pins
(ENGINE_VERSIONS, with per-row overrides the artifacts document about
themselves), so long-lived claims carry one pe_result per release — and
exactly one: repeal constructions whose benchmark duplicates the direct
level are dropped — and drift across releases is queryable. The OBBBA
suite mints no claims of its own: its results attach to the harvested
JCX-35-25 provision claims (canonical per issue #15), both the FY2026 and
FY2027 ones, with the release's scoring mode (stacked_chained for f0af251,
whose own totals chain; isolated for l0-refit; jcx_stacked from buildi on)
in the pe_construction. Claim periods key the year the claim describes,
parsed from each benchmark's window (fiscal-note FY2028 claims are 2028,
SOI TY2023 is 2023, Census 3-year averages carry period_start/period_end);
anything not identical to PE's single-calendar-year computation is
status=constructed, and rows the artifacts flag as measuring a different
concept (UT's claimed-vs-capped CTC) are concept_mismatch. All parsing
and validation happens before any write, and the replacement (deletes,
claims, results, lane) is a single transaction — a failed re-ingest, at
any point, leaves the DB untouched. First rows on the reserved TAX_EXPENDITURE metric
(JCX-48-24 / Treasury / the jct.tax_expenditures.* calibration targets,
the latter consumed_as_target). Census state SPM rows land as held_out
POVERTY_RATE claims per the poverty-holdout doctrine. Scored rows key off
policy_ref descriptors ({"policy": <registry row id>}) until Microcosm's
payload embeds the executable reform dicts (microcosm #606). Every claim
this ingest mints is marked publication.registry =
"populace_reform_validation" — that marker is the idempotency contract
(re-ingest deletes and recreates exactly these claims, never the harvest
claims it attaches results to).

Country dimension (#62): the ingest is parameterised, not forked —
`ingest(..., country="US")` is the default; every minted claim carries
`publication.country` (claim ids are unchanged: publication is outside the
claim-id hash). The `COUNTRIES` map declares the UK lane (raw_uk/ dir,
`populace-uk-rv-` run prefix, `populace_uk_reform_validation` registry
mark, GBP claims) with a deliberately **empty** release map: the first
`reform_validation.json` a managed Microcosm UK run produces adds its
release_manifest.json pin there. Non-US artifacts use the country-neutral
categories `Reform` / `Program actual` with an explicit `jct.publisher`
(the US category→publisher inference never runs for them). Replacement
scope is per country — run prefixes are disjoint by test, so one country's
wholesale replace cannot delete another's rows.

**Per-release automation** (`tools/reform_validation/`, re-homed from
calibration-diagnostics #112 per issue #15 call 3). The scheduled workflow
`.github/workflows/reform-validation-backfill.yml` keeps this population
current without hand-running the producer: on a tick it checks whether the
current build of the Hub's default release line (`releases.json`) already
has a `raw/<id>.json`; if not, it spawns the producer on Modal
(`modal_backfill_app.py` drives `backfill.py` in a 64GB container at the
release's exact engine pins — the sim no longer fits a GitHub runner), and on
a later tick harvests the artifact, `register_release.py` lands it under
`raw/` and adds it to `source.json`, and `build_db` plus `export_populations`
regenerate the feeds it moves. A new release needs no code edit:
`backfill.py` stamps the release-manifest versions into the artifact's
`engine` block, which `_base_engine` reads when the release isn't in
`ENGINE_VERSIONS`. It also stamps `obbba_scoring_mode` and an `_attestation`
block, and the ingest refuses a non-pinned artifact whose mode is missing or
unknown or whose attestation is absent, malformed or inconsistent with the
artifact — there is no default. The liveness-checked spawner
(`spawn_or_wait.py`) records the Modal call id on the Volume, re-spawns dead
runs (resuming from checkpointed batch partials) and stops after three
spawns of one release, failing the tick. The workflow opens a PR for review
rather than auto-merging, because a new release brings a new engine pin and
shifts the exact-count ingest tests — a human confirms the DB delta and
updates `tests/test_reform_validation_ingest.py`'s corpus counts and
`tests/test_campaign_ingest.py::test_full_attach_on_committed_db`'s
per-claim count before merging. Requires `MODAL_TOKEN_ID` /
`MODAL_TOKEN_SECRET` repo secrets.

## 2026-08-20 population: OBR published policy effects (UK)

Fourth UK population and the external half of the Macro entry point
(issue #55): 266 claims from OBR's own published estimates of what
fiscal policy does to the ECONOMY, harvested by
`sources/obr-policy-effects/adapter.py` and ingested by
`ingest_obr_policy_effects` (chain position: after `uk_deductions`,
before the campaign attaches).

```bash
PYTHONPATH=. python -m scorecard_db.ingest_obr_policy_effects data/scorecard.db
```

Four families on four new metrics — `gdp_level_effect` (151),
`cpi_inflation_effect` (36), `supply_side_impact` (19) and
`decisions_effect_on_borrowing` (60). The first and third are
deliberately distinct metrics: a package's effect on the actual-GDP path
is not one measure's supply-side scoring, and
`decisions_effect_on_borrowing` (PSNB) is likewise kept apart from
`revenue_change` and `cash_requirement_change` (PSNCR).

**Units.** Three of the four quantities look like "percent" and are not
one thing, so each carries its own unit concept:
`percent_of_real_gdp` (a deviation in the LEVEL of real GDP),
`percentage_points` (the AB2025 package's effect on CPI inflation) and
`percent_of_potential_gdp` (briefing paper No.10's supply-side
scorings); borrowing is `gbp`. The mapping is validate-THEN-map: the
adapter's staged unit label must equal the one the metric carries or the
ingest raises, so a mislabeled row can never be stored as a different
quantity.

**Baselines.** These claims are NOT scored against `current_law`. OBR
measures a package as a deviation from that EFO round's PRE-MEASURES
forecast — a distinct named world per round — and briefing paper No.10
chapter 2 splits the counterfactual KIND further: tax and welfare
measures against a legislated-parameter counterfactual, DEL and
regulatory measures against the pre-existing activity/spending baseline.
March 2026 Table B.1 states its own counterfactual in its title (the
November 2025 Budget forecast). Each row carries the world and kind as a
`ReformRef.baseline` descriptor with `conditions["baseline_policy"]`
mirroring it, a locator travels with the claim, an event whose baseline
does not match its round raises, and all eleven (round, counterfactual)
worlds are registered in `baselines.py`. Defaulting to `current_law`
would have let a PE result computed against current law read as
comparable.

**Publication.** Provenance is per vendored artifact, so each round's
claims carry their own release date and dated URL (2023-11-22,
2024-03-06, 2024-10-30, 2025-11-26, 2026-03-03) rather than one generic
`obr.uk/publications/` stamp — and the March 2026 rows carry the
publication date, not the Wayback capture.

All 266 are `held_out`: nothing in pe-uk-data or policyengine-uk is
fitted to a macro-effect path — they are what the Macro members get
scored against. `basis` is `forecast` on every row (its repo-wide
meaning); how the effect was scored rides in
`conditions["scoring_method"]` (`post_behavioural` | `supply_side`).

Two identity decisions this population forced:

- **`conditions["decomposition"]`.** The October 2024 workbook prints
  the AB2024 package twice — chart 2.A by expenditure component, 2.B by
  measure/channel — so both publish a `total` and a
  `demand_multipliers`. The decomposition is therefore identity-bearing,
  not provenance, and is keyed off (fiscal_event, sheet): the sheet id
  alone will not do, since C2.A is by-channel in the Nov 2023 and Mar
  2024 workbooks.
- **The supply-side horizon, per scoring round.** Briefing paper No.10's
  Table 2.1 states its year in words ("the impact on potential output in
  the fifth year of our forecast"), never as a digit — and the paper
  re-states scorings made at five EARLIER fiscal events, so "our
  forecast" is each measure's own round. `_BP10_HORIZON` resolves the
  symbol per event (2027-28 for March 2023 through 2029-30 for March
  2025); the note rides verbatim in `conditions["horizon_note"]` and
  `conditions["horizon"]` names the symbol. Period is claim identity, so
  one shared horizon would have been 19 wrong claims.

Table B.1's nested rows keep the `aggregate_level`/`parent` guard the
OBR welfare lines use, so no consumer summing borrowing effects by FY
double-counts. PE counterparts are step 3 of #55 and are not computed
here.

## 2026-09-24 population: every Autumn Budget 2025 score (UK, #136)

Twenty-five harvest families from 27 producers
(`sources/harvest-uk-ab2025-2026-09-24/`), ingested by
`ingest_uk_ab2025` (chain position: after `uk_policy_effects`, before the
campaign attaches) with a second step, `ingest_uk_ab2025.ingest_verdicts`,
after `campaign_uk`.

```bash
PYTHONPATH=. python -m scorecard_db.ingest_uk_ab2025 data/scorecard.db
```

8,194 staged rows = 6,985 claims + 1,209 tallied drops, pinned per family
in `ingest_uk_ab2025_expected.json`. The drops are decisions with written
reasons, never omissions: 342 re-published official figures (the #86
rule; their originators' rows are in the same harvest), 221 single-
household worked examples and specimen families (mode-3 material, #63),
100 categorical uncertainty ratings, 104 behavioural parameters and
non-monetary tax bases, 119 macro-fiscal aggregates (#55, tranche 4), 85
benefits-in-kind readings (#61 decides how an in-kind series is carried),
and the remainder ratios, threshold levels and single-row quantities with
no registered metric. 28 twins (one statistic printed twice by one
producer) are merged through `merge_republications`.

**Three retrieval axes on every claim.** `source` is the producer;
`conditions.measure_key` is the key in `data/uk/ab2025_measures.json`
(shared across producers, so the two-child measure's rows from HM
Treasury, the OBR, the IFS, RF, JRF, IPPR and CPAG join on one reform
key per baseline world); `conditions.fiscal_event` is `autumn_budget_2025`.
`conditions.benchmark_class` is set on every row — the first UK use of
the cross-model epistemics ruling — and the Fabian Society's four
PolicyEngine-computed rows are `same_assumptions`.

**The verdict on the row.** Every keyed claim carries the registry's
`pe_expressibility`, and a `not_expressible` one carries `pe_missing` and
`action_link` (the ONS ETB pattern). The verdicts step then writes, for
each such claim, a `pe_results` row with status `pe_gap` (no value, the
certified pin as engine and bundle, the registry's `why` and name search
as annotations) and a `diagnoses` row of class `pe_gap` carrying the
link, so `SELECT COUNT(*) FROM comparisons WHERE pe_status='pe_gap' AND
action_link=''` is zero by construction. Expressible and partial measures
have no result row until the tranche-3 run attaches one.

**Units and metrics minted** (recurring across producers only):
`affected_count` / `affected_share`, `average_tax_change`,
`share_no_change`, `energy_bill_change`, `revenue_share`; units
`properties` and `estates`.

**Visibility.** Every national-grain claim sets
`publication.publish_without_result` so it reaches the page before a
counterpart exists; the 2,991 constituency-grain Tax Policy Associates
rows stay in the DB and out of `populations.json` until a constituency
view exists.

**Worlds.** Fourteen producer-defined counterfactuals quoted in the
harvest as `proposed_baseline` are registered in `baselines.py` and mapped
by their opening words in `_PROPOSED_BASELINE_PREFIXES`; a row on an
unregistered world raises rather than defaulting to current law (#13).


### Tranche 3 (2026-09-25, revised 2026-09-28): PolicyEngine counterparts on the certified bundle

Run `campaign-20260925-uk-ab2025` (`pipeline/compute_uk_ab2025.py`, policyengine-uk
2.89.2 on `populace-uk-2023-dd68c73-4aa4b14-20260619T023711Z`, sha256 `f17306cc…`
checked before every simulation; calendar years 2026–2030 proxy FY 2026-27 to
2030-31; static, no behavioural response): 40 measures × 5 years = 200 artifacts
under `results/uk/ab2025/`, plus `RUN_MANIFEST.json` (`certified_dataset_sha256`,
the executed measures, the 24 expressible measures the runner refused with the
reason for each, the two aliases, and every artifact's digest).

Three constructions execute. A reversal simulates the pre-Budget world
(`pe_baseline_modifier`) against current law; a forward delta simulates current
law against the delta; a measure carrying BOTH outside a reversal
(`delta_on_modified_baseline`) simulates both worlds, the modifier as the
baseline and the delta as the reform, one simulation alive at a time. The
announced threshold freeze is the last kind: at the pin the income tax
thresholds are frozen to 2031 but the NI thresholds are not, so its IT legs are
reversed and its NI legs applied (the pre-Budget world pins the class 4 limits
in 2027-28, which pre-Budget law froze and the engine uprates); the two packages
that contain it, and the two-year option scored on the same pre-Budget world,
execute the same way.

Two guards run before every run, in `--dry-run`, and in CI (`--guards`, in the
baseline-probe workflow, against the pinned engine). `world_coverage_gaps`
(engine-free): a year-keyed world that stops before the run ends reverts to
current law there and would assert a zero, so every executed world must cover
the run unless the registry records `effect_ends_fy` (it caught the plan-2
student loan freeze, whose pre-Budget world stopped at 2029 while its effect
runs on). `reversal_delta_mismatches`: a reversal never executes its
`pe_reform_delta`, so the delta must be current law at some date of its window
(deliberately some date: current law may uprate the announced level later in
the window), or it is a reform leg the reversal would drop and the run refuses
(it caught the threshold freeze's NI legs).

`pipeline/stage_uk_ab2025.py` derives `results/uk/staged_ab2025/ab2025_counterparts.jsonl`
from those artifacts against the built database — 1,008 counterparts on 23
measures, every row `constructed` (the claim's own baseline and the executed
pre-Budget world named in the annotations, with the period proxy and the sign
orientation). A measure whose reform world equals its baseline world in EVERY
year of the full run is inert — the lever did not bite on the certified engine
and data — and its claims are tallied, never attached as zeros (four measures:
the UC rebalancing switch, the triple lock, the LHA freeze and the rail fare
index; 99 claims). Identical worlds in any single year assert a zero only when
the year is before the measure's RECORDED commencement (`commences_fy`, from the
HM Treasury Table 4.1 title, with its source): 88 rows attach as `not yet in
force`; identical worlds in a year the measure is in force assert nothing (8
claims, the savings measure's 2026-27, whose starting-rate leg is in force but
not constructed). A year the registry marks non-comparable (`non_comparable_fys`:
the student loan freeze's 2026-27 loan-book revaluation) is never answered (2
claims). Where a measure's head moved while `gov_tax` and `gov_spending` did
not, the aggregates do not carry that head and the exchequer effect is read from
the head itself (`HEAD_SIDE`: student loan repayments a receipt, the Scottish
child payment an outlay; 5 rows); a head with no recorded side is unanswerable.
Every claim not answered is counted in `STAGING_TALLY.json` (by reason, overall
and per measure) and listed, one line per claim, in `STAGING_UNANSWERED.jsonl`
(5,691 lines: 3,318 sub-national, 1,133 on a fiscal year or measure without an
artifact, 442 without a fiscal year, 222 owned by the OBR costings lane, the
rules above, and the metric shapes the mapper has no counterpart for yet:
`average_tax_change` 241, `affected_share` 61, `participation_rate` 45, …). The
222 claims that carry `obr_measure_key` are the OBR costings lane's: no claim
ever carries two computed answers (a fact of the built database, checked in
`tests/test_uk_ab2025_counterparts.py`).

Known engine defect, not adjusted here: policyengine-uk 2.89.2's
`ni_class_4_maximum` compares two algebraically equal amounts with a strict `>`
when Class 1 and Class 2 are zero, so float rounding decides whether Class 4 is
capped at the main band, dropping the 2% band above the upper profits limit for
0.1m–0.55m self-employed people a year from 2027. Class 4 legs of any measure
that moves the Class 4 thresholds (the threshold freeze: +£989m, +£14m, +£1,111m
in 2028-29 to 2030-31) carry that noise.

Build step `campaign_uk_ab2025` attaches the staged rows through
`ingest_campaign` (claim_id-direct, executed world stamped from the
`pre_ab2025__*` registry, deletion scoped to this run_id); the lane advancer
then reads `uk-ab2025-official` (363 claims answered), `uk-ab2025-microsim`
(631), `uk-ab2025-admin-other` (13) and `uk-ab2025-macro` (1) as `computed`.
Re-running the stager against the built database must reproduce the three
committed files byte for byte; the runner's `--resume` picks up an interrupted
run from its artifacts (one simulation at a time, `HDF5_USE_FILE_LOCKING=FALSE`).

## 2026-09-25 population: OBR-certified measure costings (UK, #54/#56)

`ingest_obr_costings` (chain position: after `uk_policy_effects`, before
`obr_pmd`) ingests the 621-row slice of the OBR Policy Measures Database
(November 2025 vintage, 552 rows, source `obr_pmd`) and the EFO March 2026
Table 3.17 re-estimates (69 rows, source `obr_efo`) that
`data/uk/obr_measure_reforms.yaml` scores. The slice is DERIVED from the
vendored harvest by `pipeline/select_obr_costings_claims.py` (25,558 rows
read = 621 selected + 24,937 outside the registry; `--check` is byte-exact),
which also writes the JSON projection of the YAML registry the build reads.

```
PYTHONPATH=. uv run --with pyyaml python pipeline/select_obr_costings_claims.py --check
PYTHONPATH=. python -m scorecard_db.ingest_obr_costings data/scorecard.db
```

Identity: every condition key is in `STANDARD_CONDITIONS`; claims key the
FY END year; `exchequer_impact` rows carry `REVENUE_CHANGE` with
`fiscal_measure = exchequer_impact`; every row names the registered world
OBR scored it against (that round's `obr_pre_measures_<event>`, or the
indexed-thresholds counterfactual for the March 2026 re-estimates) and, for
the Autumn Budget 2025 measures, the #136 registry key so the OBR leg joins
the other producers' rows on one reform key.

Results: `produce_obr_costings` (after `campaign_uk`) resolves the compute
staging `results/uk/staged/obr_costings.jsonl` to claim ids and stamps the
world PE EXECUTED (`baseline_key`: the registered pre-measure world for a
reversal on the certified world); `campaign_uk_obr_costings` attaches it via
`ingest_campaign`, which now honours a staged `baseline_key` and refuses an
unregistered one.

Ownership of overlapping measures (the #56 / #140 rule): a claim that carries
`conditions.obr_measure_key` is in the OBR costings slice and is answered ONLY by
this lane's compute (per OBR head, in OBR's conventions); every other claim on an
`ab2025__` measure is answered ONLY by the AB2025 counterparts stager
(`pipeline/stage_uk_ab2025.py`), which skips claims carrying `obr_measure_key`.
One claim, one computed answer, never two.

## 2026-10-11 population: the complete staged policy measures database (UK)

`ingest_obr_pmd` runs immediately after `obr_costings`. Together they capture
every PMD cell in the November 2025 harvest: 12,773 tax cells (2,579 measure ×
head rows) across 84 events from Budget 1970 to Autumn Budget 2025, and 11,531
spending cells (1,954 rows) across 32 events from June Budget 2010 to Autumn
Budget 2025. The partition is exact, by full staged-row identity:
24,304 staged PMD cells = 552 unchanged costings-slice claims + 23,752 new
claims (12,449 tax and 11,303 spending). The 1,254 staged EFO cells are outside
this lane. All 8,312 zero cells are retained. The workbook contains original
costings only; its Notes sheet says later revised costings are excluded. The
harvest also excludes the nominal-GDP extensions, so this population covers
the staged original scorecards rather than every populated workbook cell.

```bash
uv run python -m scorecard_db.build_db data/scorecard.db
```

Measure keys call the [inventory builder](../data/uk/events/build_inventory.py)'s
own `assign_measure_keys` function. Historical tax measures use that same
function. For the 32 inventoried events, `inventory_measure_key` and `event_key`
retain the inventory's identity; `measure_key` prefers `existing_registry_key`
where supplied. Verified `source_rows` pointers also resolve to the five replay
registries' canonical keys: 4,254 cells have a registry key that differs from
the inventory key despite an empty `existing_registry_key`. Those cells retain
both keys so future results attach to the replay's reform. Repeated workbook
rows remain distinct through their source-cell identities. All 22,215 inventory
FY cells and all 4,584 `source_rows` pointers in the five event replay registries
join to exactly one claim. The existing 552 claims retain their original
conditions, IDs, measure keys, reforms and results. For 132 frozen FY cells
across three measures, the replay key differs from the existing claim's key;
`cell_matches()` supplies that `replay_measure_key` alias alongside the inventory
metadata. The alias preserves the exact source-cell join without changing
identity-bearing conditions on those claims.

New claims copy the inventory's household scope, class, scope reason,
expressibility, readiness and missing machinery into the closed conditions
vocabulary. The 2,089 historical cells outside the inventory explicitly say
`not_yet_classified`. Outside-scope measures are scores too. Fiscal-year
periods use the year the FY ends. Spending rows preserve the Treasury's
positive-gain-to-the-Exchequer convention and identify `exchequer_impact`;
the values are never converted to spending changes.

All 84 events have registered pre-measures worlds: 78 new registrations and
six reused OBR worlds. The 52 historical Treasury events use
`hmt_pre_measures_<event>`; the 32 events from June 2010 use
`obr_pre_measures_<event>`, adding 26 and preserving the existing six. Closed
policy-effects and replay event slugs are reused. The remaining slugs follow
the inventory builder's rule: lowercase the label, replace runs of
non-alphanumeric characters with one underscore, and trim outer underscores.
New claims retain the workbook URL, archive capture, manifest SHA-256, table,
column, normalization, verbatim value, status and source-cell locator. The
unchanged costings slice is resolved to that same pinned harvest through
`cell_matches()`, which also supplies its inventory classifications.

The new lane's registry mark is `obr_pmd_all_events` and its mission-control
stage is `ingested`. Replacement is one transaction scoped to that mark;
re-ingesting preserves the database's logical content. Tests check exact
source identity, table/event accounting and Decimal GBP conservation by
event, table and head, alongside unique IDs, registered worlds, vocabulary,
FY-end periods and deterministic builds. No PolicyEngine results are created.
Claims opt into publication with `publish_without_result = True`.

The lane follows the existing costings writer's shared row helpers. To adopt
the provenance interning in [#114](https://github.com/PolicyEngine/policyengine-scorecard/pull/114),
prepare `ScorecardDB.provenance_rows(scores)`, call
`db.insert_provenance(pub_rows, reform_rows)` alongside `SCORES_SQL` within the
same transaction, then call `db.prune_provenance()` after replacing claims.
Registry deletion and base-table export queries must join `publications` by
`publication_id`; reform JSON queries must join `reforms` by `reform_key`.
The interning branch has not been tested with this lane.

The browser keeps the existing population rows in its initial feed and loads
this lane's PMD scores by fiscal event from compact, lossless shards. All scores
remain accessible. Coverage distinguishes scores with a numerical PE value,
recorded findings and scores without a recorded result, so adding unanswered
scores does not imply that a model comparison has been completed.

## 2026-10-21 population: the £100,000 childcare limit (UK)

Two costings of removing the £100,000 adjusted-net-income limit on the
working-parent childcare offers in England, with PolicyEngine's static
counterparts, from `ingest_uk_childcare_100k` (lane `uk-childcare-100k`):

```bash
PYTHONPATH=. python -m scorecard_db.ingest_uk_childcare_100k data/scorecard.db
```

- **CenTax**, Table 4.2 of "Removing the childcare cliff-edge" (September
  2026, `sources/centax-childcare-100k/`): 24 claims, the static cost, both
  behavioural margins and the net cost for three scenarios in 2027-28 and
  2029-30. The free hours only. The 12 bunching counts stay in
  `data/externals` with a tallied reason.
- **Centre for British Progress**, Tables 2 and 3 of the "Rates and wrongs"
  technical appendix (25 March 2026, `sources/cbp-rates-and-wrongs/`): 12
  claims, the net impact of abolishing the cliff on the free hours and
  Tax-Free Childcare, after behaviour, 2026-27 to 2031-32. The 60 taper
  cells stay in `data/externals`.

All claims are `revenue_change` in pounds, held out, keyed to two
`policy_ref` worlds (`measure_key` carries the same slug for retrieval
across producers), and published without a result where PolicyEngine has
none. The reason is in `publication.pe_missing`, read off the years the
certified runs computed; it sits outside the claim id, so a new run never
changes an id, and the feed shows it as `conditions.pe_missing`. The new
`scenario` condition carries CenTax's scenario.

Results come from `pipeline/compute_uk_childcare_100k.py` on the certified
pair (the default replay variant): 22 rows, `comparable` for CenTax's static
cost and `concept_mismatch` for every net figure. Each status is the one
status-setting entry of the source's `annotations.json` that matches the
row, so no status is a default. A note whose basis is the engine or a run
names the certified pairs it was checked on (`variants`) and attaches only
to their results; ingest refuses an artifact whose pair has no
`verified_pairs` entry in `results/uk/childcare_100k/construction_annotations.json`.
PolicyEngine's published dashboard figure (£0.434bn in 2027-28, on
policyengine.org from 12 to 21 October 2026) is four further result rows,
older than the certified run: the history keeps the published miss beside
the current figure. The central static rows carry a `pe_gap` diagnosis
linked to microcosm#1126 (the hours-usage draw). policyengine.py's current
certified pair, which has the fixed draw, is not yet run in this lane
(#228). See `sources/centax-childcare-100k/README.md`.

## 2026-10-23 population: the two-child limit child-poverty benchmarks (UK)

Lane `uk-two-child-limit-poverty`, registry mark `uk_two_child_limit_poverty`,
ingest `scorecard_db/ingest_uk_two_child_limit_poverty.py`. This lane moves
policyengine-uk's two-child limit validation page (corrected by
PolicyEngine/policyengine-uk#1724) into the scorecard.

- **Claims.** 123 DWP claims from `sources/dwp-two-child-limit-poverty`:
  Tables 1-4 of the Budget 2025 note, its FYE 2026 figure, and children in
  gaining households. All are held out. `baseline_policy` is `pre_ab2025`
  (DWP's baseline keeps the limit), and every claim carries
  `publish_without_result`.
- **Results.** The lane attaches 153 results. 140 come from one run on
  policyengine.py 6.11.0's certified Microcosm pair
  (`data/uk/certified_pairs.json`), computed on Modal by
  `pipeline/modal_uk_two_child_limit_poverty.py`:
  - 123 go to its own DWP claims.
  - 5 go to the Resolution Foundation *No half measures* claims of the
    `uk_ab2025` registry (480,000 and £3.5 billion in 2029-30, 330,000
    "today", the further 150,000, a three-child limit). These are matched
    one for one; none is minted twice.
  - 12 go to HM Treasury's static and post-behavioural costings,
    2025-26 to 2030-31.

  The other 13 are the September 2026 Microcosm UK 2023 answers that the
  `uk_ab2025` campaign staged for the Resolution Foundation and HM Treasury
  claims this lane took over
  (`results/uk/two_child_limit_poverty/history_ab2025_campaign_20260925.jsonl`).
  Each stays as its claim's earlier history row, and the AB2025 stager
  skips the claims this lane owns.
- **Executed worlds.** The with-limit world (registered `pre_ab2025`), plus
  current law in 2025-26 for the 2025-26 rows.
- **Statuses.** Each result's status is set by exactly one annotation, from
  the two sources' `annotations.json` and
  `results/uk/two_child_limit_poverty/construction_annotations.json`. The
  facets include a measured `spread`: whether two readings of a convention
  the source leaves unstated differ by more than half its rounding unit.
- **Order.** The build step runs after `uk_ab2025_lanes`, because it
  attaches to that registry's claims.
- **Diagnostics** (`results/uk/two_child_limit_poverty/diagnostics/`; none
  feeds a result):
  - `wrapper_pe6.10.1.json` is the lane's first run, on policyengine.py
    6.10.1's pair (`docs/uk_two_child_limit_poverty/requirements-pe6101.txt`).
    A test checks the 6.11.0 run reproduces every count, line and sum.
  - `losers.json` counts, in aggregate only, who is worse off when the limit
    goes and which variables moved. The microdata is not public, so it
    holds no household's own values. In every world and year, each loss is a
    Universal Credit award that begins and ends the household's Tax-Free
    Childcare. Benefit units whose Universal Credit "falls" fall by under a
    penny a year (float rounding).
  - `<data>_uk<engine>.json` and `bisect_microcosm_uk<v>_core3.33.3.json`
    are the decomposition's cells (`DECOMPOSITION.md`).
