# OBR costings lane progress

Updated: 2026-08-17

## State

Follow-up 9 is complete on branch `obr-costings-mode2` from
`4f6a1532e915d382f6e92f1451f819331ecd2694`. Standalone and in-run comparison
now derive the exact expected source, artifact-head, diagnostic, and mapped-total
inventory from the manifest's selected measures, years, verified claims, and
verified frozen registry before requiring a named row bijection. The registry,
claims, artifacts, staged JSONL, comparison CSV, and comparison Markdown are
all digest-bound at their publication/replay boundaries; both comparison files
are verified after writing and again before normal manifest publication or
restage restoration.

## Done

- Started Follow-up 9 by reading the complete round-8 review before inspecting
  or changing implementation code.
- Verified the checkout was clean, on `obr-costings-mode2`, and exactly at
  `4f6a1532e915d382f6e92f1451f819331ecd2694`.
- Corrected the progress boundary: comparison CSV and Markdown were atomically
  replaced but neither manifest-bound nor read-back verified, and standalone
  completeness did not yet derive its expected rows from the manifest's
  declared measure/year selection.
- Bound comparison completeness to `selected_measures`, `years`, verified
  registry snapshots, claims, artifactless snapshots, and the diagnostic rule.
  The shared production writer now derives every expected source row, regular
  artifact pair and head, diagnostic artifact, and mapped-head total before
  requiring exact `Counter` bijections with staged and final rendered rows.
- Added production `compare.main` regressions for the reviewer's three attacks.
  Removing PA/HRT 2026, appending an otherwise valid unselected Class-2 row,
  and removing the employer-NICs 2026 Income-tax head each abort before output
  while naming the missing or extra measure, year, row kind, and head.
- The interim focused OBR suite passes all 148 tests after the completeness
  change; the sole warning is the known upstream PolicyEngine-UK Pydantic
  deprecation. Python compilation, the hand-enforced 88-column check, and
  `git diff --check` pass.
- Comparison CSV and Markdown are now rendered once to canonical UTF-8 bytes,
  hashed in memory, atomically published as those exact bytes, and read-back
  verified individually and as a complete pair. Normal compute records both
  hashes and repeats the pair verification immediately before manifest
  publication; restage does the same immediately before restoration.
- Standalone rendering treats `RUN_MANIFEST.json` as read-only: it requires
  both comparison digests, rejects fresh-render drift, refuses to overwrite an
  existing mismatched output, and verifies fresh writes. Production regressions
  cover fabricated CSV status text from a mutating writer in standalone and
  normal paths plus a post-publication restage mutation before restoration.
- Restage accepts only an all-or-none legacy comparison-digest pair. Its first
  replay adds the two absent digests while preserving parsed manifest key order;
  later replays require both intended bytes to match the recorded commitment.
  Targeted normal, restage, full-selection, mutation, and mode-preservation
  cases pass; the committed fixture migration is recorded below.
- The exact default Follow-up 9 `--dry-run` passes offline with the specified
  interpreter: 26 selected measures, 215 verified source head-years across
  2024–2030, and no managed microsimulation constructed.
- The exact direct Follow-up 9 `--restage` reconstructed 13 artifacts including
  one diagnostic, 20 staged rows, and 26 comparison rows with zero managed
  simulations. Git records only `RUN_MANIFEST.json`, whose 25 keys became 27
  by adding exactly `comparison_csv_sha256` and `comparison_md_sha256`.
- All 13 artifact SHA-256 values remained unchanged. Staged JSONL remained
  `45faa64a`; comparison CSV remained `3f8fe4c1`; comparison Markdown remained
  `8c291b6b`. The migrated manifest is `003ea676`.
- A second exact production `--restage` is byte-idempotent at manifest
  `003ea676`, staged `45faa64a`, CSV `3f8fe4c1`, and Markdown `8c291b6b`, again
  reporting zero managed simulations and leaving the worktree clean.
- Final verification passes all 153 focused OBR tests and all 320 repository
  tests. The sole warning is the known upstream PolicyEngine-UK Pydantic
  deprecation. Python compilation, the hand-enforced 88-column check for every
  changed Python file, range `git diff --check`, digest/file equality, and the
  clean-worktree check pass; Ruff was not run as instructed.
- Two implementation/test audits found no signing, ordering, completeness, or
  production-probe blocker. Their only optional coverage nits were symmetric
  Markdown writer mutation and explicit swapped-digest cases; the shared
  field-to-file loop covers both files.
- The designated external Follow-up 9 report file remains empty because the
  sandbox rejected writing outside the workspace. No report or scratch file
  was added to the repository; the final response carries the complete report
  content. Populating the parent-path file requires workspace-write access to
  that exact external path.

### Superseded checkpoint history

The bullets below record earlier follow-up checkpoints. Their acceptance
claims, counts, hashes, and manifest-change descriptions are historical, not
current; the Follow-up 9 State and Done entries above supersede their former
boundary claims.

- Final acceptance passed offline with the specified interpreter. The exact
  default dry run validated 26 measures and 215 source head-years across
  2024–2030 and reported zero managed simulations.
- Direct `--restage` reconstructed 13 artifacts including one diagnostic, 20
  staged rows, and 26 comparison rows with zero managed simulations. All 17
  published files retained an identical inventory and byte content. Relative
  to `8a5d4d0`, every artifact, staged JSONL, CSV, and Markdown byte is
  unchanged; the manifest changes only by `staged_sha256`.
- Final hashes are manifest `f13ab9a3`, staged `45faa64a`, CSV `3f8fe4c1`, and
  Markdown `8c291b6b`. The focused OBR suite passes all 145 tests and the full
  repository suite passes all 312 tests; the sole warning is the known
  upstream PolicyEngine-UK Pydantic deprecation.
- Python compilation, the hand-enforced 88-column check for all changed Python
  files, and `git diff --check` pass. Ruff was not run as instructed. Two
  independent final audits found no remaining in-scope publication or renderer
  bypass after the artifactless-row association fix.
- The designated external Follow-up 8 report file remains empty because the
  sandbox rejected writing outside this workspace. The final response carries
  the complete report content; populating the parent-path file requires that
  path to be granted workspace-write access.
- Closed the final restage publication window: after comparison and final
  registry/claims checks, restage re-verifies the staged payload and repeats
  the complete artifact-digest sweep, with the artifact sweep immediately
  preceding manifest restoration. A comparison-hook mutation now proves the
  stale manifest remains absent when that last sweep fails.
- Bound staged JSONL to the run manifest in both normal compute and restage.
  Rows are canonically serialized once in memory, the retained bytes are
  hashed as `staged_sha256`, those exact bytes are atomically written, and the
  disk payload is verified before comparison or manifest publication.
- Standalone rendering now reads staged bytes with registry, claims, and every
  artifact; it completes all SHA gates before parsing any verified input and
  parses the retained staged payload without reopening its path.
- The comparison core rederives `row_kind`, `status`, `source_table`,
  `annotations`, and `external_claim_match` from verified claims, artifact
  heads, and registry entries. Re-signed field mutations fail naming every
  differing field, including the reviewer's combined fabricated-description
  probe; the unsigned employer-NIC source-table flip fails at the staged SHA
  gate before parsing or output.
- A final independent audit found and closed the artifactless variant: a
  re-signed null row can no longer retarget its descriptor to another measure's
  valid claim. Null rows now require a verified null reform and independently
  enforce the producer's measure-to-claim association before rendering.
- Migrated the committed manifest with the existing staged file's SHA-256,
  `45faa64afbfba976083d528a081646200e40c6932f19d07602fcb38cb741b6af`,
  without changing any staged byte. Added normal/restage post-write mutation
  regressions, updated every replay fixture, and removed the dead compute text
  loader/writer helpers plus their obsolete generic writer test parameter.
- Started Follow-up 8 by reading the complete round-7 review before inspecting
  or changing implementation code.
- Verified the checkout was clean, on `obr-costings-mode2`, and exactly at
  `8a5d4d0ce84fc49f0404042da3bee2a135afd046`.
- Implemented the shared run boundary. Normal compute and restage retain every
  final artifact object, serialize it once to canonical UTF-8 JSON bytes, hash
  those bytes in memory, atomically write the same payloads, and verify the
  complete write set against the intended digests before staging begins.
- Both modes now derive staged rows and render comparison outputs from an exact
  reference-to-object map containing those retained artifacts. The comparison
  core has no artifact path or disk fallback.
- Restage reads each artifact exactly once for its initial SHA gate and parse;
  it performs no prewrite reread. A later disk mutation is overwritten by the
  retained verified object, and the only subsequent read is the required
  complete verification of the newly written intended bytes.
- Normal compute now renders comparison outputs before its complete manifest.
  Both modes remove the prior complete manifest immediately before output
  mutation and publish it only after artifacts, staging, and comparison finish;
  restage rewrites the exact verified input manifest bytes last.
- Added standalone manifest loading that resolves the manifest inventory,
  retains raw registry/claims/artifact payloads, SHA-checks all of them before
  parsing any, and passes the parsed artifact objects into the path-free core.
- Added renderer validation that recomputes every head from top-level raw
  baseline/reform aggregates, channel sign, and construction orientation, then
  requires both stored and staged PE values to equal that recomputed value.
- Standalone rendering now also checks recorded staged-row count, artifact
  self-references and run IDs, and an exact one-to-one inventory between all
  source-backed non-diagnostic artifact heads and staged rows. Input/output
  path aliases and artifacts outside the manifest directory are rejected.
- Split compute CLI help into shared, normal-compute, and restage option groups.
  Explicit normal-only registry, claims, staged-output, and run-id options now
  fail in restage, while explicit manifest and artifact-root options fail in
  normal mode, including when the caller supplies the documented default.
- A committed-fixture restage passes with all artifacts, staging, comparison,
  and the non-canonical historical manifest byte-identical.
- Added discriminating production-path regressions for normal post-write
  mutation with a stale manifest, normal and restage reopen guards, standalone
  £99bn raw recomputation, registry/claims/artifact SHA-before-parse gates,
  standalone success and staged completeness, restage post-write mutation
  before staging/comparison, and all six ignored mode options plus CLI help.
- Independent boundary, renderer, and test audits found and closed the last
  two gaps: redundant restage artifact rereads and missing staged-head
  completeness. The focused OBR suite now passes all 138 tests.
- Exact default `--dry-run` validates all 26 measures and 215 source head-years
  across 2024–2030 and reports that no managed microsimulation was constructed.
- Exact direct `--restage` replays 13 artifacts including one diagnostic, 20
  staged rows, and 26 comparison rows with zero managed simulations. All 13
  artifacts, staged JSONL, comparison CSV/Markdown, and the manifest are
  byte-identical across the run; the 17-file inventory is unchanged.
- Final manifest, staged, CSV, and Markdown SHA-256 values remain `0bec6cd3`,
  `45faa64a`, `3f8fe4c1`, and `8c291b6b`, respectively. The manifest changed in
  no field, and every recorded intended artifact digest matches its bytes.
- Final verification passes all 138 focused OBR tests and all 305 repository
  tests. The sole warning is the upstream PolicyEngine-UK Pydantic deprecation.
  Python compilation, hand-format line checks for changed Python files, and
  `git diff --check` pass; Ruff was not run as instructed.
- Mapped the round-6 windows end to end. Normal compute writes each artifact,
  stages its live object, discards it, and only later hashes a disk reread;
  restage verifies before parsing but rewrites without a post-write sweep; and
  comparison's nominally in-memory API reopens an artifact once per staged row.
- Confirmed normal compute currently renders no comparison at all, so the new
  boundary must add that production step before manifest publication.
- Chose one retained artifact record per output: canonical UTF-8 bytes and the
  digest are derived from the final in-memory object, all bytes are atomically
  written, every path is checked in one complete sweep, and only then may
  staging and comparison consume those same retained objects. The complete
  manifest is invalidated before output mutation and written last.
- Read the GitNexus debugging workflow. Its graph tools are not exposed in this
  session, so the producer/consumer call chains were confirmed directly from
  source and tests.
- Started Follow-up 7 by reading the complete round-6 review before inspecting
  or changing implementation code.
- Verified the checkout was clean, on `obr-costings-mode2`, and exactly at
  `37a4278e1e373a919d8be3634667cdb00962efcf`.
- Started Follow-up 6 by reading the complete round-5 review before inspecting
  or changing implementation code.
- Verified the checkout was clean, on `obr-costings-mode2`, and exactly at
  `b01bd5828a1b7e5d4b8a77803cfb97eeb5b796ad`.
- Added a canonical, exact-key `artifact_sha256` map to every run manifest.
  Normal execution hashes final on-disk artifact bytes at run end; the
  committed manifest now records all 13 legacy artifacts without changing any
  artifact byte.
- Restage SHA-checks the exact payload used for artifact JSON parsing, repeats
  a complete pre-write sweep, and rechecks each artifact immediately at its
  replacement boundary. Errors name the artifact, expected and actual digest,
  and direct the operator to compute a new run.
- Added production-path coverage for a fully reconciled £1 billion PA/HRT
  aggregate/head mutation, a missing map entry, an extra map entry, a missing
  artifact file, mutation during replay, and mutation between checks of two
  different artifacts. Every failure occurs before an output writer is
  reached.
- The committed legacy replay test copies its manifest, registry, claims
  slice, 13 artifacts, staged JSONL, and both comparison outputs beneath
  `tmp_path`; restage touches only those copies and compares every resulting
  byte to its tracked original.
- All 121 focused OBR tests pass after the implementation. The sole warning is
  the upstream PolicyEngine-UK Pydantic deprecation.
- An independent ordering audit found that an earlier artifact could change
  while a later artifact was being checked in the common pre-write sweep.
  Restage now retains that complete sweep and rechecks each artifact at its own
  writer boundary; a 13-artifact inter-check mutation regression passes, and
  the follow-up audit reports no blocker.
- Exact default `--dry-run` validates 26 measures and 215 source head-years
  across 2024–2030 and reports no managed microsimulation constructed.
- Exact `--restage` replays 13 artifacts including one diagnostic, 20 staged
  rows, and 26 comparison rows with zero managed simulations. The manifest,
  all 13 artifacts, staged JSONL, comparison CSV, and comparison Markdown are
  byte-identical before and after the run.
- Final manifest, staged, CSV, and Markdown SHA-256 values are `0bec6cd3`,
  `45faa64a`, `3f8fe4c1`, and `8c291b6b`, respectively. All 13 recorded
  artifact digests match their unchanged bytes.
- Final verification passes all 121 focused OBR tests and all 288 repository
  tests. The sole warning is the upstream PolicyEngine-UK Pydantic deprecation.
- Started Follow-up 5 by reading the complete round-4 review before inspecting
  or changing implementation code.
- Verified the checkout was clean, on `obr-costings-mode2`, and exactly at
  `22718bfb1e257b51f294eec1d33a6ac83f2049e3`.
- Read the GitNexus debugging workflow. Its graph tools are not exposed in this
  session, so source, manifest, artifact, and test paths will be traced
  directly.
- Fixed round-4 findings 2 and 4: restage resolves every manifest, registry,
  claims, artifact-directory, artifact, staged, and comparison path before
  referenced-input parsing; rejects absolute recorded paths, containment
  escapes, and canonical role collisions; and uses exclusive temporary writes.
- Fixed round-4 finding 5: manifests record an explicit `staged` boolean and
  restage rejects `staged: false` immediately as a non-replayable `--no-stage`
  run. The committed replay manifest now records `staged: true`.
- Targeted path/containment/no-stage replay cases pass, including canonical,
  case-folded, hardlink, file/directory, and output/input collisions. Python
  compilation plus `git diff --check` pass.
- Fixed round-4 finding 3: manifests and every new artifact record the registry
  SHA-256; restage verifies it before YAML parsing and immediately before any
  write. New artifacts freeze complete output-driving registry entries, and
  artifactless measures freeze them in the manifest. Staging and comparison
  consume those frozen copies rather than the parsed live registry.
- Migrated the exact 13-artifact legacy allowlist without changing any artifact
  bytes. The SHA-verified live registry is its frozen source; the diagnostic,
  which is not a registry measure and produces no staged row, is reconstructed
  from its own saved artifact. The manifest records each one-time six-key claim
  ordinal derivation and the registry SHA.
- Fixed round-4 finding 1: every new frozen claim records the claims-slice SHA,
  physical-line ordinal, and six-key descriptor. Restage resolves by ordinal
  and recursively reports every mismatch as exact `field`, `frozen`, and
  `current` values; all 35 frozen source-field mutations are asserted
  individually, with separate malformed/out-of-range identity coverage.
- Registry note and fabricated-unmapped-head adversaries stop at the SHA gate
  before parsing or output, and an injected mid-replay mutation stops at the
  pre-write gate. Atomic writers clean temporary files and preserve existing
  output permissions.
- All 115 focused OBR tests pass after implementation. The sole warning is the
  upstream PolicyEngine-UK Pydantic deprecation.
- Exact default `--dry-run` validates 26 measures and 215 source head-years
  across 2024–2030 and reports no managed microsimulation constructed.
- Exact `--restage` replays 13 allowlisted artifacts including one diagnostic,
  20 staged rows, and 26 comparison rows with zero managed simulations. All 13
  artifact files, the manifest, staged JSONL, comparison CSV, and comparison
  Markdown retain byte-identical content and unchanged file modes.
- Final staged/CSV/Markdown SHA-256 values remain `45faa64a`, `3f8fe4c1`, and
  `8c291b6b`; the migrated manifest SHA-256 is `37c8145b`.
- Final verification passes all 115 focused OBR tests and all 282 repository
  tests. The sole warning is the upstream PolicyEngine-UK Pydantic deprecation.
- Replay now binds dataset bytes before and after each managed simulation,
  registry bytes, claims-slice bytes, and every artifact's exact bytes;
  manifest path containment and canonical role-collision rejection are also
  enforced.
- Started Follow-up 4 by reading the complete round-3 review before inspecting
  or changing implementation code.
- Verified the checkout was clean, on `obr-costings-mode2`, and exactly at
  `59fa323309abb827aba1afa8da737aed51b85694`.
- Read the GitNexus debugging and CLI workflows. The repository has no local
  GitNexus index, so an offline index refresh is the next diagnostic step.
- The offline GitNexus analysis parsed the repository but sandbox policy
  blocked its registry write; direct source/test tracing completed instead.
- Fixed round-3 finding 1: restage now hashes the current claims bytes before
  parsing or reconstructing any row, rejects every mismatch with expected and
  actual hashes plus a new-run instruction, and has no drift bypass.
- Fixed round-3 finding 2: artifact rederivation locates current claims by the
  frozen six-key descriptor first, distinguishes missing from ambiguous rows,
  recursively names all drift, and tests all 35 observed frozen leaf fields.
- Claim-provenance regressions pass: 38 passed, 48 deselected.
- Fixed round-3 finding 3: lag years are derived independently for each
  dividend/main threshold pair, and a one-path catch-up fake reports only that
  path's 2024–2025 overrides as unnecessary. All three dividend tests pass.
- Fixed round-3 finding 4: every relative recorded path is resolved and must
  remain beneath the artifact root; an existing outside claims file reached
  through `..` is rejected. All three restage tests pass.
- Exact default `--dry-run` validated 26 measures and 215 source head-years and
  reported that no managed microsimulation was constructed.
- Exact `--restage` read 13 artifacts including one diagnostic, wrote 20 staged
  and 26 comparison rows, and reported zero managed simulations.
- Staged JSONL, comparison CSV, and comparison Markdown SHA-256 values were
  byte-identical before and after restage: `45faa64a`, `3f8fe4c1`, and
  `8c291b6b`, respectively.
- Final verification passes all 88 focused OBR tests and all 255 repository
  tests. The sole warning is the upstream PolicyEngine-UK Pydantic deprecation.
- A final independent audit found that comparison rendering reopened the claims
  path after its SHA gate. Restage now rechecks the SHA before any output write
  and renders comparison rows only from the verified in-memory claims.
- Artifact claims-hash mismatches now name expected and actual hashes and
  instruct a new compute run. Three targeted restage/comparison tests pass,
  including a mutation injected during artifactless-row reconstruction.
- Post-audit verification repeated the exact 26-measure dry run, 13-artifact
  restage, three byte-identity checks, 88 focused tests, and 255 full-suite
  tests with the same results and sole upstream warning.
- Started Follow-up 3 by reading this progress record and the complete round-2
  review before inspecting or changing the implementation.
- Verified the checkout was clean, on `obr-costings-mode2`, and exactly at
  `52c9f952f6ca87263d81e69bbaa3ef21310628fb`.
- Confirmed GitNexus graph tools are still not exposed in this checkout, so
  the eight findings will be traced directly through source, registry data,
  artifacts, and tests.
- Fixed round-2 finding 7 in this register: the Follow-up 2 report was removed
  from the branch in `8c1d858` and kept outside the repository; it is not a
  committed current-tree file (`PROGRESS.md:396`).
- Fixed round-2 finding 1: production-path tests now prove
  `run_managed_simulation` rejects a dataset mutated during `calculate`, writes
  no artifact, and aborts an already-mismatched file before construction; SHA
  errors name expected and actual hashes
  (`pipeline/compute_uk_obr_costings.py:584`,
  `tests/test_obr_costings_registry.py:488`).
- Fixed round-2 finding 6: new artifacts always require dataset hashes, while
  restage admits missing hashes only for the 13 exact paths recorded in
  `legacy_artifacts_without_dataset_hashes`; old-looking caller run ids grant
  no exception (`pipeline/compute_uk_obr_costings.py:886`,
  `results/uk/obr_costings/RUN_MANIFEST.json:17`,
  `tests/test_obr_costings_registry.py:611`).
- Fixed round-2 finding 3: the default claims input is the repo-vendored,
  byte-identical 621-row operational slice covering every registry measure and
  source period; default all-26 `--dry-run` passes, and the manifest records
  only its repo-relative path and SHA-256
  (`pipeline/compute_uk_obr_costings.py:38`,
  `results/uk/obr_costings/RUN_MANIFEST.json:103`).
- Fixed round-2 finding 2: every artifact now carries the claims SHA and a
  complete 17-field frozen source snapshot; restage recursively rejects every
  differing dotted field without replacement. Follow-up 4 then made the
  claims-file hash immutable during every restage
  (`pipeline/compute_uk_obr_costings.py:260`,
  `pipeline/compare_uk_obr_costings.py:212`,
  `tests/test_obr_costings_registry.py:1333`).
- Fixed round-2 finding 5: dividend-lag overrides now apply only to threshold
  paths whose schedules overlap the installed 2024–2025 lag, leaving the two
  genuinely affected measures (`data/uk/obr_measure_reforms.yaml:585`,
  `tests/test_obr_costings_registry.py:267`).
- Fixed round-2 finding 8: `start_fy` now means the first nonzero harvested
  costing year, all 26 values are validated against the complete vendored
  slice, and 11 incorrect entries are corrected
  (`data/uk/obr_measure_reforms.yaml:4`,
  `pipeline/compute_uk_obr_costings.py:423`).
- Fixed round-2 finding 4: restage reconstructs selected null-reform rows from
  persisted run facts, permits empty artifact inventories, and validates exact
  source-backed `(measure, year)` coverage; the all-26 round-trip proves 21
  artifact-backed and 5 reconstructed measure keys twice byte-identically
  (`pipeline/compute_uk_obr_costings.py:1710`,
  `tests/test_obr_costings_registry.py:1435`).
- Final exact default `--dry-run` validated all 26 measures and 215 mapped
  head-years from the 621-row vendor; final `--restage` read 13 artifacts,
  wrote 20 staged and 26 comparison rows, and reported zero managed sims.
- The staged JSONL, comparison CSV, and comparison Markdown are byte-identical
  to their `52c9f95` versions; only required artifact/manifest provenance
  metadata changed. Final verification passes 51 focused OBR tests and all
  218 repository tests, with only the upstream PolicyEngine-UK Pydantic warning.
- Read this progress record and the clean-context review before inspecting or
  changing the implementation.
- Verified the checkout was clean, on `obr-costings-mode2`, and exactly at
  `7222976e2cb38c8318f0ca085026bcf319d986f2`.
- Confirmed GitNexus graph tools are not exposed in this checkout, so the six
  findings are being traced directly through source, registry data, artifacts,
  and tests.
- Fixed finding 5 by removing the aggregate sign-concordance register headline;
  the progress record and tests retain row-level values and descriptive bins.
- Fixed finding 1 for all future managed runs: the exact resolved
  `runtime_dataset_source` is SHA-256 checked against the release manifest
  immediately before each simulation is constructed and immediately after its
  aggregates are read. The simulation-reported path must also equal the path
  that was hashed, and any mismatch aborts before artifact emission.
- Follow-up 2 introduced `dataset_sha256_before` and
  `dataset_sha256_after` for new simulations. Follow-up 3 replaced its former
  run-id date exception with the exact 13-path manifest allowlist.
- Fixed finding 2 by extending every staged `external_claim_match` to the
  complete six-key identity: `source`, adopted `metric`, `period`, verbatim
  `source_table`, verbatim `reform_hint`, and the full `conditions` mapping.
  The comparison resolver now uses only those descriptor keys.
- Follow-up 2 first vendored the 215 mapped head-year lines. Follow-up 3
  expanded that predecessor into the complete 621-row registry-measure slice,
  preserving source order and exact source bytes.
- The future UK ingestor work in #33/#48 must accept `source_table` and
  `reform_hint` as supported match keys. This lane does not modify
  `scorecard_db/`.
- Fixed finding 3 by replacing blanket OBR mechanism labels with row-level
  harvested facts: verbatim `source_model`, verbatim `basis`, and
  `behavioural_adjustment = unstated in harvest`. PE annotations retain only
  code-backed construction, timing, head-scope, and unexplained-remainder
  statements.
- Documented the employer-NIC incidence mechanism from installed code:
  `employee_incidence` is 1 and
  `employer_ni_fixed_employer_cost_change` adjusts wages while employer cost is
  fixed. The affected rows cite both package-relative source paths and explain
  the non-zero PE Income-tax head.
- Fixed finding 4 by marking `child_benefit` as a PROVISIONAL PE mapping for
  the harvested “Welfare inside cap” head. The row is explicit that the harvest
  identifies neither a programme nor mechanism, while fixed PE
  `would_claim_child_benefit` makes the static PE delta zero.
- Restaging refreshed the 12 non-diagnostic artifacts' matched claim snapshots
  with harvested `source_model` and current registry notes. Legacy dataset hash
  fields remain absent; no hash was invented and no simulation ran.
- Follow-up 2 added year-keyed dividend `computability_overrides`; Follow-up 3
  narrowed them to the two threshold schedules that actually overlap 2024–25.
- The engine-sensitive test reads the installed main/dividend higher and
  additional thresholds. On pe-uk 2.89.2 it observes 37,700/125,140 versus
  37,500/150,000 in 2024–2025, equality from 2026, and requires override years
  to equal that lag set exactly. A future engine correction therefore makes
  the stale override test fail until the registry is updated.
- Ran the final artifact-only `--restage`: 13 existing artifacts (one
  diagnostic), 20 staged rows, 26 comparison rows, and zero managed
  simulations. A clean worktree afterward confirms byte-idempotent outputs.
- Independently compared all 26 pre/post comparison row identities, OBR/PE
  values, signed ratios, and bins; they are unchanged. Only descriptors,
  sourced axes, and annotations changed.
- Follow-up 2 verification passed 44 focused OBR cases and all 211 repository
  tests. Its only warning was the upstream PolicyEngine-UK Pydantic deprecation.
- Started Follow-up 1 from clean branch `obr-costings-mode2` at `b6442fe` and
  read this progress record plus both compute/comparison modules end to end.
- Confirmed the orientation defect is confined to artifact/staging derivation:
  raw aggregates were intact, but the exchequer-gain reversal delta had been
  stored and compared as `pe_value` without the measure-facing sign flip.
- Confirmed GitNexus graph tools remain unavailable in this checkout and traced
  the staging-to-artifact comparison invariant directly in source.
- Centralized the staging identity in `orient_exchequer_effect`: tax uses
  `G = +(reform - baseline)`, spending uses `G = -(reform - baseline)`, and
  `pe_value` is `-G` for a certified-world reversal or `+G` for a forward
  construction. Unit tests cover both constructions and both channels.
- Preserved every artifact's raw baseline/reform aggregates and raw aggregate
  delta. Reversal heads now record `reversal_delta_exchequer_gain`; the forward
  diagnostic records `forward_delta_exchequer_gain`; artifact and staged
  `pe_value` are measure-oriented.
- Added `--restage`, which reads only the manifest-listed artifacts, validates
  their registry/run/head/raw-aggregate identities, re-derives all values, and
  writes staging and comparison outputs before any PolicyEngine import, cache
  preflight, or simulation path. The synthetic test proves a second restage is
  byte-for-byte idempotent.
- Ran `--restage` twice against the 13 existing artifacts. Each invocation
  produced 20 staged and 26 comparison rows and reported zero managed
  simulations; the second invocation left an identical diff hash.
- Replaced the false literal-direction annotation with the code-backed reversal
  identity: `measure Δ = −(reversal − baseline)`.
- Confirmed the worktree was clean and based on `fd817b9`.
- Read the local lane brief and recorded its descriptive-comparison doctrine,
  certified-artifact traceability requirement, and offline-only constraint.
- Confirmed that GitNexus is not exposed for this checkout; source files will
  be inspected directly.
- Read `uk_obr/NOTES.md`: PMD values use the Treasury convention that a
  positive sign is a gain to the Exchequer; tax rows use `revenue_change`,
  while spending rows retain that same sign as proposed `exchequer_impact`.
- Read all 95 Table 3.17 rows and extracted the eight component line items and
  the non-independent subtotal/total lines.
- Read the named 2023–2025 PMD measures and retained their verbatim
  `reform_hint`, complete harvested head sets, fiscal windows, and condition
  vocabulary.
- Read the campaign staging precedent and `ingest_campaign.py`. The existing
  campaign ingestor deliberately rejects UK family `obr`; a future UK joiner
  is owned outside this lane.
- Confirmed `build_comparison.py` is Urban-specific, so the OBR lane will use a
  standalone descriptive comparison renderer.
- Verified the core PolicyEngine UK parameter paths and aggregate-variable
  entities against the installed 2.89.2 system rather than inferring names.
- Built `data/uk/obr_measure_reforms.yaml` with eight Table 3.17 components and
  eighteen named PMD measures. Every non-null reform path resolves through
  `CountryTaxBenefitSystem().parameters`, every mapped variable exists, and
  every mapped head resolves to exactly one harvested row per available FY
  once verbatim measure identity is included.
- Built `pipeline/compute_uk_obr_costings.py`. It runs year-major, retains only
  aggregate floats between simulations, uses the required plain reform dict,
  records complete baseline/reform bundle metadata and raw aggregates, and
  freezes the exact matched OBR identity/value into every run artifact before
  deriving staged rows.
- Hardened the certified path: normal execution assigns all HF offline flags,
  requires a local-only cache hit, and verifies the cached 1.2 GB artifact's
  SHA-256 against the release manifest before constructing any simulation.
  The verified build id is
  `populace-uk-2023-dd68c73-4aa4b14-20260619T023711Z`.
- The first smoke invocation stopped before constructing a simulation because
  PyTables requests read/write access while the sandbox exposes the certified
  HF cache read-only. No run artifact was written. The pipeline now copies the
  same SHA-256-verified bytes to an ignored workspace-local mirror, verifies
  that copy again, and points the managed API's supported local-mirror resolver
  at it; the certified manifest URI and bundle identity remain unchanged.
- Ran `--dry-run --limit 3 --years 2026` after the final registry audit; it
  validated all 26 entries and 215 mapped head-years, constructed no managed
  simulation, and wrote no output. An earlier run with a pre-existing
  `HF_HUB_OFFLINE=0` confirmed the program overrides it to offline. A separate
  local-only cache preflight verified SHA-256
  `f17306ccb2aad7ff0130be3589b560afb2e2a12a943570911cd0c77f07934833`
  in 0.524 seconds.
- Expanded the AB2025 scope after a second code/harvest audit: dividend,
  property, and savings rates; the salary-sacrifice cap; Winter Fuel Payment;
  and the non-expressible UC standard/health protection now sit alongside the
  threshold and two-child measures. The audit also made PMD pre-effective rows
  visible, added HICBC's fixed-claiming child-benefit spending counterpart, and
  tightened partial classifications for broad welfare/head scope.
- Added focused tests for registry schema/counts, installed-engine path and
  variable resolution, the exact NICs aggregate, tax/spending signs, forced
  offline mode, exact source conditions and artifact provenance, ambiguous
  source resolution, finite JSON, null-reform selection, bundle identity, and
  an output-free offline CLI dry run. Comparison tests also cover every ratio
  boundary, artifact-backed source resolution, and explicit mapped-head-only
  totals.
- Built `pipeline/compare_uk_obr_costings.py`. It produces head-level CSV and
  Markdown rows with signed PE/OBR ratios, descriptive bins, and named model,
  adjustment, baseline, timing, and head-scope axes; any remainder is labelled
  `unexplained`. For PMD measures with at least two computed mapped heads, it
  adds a comparison-only mapped-head sum that is explicitly not an external
  TOTAL claim. No score-like summary statistic is produced.
- Ran the requested smoke sample offline against certified build
  `populace-uk-2023-dd68c73-4aa4b14-20260619T023711Z` (PolicyEngine 5.0.2,
  PolicyEngine UK 2.89.2, bundle `uk-5.0.2`). The run produced 13 per-run JSON
  artifacts (12 staged measure-years plus one diagnostic), 20 staged head/total
  rows, and 26 comparison rows including six comparison-only mapped-head
  totals.
- Traced all 20 non-null staged PE values to exactly one head in exactly one
  saved artifact and to the artifact's frozen source snapshot. The committed
  test also checks the full bundle id, engine version, run id, measure, year,
  raw aggregates, and diagnostic separation.
- Re-ran the comparison renderer from the staged file and source harvest. It
  wrote `results/uk/obr_costings/COMPARISON.csv` and `COMPARISON.md`; the
  artifact/source trace audit completed successfully.
- All 33 focused cases and all 200 repository tests pass in the certified
  venv. The sole warning is an upstream Pydantic deprecation emitted by
  policyengine-uk.

## Next

- No in-scope implementation or verification remains. Hand off the committed
  branch and final-response report without pushing; copying that report into
  the designated external file requires the unavailable parent-path grant.

- Clean-context review can now re-check all eight resolved round-2 findings.
- The future UK ingestor in #33/#48 must add the two new descriptor match keys
  before these rows are attached to the campaign database.
- Remove the 2024–2025 dividend overrides when an installed PE-UK release fixes
  policyengine-uk#1822; the version/date-sensitive test will flag that change.
- Run the full selected population only after the review gate; it remains
  outside this no-simulation follow-up.

## Registry counts

- `expressible`: 3
- `partial`: 18
- `not_expressible`: 5
- Total: 26

## Smoke results

Original certified run command (not rerun for Follow-up 1; the managed calls
were serial, with one baseline retained only as aggregates per year):

```text
/Users/maxghenis/scorecard-lanes/.venv-obr/bin/python \
  pipeline/compute_uk_obr_costings.py \
  --measures efo_march_2026__pa_and_hrt_freezes \
  efo_march_2026__additional_rate_threshold_reduction \
  spring_budget_2024__class_1_employee_nics_main_rate_cut_2pp \
  spring_budget_2024__hicbc_threshold_and_taper \
  autumn_budget_2024__employer_nics_package \
  autumn_budget_2025__uc_child_element_remove_two_child_limit \
  --years 2026 2027 --limit 6 --pa-smoke-probe
```

Follow-up 1 restage command:

```text
/Users/maxghenis/scorecard-lanes/.venv-obr/bin/python \
  pipeline/compute_uk_obr_costings.py --restage
```

It read the 13 existing per-run artifacts, staged 20 rows, rendered 26
comparison rows, and constructed zero managed simulations.

The values below are GBP billions in the harvested
`positive_gain_to_exchequer` convention. “Mapped total” sums only the OBR heads
listed in the annotation; it is not an OBR TOTAL claim. Every row has
`benchmark_class = different_model`, uses PE calendar year Y as the proxy for
FY Y-(Y+1). Each reversal leg on the certified world is re-oriented to the
announced measure using
`measure Δ = −(reversal − baseline)`. Harvested source model, basis, unstated
behavioural adjustment, head scope, and unexplained remainder remain explicit.

| Measure | FY | Scope | OBR £bn | PE £bn | PE/OBR | Bin | OBR source_model / basis / behavioural_adjustment | Measure-specific annotation |
|---|---:|---|---:|---:|---:|---|---|---|
| PA and HRT freezes | 2026-27 | OBR total | +34.010 | +47.681 | 1.402 | same_sign_ratio_1.25_to_2 | obr_efo_forecast / unstated / unstated in harvest | Table 3.17 bundled line; published indexed PA/HRT reversal |
| PA and HRT freezes | 2027-28 | OBR total | +38.475 | +53.452 | 1.389 | same_sign_ratio_1.25_to_2 | obr_efo_forecast / unstated / unstated in harvest | Table 3.17 bundled line; published indexed PA/HRT reversal |
| Additional-rate threshold reduction | 2026-27 | OBR total | +0.940 | +1.840 | 1.957 | same_sign_ratio_1.25_to_2 | obr_efo_forecast / unstated / unstated in harvest | Table 3.17 threshold reversal |
| Additional-rate threshold reduction | 2027-28 | OBR total | +0.970 | +1.933 | 1.993 | same_sign_ratio_1.25_to_2 | obr_efo_forecast / unstated / unstated in harvest | Table 3.17 threshold reversal |
| SB2024 Class 1 employee NICs cut | 2026-27 | Mapped total | -9.129 | -11.965 | 1.311 | same_sign_ratio_1.25_to_2 | hmt_scorecard_obr_database / forecast / unstated in harvest | Income tax + NICs + welfare-inside-cap only; partial head scope |
| SB2024 Class 1 employee NICs cut | 2027-28 | Mapped total | -9.244 | -12.247 | 1.325 | same_sign_ratio_1.25_to_2 | hmt_scorecard_obr_database / forecast / unstated in harvest | Income tax + NICs + welfare-inside-cap only; partial head scope |
| SB2024 HICBC threshold/taper | 2026-27 | Mapped total | -0.641 | -1.721 | 2.684 | same_sign_ratio_at_least_2 | hmt_scorecard_obr_database / forecast / unstated in harvest | PROVISIONAL child_benefit mapping; harvest names no programme/mechanism; fixed PE claiming makes its delta zero |
| SB2024 HICBC threshold/taper | 2027-28 | Mapped total | -0.647 | -1.844 | 2.850 | same_sign_ratio_at_least_2 | hmt_scorecard_obr_database / forecast / unstated in harvest | PROVISIONAL child_benefit mapping; harvest names no programme/mechanism; fixed PE claiming makes its delta zero |
| AB2024 employer NICs package | 2026-27 | Mapped total | +23.610 | +16.247 | 0.688 | same_sign_ratio_0.5_to_0.8 | hmt_scorecard_obr_database / forecast / unstated in harvest | Income tax + NICs only; employee incidence 1 and fixed-employer-cost wage adjustment; other heads excluded |
| AB2024 employer NICs package | 2027-28 | Mapped total | +24.027 | +16.422 | 0.683 | same_sign_ratio_0.5_to_0.8 | hmt_scorecard_obr_database / forecast / unstated in harvest | Income tax + NICs only; employee incidence 1 and fixed-employer-cost wage adjustment; other heads excluded |
| AB2025 remove UC two-child limit | 2026-27 | Welfare inside cap | -1.887 | -1.104 | 0.585 | same_sign_ratio_0.5_to_0.8 | hmt_scorecard_obr_database / forecast / unstated in harvest | UC inside-cap aggregate only; outside-cap OBR head excluded |
| AB2025 remove UC two-child limit | 2027-28 | Welfare inside cap | -2.101 | -1.182 | 0.563 | same_sign_ratio_0.5_to_0.8 | hmt_scorecard_obr_database / forecast / unstated in harvest | UC inside-cap aggregate only; outside-cap OBR head excluded |

The separate diagnostic changed the 2026 personal allowance from £12,570 to
£13,070. Baseline income tax was £421.891913bn and the static income-tax delta
was exactly -£4,475,428,181.94, or -£4.48bn rounded as required. This diagnostic
has its own artifact and is not staged against an OBR claim.

### Smoke performance

Follow-up 1 restaging took 1.5 seconds and constructed no simulation. The
unchanged original end-to-end run took 798.504 seconds (13m 18.5s). Its fifteen
managed sims accounted for 783.002 seconds: two reused baselines, twelve
measure-year reforms, and one diagnostic. Peak memory is sampled process RSS,
not an incremental allocation. Cleanup and `gc.collect()` ran after every
reform.

| Simulation | Year | Wall seconds | Peak RSS GiB |
|---|---:|---:|---:|
| Baseline | 2026 | 31.402 | 20.429 |
| Baseline | 2027 | 30.783 | 20.778 |
| PA and HRT freezes | 2026 | 53.083 | 31.756 |
| Additional-rate threshold reduction | 2026 | 54.371 | 25.717 |
| SB2024 Class 1 employee NICs cut | 2026 | 60.772 | 23.472 |
| SB2024 HICBC threshold/taper | 2026 | 66.139 | 19.039 |
| AB2024 employer NICs package | 2026 | 56.375 | 26.893 |
| AB2025 remove UC two-child limit | 2026 | 59.976 | 26.318 |
| PA +£500 diagnostic | 2026 | 54.618 | 29.788 |
| PA and HRT freezes | 2027 | 55.165 | 27.529 |
| Additional-rate threshold reduction | 2027 | 49.910 | 31.891 |
| SB2024 Class 1 employee NICs cut | 2027 | 51.499 | 32.823 |
| SB2024 HICBC threshold/taper | 2027 | 51.385 | 31.905 |
| AB2024 employer NICs package | 2027 | 53.868 | 27.373 |
| AB2025 remove UC two-child limit | 2027 | 53.656 | 32.888 |

Maximum sampled process RSS was 32.888 GiB.

## Uncertainties and offline limitations

- The private #54/#55 issue bodies and #48 PR body could not be read from the
  checkout. Vocabulary explicitly summarized in the lane brief (`gbp`, `fy`,
  and `basis`) will be followed without changing `scorecard_db/models.py`.
- Table 3.17 rows do not carry `fiscal_event`, `tax_head`, `costing_phase`, or
  `sign_convention`; their actual conditions are `geography`, `fy`, `basis`,
  `line_item`, and `note`. Staging must preserve that exact source shape.
- PMD `source + metric + period + conditions` alone is not unique. Staged
  descriptors now also carry the harvested `source_table` and verbatim
  `reform_hint`; this six-key identity resolves each mapped row exactly once.
  The future UK ingestor in #33/#48 must support those two match keys before
  campaign-database attachment.
- PMD spending rows currently carry `proposed_metric: exchequer_impact`, not a
  `metric` field. This lane treats `exchequer_impact` as the adopted staging
  vocabulary summarized by the brief and preserves the raw condition keys.
- “AB2025 measures” is not a unique harvest subset (39 descriptions touch an
  income-tax, NICs, or welfare head). The registry covers the named threshold
  and two-child items plus six additional measures whose relevant mechanics
  were directly checked. It is not asserted to exhaust all 39 descriptions.
- The Table 3.17 PA/HRT reversal uses published Table 3.19 indexed levels.
  The requested £12,570→£13,070 PA smoke value is a separate engine-path
  diagnostic, not the full OBR counterfactual, and will be reported as such.
- PE-UK has no Employment Allowance or firm entity, so both AB2024 employer-NI
  entries omit the allowance increase and eligibility-test removal and are
  marked partial.
- The certified bundle freezes PA/HRT and the employer secondary threshold
  through 2030 but resumes uprating other equivalent NI thresholds earlier.
  The combined AB2025 threshold extension is therefore marked partial rather
  than assuming a policy world the loaded parameter schedules do not contain.
- PE-UK 2.89.2 keeps dividend higher/additional band thresholds at
  £37,500/£150,000 in 2024–2025 while the main bands are £37,700/£125,140. The
  two registry reforms whose dividend-threshold schedules overlap those years
  carry year-specific `partial` overrides; policyengine-uk#1822 tracks the lag.
- The exact pre-policy salary-sacrifice cap is infinity, which cannot be stored
  in standards-compliant JSON. The partial reversal uses a finite `1e100` cap
  and zeroes the fixed 0.16% broad-base haircut; installed formulas show this
  is uncapped for modeled contributions, but it is not claimed as a literal
  infinity-valued reform.
- `child_benefit` is only a PROVISIONAL PE mapping for HICBC's harvested
  “Welfare inside cap” head; the harvest identifies neither a programme nor a
  mechanism. Fixed `would_claim_child_benefit` makes the PE static delta zero.
- Only the requested six-measure/two-year sample ran. No PE value is claimed
  for the other registry entries, and the full population remains unverified.
- PMD includes allocations in years that precede the modeled policy-effective
  date for some descriptions. The pipeline preserves those source rows rather
  than suppressing them; why each OBR allocation appears there is unexplained.
- The smoke differences beyond harvested source model/basis, PE construction,
  timing, and head scope are unexplained. No causal explanation is inferred
  from ratio magnitude.
- The first smoke attempt wrote no run artifact and stopped before simulation
  when PyTables found the certified HF-cache file read-only. The successful
  run used a SHA-verified, ignored writable mirror of those same cached bytes;
  no download was attempted. Portability of that mirror path outside this
  checkout was not tested.
- The Follow-up 2 report was kept outside this repository after the designated
  parent output path proved unwritable; commit `8c1d858` removed the temporary
  in-repository copy.

---

# KFF Medicaid scorecard lane progress

## State

Complete and ready for review. Full certified results are committed, the moments and campaign databases are wired, all available offline Python and Ruff checks completed successfully, and no network operation was attempted.

## Done

- Read the lane brief and established the required descriptive register, certified-bundle constraint, single-period 2024 scope, simulation memory discipline, and sanity anchors.
- Attempted the GitNexus exploration workflow; GitNexus resources and query tools are not exposed in this workspace, so repository files and tests will be used directly.
- Created the implementation and validation plan.
- Read the complete KFF provenance and staged table, plus the existing moments and campaign contracts.
- Added the KFF source registry, descriptive construct annotations, and adapter: 52 state-indicator percentage rows (US + 50 states + DC) and five 2022 flagship-brief rows. The selected rendered column has no NSD cells; the adapter retains any NSD selected cell as an explicitly suppressed row.
- Extended campaign ingest with a strict `policyengine_us_inputs` ReformRef exhibit route, preserving state geography, baseline values, deltas, and canonical reform identity. The 62 focused and existing campaign/database tests completed successfully.
- Added memory-disciplined sample, one-simulation extraction, and aggregate-output pipelines. The deterministic sample selects 5,000 of 57,240 households (seed 20260818), rescales `household_weight` by 11.448, retains 14,254 people and every referenced group entity, and runs baseline/reform in separate processes.
- Sample validation: 75.282M eligible, 69.039M enrolled, +6.243M enrollment; eligible-minus-enrolled identity gap 0.000000004 persons. The bridge is 3.552M reported-uninsured and 2.691M other-coverage. The fixed-baseline-denominator spending construction produces +$115.558B. These are sample checks, not published estimates.
- Confirmed the fiscal mechanic: a standalone take-up override re-normalizes fixed state Medicaid spending. The reform extractor supplies the baseline state-allocation denominator, reproducing policyengine-us's intended baseline-branch cost semantics without retaining two simulations. This execution choice is explicit in every staged reform row.
- Confirmed installed policyengine-us 1.764.6 has no module `__version__` attribute; the pipeline uses `importlib.metadata.version("policyengine-us")`, asserts it equals `sim.policyengine_bundle["model_version"]`, and records bundle `us-5.0.2` plus the full certified Build P id.
- Added a bounded-memory eligibility execution: each configured native Medicaid category pathway is materialized separately and its dependency cache is cleared before the final native `is_medicaid_eligible` formula runs. On the required sample, all 14,254 person rows are exactly identical to the ordinary native calculation across every extracted column.
- Completed the full certified baseline: 77.325M eligible, 72.336M enrolled, and $880.019B in Medicaid spending. Both population anchors differ from the lane anchors by less than 0.1%.
- Completed the separate full reform process with the annual take-up input forced true. Policy-invariant baseline eligibility and the baseline state-allocation denominator are supplied from the baseline extract; enrollment and Medicaid spending are recomputed independently.
- Full reform results: +4.989M enrollment and +$71.527B Medicaid spending. The marginal-enrollment bridge is 2.792M reported-uninsured and 2.196M other-coverage; the enrollment and bridge identities hold to floating-point precision.
- Built 214 PE moment counterparts, 208 campaign rows, and US/state diagnostic CSVs. The 2024 reported-uninsured counterpart is 34.921M eligible among 80.932M uninsured (43.15%); the modeled-uninsured alternative is 2.785M among 48.796M (5.71%).
- Added strict sample/full provenance gates and explicit bridge-scope annotations to the aggregate builder. The real builder-to-JSONL-to-database test covers reform identity, state shape, identities, provenance, and idempotency.
- Ingested the full staging file into `data/scorecard.db` offline: 208 exhibits, 52 geographies, no deferred rows, all under canonical ReformRef key `849973669b6526d6`. A second temporary-database ingest returned the same 208-row result.
- Extended the additive moments pipeline for multiple counterpart payloads, deterministic primary/alternative variants, null-safe suppression, period-specific annotations, and dated reference counterparts. The regenerated 603-row payload contains 52 KFF `concept_mismatch` rows for 2024 and five truthful `not_computed` 2022 rows with separately dated 2024 PE references.
- Completed the full offline Python suite through `uv run`: 179 successful tests. Ruff lint completed successfully repository-wide, and all 51 Python files are Ruff-formatted. Campaign idempotency tests now count only the staged run IDs under test, so separately committed campaigns correctly survive scoped re-ingest.
- Wrote the required uncommitted `PR_BODY.md`, including the results table, construct annotations, staged/ingested state, exact offline ingest command, and required follow-ups.
- The app lint/build remains unrun because this worktree has no `app/node_modules`. Network access is prohibited, so dependencies were not installed; Python and data-pipeline validation is complete.

## Next

- Main session: review the committed diff and uncommitted `PR_BODY.md`/`FINAL_REPORT.md`, then push and open the PR if approved.
- Run the app lint/build in an environment with the frozen Bun dependencies already installed or with authorized network access.
