"""Ingest the Microcosm reform-validation registry (per-release artifacts).

Third population: the external-checks registry that previously rendered as
calibration-diagnostics' "External checks" tab, now consolidated into the
scorecard. Each ``sources/populace-reform-validation/raw/<release_id>.json``
is one certified Microcosm US release's ``reform_validation.json``, produced
at the release's exact engine pins — so ingesting all of them yields a
per-release **regression history** in ``pe_results`` (same claim, one result
per release), which the interchange and platform grids don't have.

Mapping (categories -> scorecard vocabulary):

  OBBBA                                   results ATTACH to the harvested
                                          JCX-35-25 claims (canonical per
                                          issue #15) — both the FY2026 and
                                          FY2027 provision claims; a claim
                                          of our own is created only when
                                          the harvest is absent (fresh DBs)
  Federal reform / State reform           REVENUE_CHANGE, policy_ref reform
  State program (repeal construction)     dropped when its benchmark equals
                                          the matching "State program
                                          actual" claim (one result per
                                          claim per release; the direct
                                          level is the better construction);
                                          kept as its OWN claim when the
                                          repeal bundle spans programs
                                          (IL: entangled EITC+CTC)
  State program actual / Fed EITC by st.  BENEFIT_COST, BASELINE
  IRS SOI actual                          TAX_LIABILITY / TAX_CREDITS_APPLIED
  Tax expenditure / JCT tax expenditure   TAX_EXPENDITURE (the reserved
                                          metric's first rows)
  Census state SPM                        POVERTY_RATE (SHARE fractions);
                                          3-year averages carry
                                          period_start/period_end +
                                          conditions["window_kind"]
  Mechanical check                        BENEFIT_COST, policy_ref reform

Claim periods key the year THE CLAIM DESCRIBES, parsed from the benchmark's
window string ("FY2028 (…)" -> 2028 fiscal_year; "TY2023" -> 2023 annual),
not the PE simulation year. Whenever the two diverge — fiscal-year claims
vs calendar-year PE liability, vintage-shifted level backtests, window
averages — the result is status=constructed, never comparable.

Engine pins are per release from each release_manifest.json, with per-row
overrides where an artifact documents them: the l0-refit backfill note
covers 33 rows scored offline at policyengine-us 1.729.0 (8 State-reform
rows, the 18-row federal-EITC-by-state suite, and 7 program levels from
the microcosm#345 expansion) while the release was built at 1.752.2. OBBBA
scoring mode also differs by release (f0af251 chained a stack of its own;
l0-refit scored provisions in isolation against pre-OBBBA law; buildi
onward stack per JCX) and is recorded in the pe_construction so
cross-release drift can't be confused with a construction change.

calibration_relationship: "JCT tax expenditure" rows are literally labeled
"(calibration target)" in the artifact and IRS SOI totals are on the
certified target surface -> consumed_as_target. Census SPM is a permanent
holdout by doctrine. Fiscal notes, JCT/CBO scores, JCX-48-24/Treasury tax
expenditures, state agency actuals, and IRS EITC Central (TY2024 — a
different vintage/product than the TY2022 SOI targets) -> held_out.

Reform identity: rows don't carry executable reform dicts yet (the param
dicts live in Microcosm's state_reforms.json), so scored rows key off
``policy_ref`` descriptors ``{"policy": <row id>}`` — stable across
releases. Upgrading these to framework="policyengine_us" awaits the Microcosm
payload extension (see the integration issue). The CBO rate-option claim is
scored against a pre-OBBBA baseline and says so in ReformRef.baseline +
conditions["baseline_policy"].

Country dimension (#62): the ingest is parameterised by country, not
forked. Per-country config (raw dir, run-id prefix, registry mark, lane
name, engine-pin map, claim currency) lives in the ``COUNTRIES`` map;
``ingest(..., country="US")`` is the default and produces exactly the rows
it always has, plus ``publication["country"]`` (claim ids are unchanged —
publication is not part of the claim-id hash). The UK entry declares the
structure with an EMPTY release map: the first ``reform_validation.json``
from a managed Microcosm UK run adds its release_manifest.json pin there,
and nothing UK is invented before that. The country-generalised artifact
contract: same JSON shape (``release_id`` + ``reforms`` rows); non-US
artifacts use the country-neutral categories ``Reform`` (a scored reform
delta) and ``Program actual`` (a benefit-cost level), each carrying an
explicit ``jct.publisher`` (the US category->publisher inference is US
vocabulary and never runs for them); values are in the country's currency
unit concept. Replacement scope is per country — prefixes are chosen so
one country's wholesale replace can never delete another's rows.

Rows whose benchmark is null (score_type "none": unscoreable expenditures)
are skipped and tallied. Re-ingest is idempotent: every claim this module
creates is marked publication["registry"]="populace_reform_validation" and
replaced wholesale, along with this module's own pe_results (run_id prefix
``populace-rv-``); harvest claims we merely attach results to are never
marked, so they survive. All parsing and validation happens before any
write, and the replacement is a single transaction, so a failure at any
point — parse or write — leaves the DB untouched.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .db import (
    LANE_SQL,
    LOCAL_AREA_DATASET,
    RESULTS_SQL,
    SCORES_SQL,
    ScorecardDB,
)
from .models import (
    BASELINE,
    ComparisonStatus,
    ExternalScore,
    Metric,
    PEResult,
    ReformRef,
    TimeBasis,
    UnitConcept,
    baseline_key,
)

REPO = Path(__file__).resolve().parent.parent
RAW = REPO / "sources" / "populace-reform-validation" / "raw"
# JCX-35-25's Effective column, verbatim (pdftotext -layout, re-grepped):
# the harvest staging carries it per provision row.
JCX_35_25_STAGED = (
    REPO / "sources" / "harvest-2026-08-02" / "jct" / "claims_staged.jsonl"
)
RUN_PREFIX = "populace-rv-"
REGISTRY_MARK = "populace_reform_validation"
# The rows a US ACS local-area release's artifact may carry: state reforms,
# scored on the dataset a state report runs on (db.LOCAL_AREA_DATASET).
LOCAL_AREA_CATEGORIES = frozenset({"State reform"})
# A row's result fields; every other field defines the reform and its
# benchmark, which a local-area result must share with the newest national
# release that ran after it (_stale_local_area_rows).
_RESULT_FIELDS = frozenset({"budget_effect", "baseline_total", "reform_total"})

# Executed-baseline provenance (issue #13). Level / reform_delta /
# repeal_delta rows run against current law. OBBBA rows differ by the
# release's scoring mode: isolated runs executed pre-OBBBA expiry law as
# their baseline (the l0 backfill note's shared 2,735.78B world); stacked
# runs (f0af251's own chain and the buildi+ JCX producer) executed the
# stack below each provision's position — one registered world per
# (chain, provision), with the raw chain ordinal in the construction
# string.
_CURRENT_LAW_KEY = BASELINE.baseline_key()
_ISOLATED_KEY = baseline_key({"policy": "pre_obbba_expiry_2026"})

# Stacked runs execute a DISTINCT world per (chain, provision): current
# law plus the provisions above this one in that chain. Two chains exist
# — f0af251's own (through the pre-scope-fix exemption row and a separate
# UNSCORED senior-deduction link, which still feeds later baselines) and
# the buildi+ JCX producer's. Each provision keys its own registered
# world; stacked constructions carry the RAW chain ordinal (chain_posNN
# counts unscored links too), and isolated runs carry no position — their
# baseline is the shared expiry world.
_STACK_CHAIN = {"stacked_chained": "f0af251", "jcx_stacked": "jcx_producer"}


def stack_baseline_descriptor(mode: str, provision_id: str) -> dict:
    return {
        "policy": "obbba_stack_below",
        "chain": _STACK_CHAIN[mode],
        "provision": provision_id,
    }


def _obbba_baseline_key(mode: str, provision_id: str) -> str:
    if mode == "isolated":
        return _ISOLATED_KEY
    return baseline_key(stack_baseline_descriptor(mode, provision_id))


# Per-country ingest configuration (#62). run_prefix values must never be
# prefixes of each other: the wholesale replace deletes LIKE '<prefix>%',
# so an overlapping prefix would let one country's ingest delete
# another's results. engine_versions holds the exact pins per release
# (from each release_manifest.json on HF; the artifact's PE values were
# computed at these versions). The UK map is deliberately EMPTY — it is
# populated by the first reform_validation.json a managed Microcosm UK run
# produces, never invented here; until then a UK ingest fails loudly at
# "no artifacts".
# This lane's own transition date, and the UK family's SHARED top-level
# feed literal — every UK ingest must pass the same one or the committed
# data/lanes.json drifts with ingest order (sync_lane_feed's contract).
LANE_UPDATED = "2026-08-17"
FEED_UPDATED = "2026-08-19"
LANE_FEED_META = {
    "source": "Microcosm releases",
    "area": "reform-validation registry (per-release)",
    "mode": 2,
    "country": "UK",
}

COUNTRIES = {
    "US": {
        "raw_dir": RAW,
        "run_prefix": RUN_PREFIX,
        "registry_mark": REGISTRY_MARK,
        "lane": "populace-reform-validation",
        "currency": "usd",
        "engine_versions": {
            "populace-us-2024-f0af251-703bd81a565c-20260620T201958Z": "1.729.0",
            "populace-us-2024-sparse-l0-refit-57k-71a0887-national-only-20260701": "1.752.2",
            "populace-us-2024-buildi-sparse-rmloss100-6e8e929-20260709T034135Z": "1.764.6",
            "populace-us-2024-buildj-sparse-rmloss100-75d5add-20260710T094201Z": "1.764.6",
            "populace-us-2024-buildo-sparse-rmloss100-22bd902-20260722T232627Z": "1.764.6",
            # Certified with policyengine.py 6.2.1 (bundle us-6.2.1); produced
            # locally by microcosm's post-export probe — see the raw file's
            # provenance note.
            "populace-us-2024-spm-20260915": "2.2.1",
            # The ACS local-area release policyengine.py 6.20.x runs state
            # regions on; built with policyengine-us 2.2.1. Its artifact
            # holds only the State reform rows, scored on each state's
            # slice (pipeline/produce_acs_local_state_reforms.py).
            "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z": "2.2.1",
        },
        # Releases whose results ran on the local-area dataset a state
        # report runs on (db.LOCAL_AREA_DATASET), not on a national one.
        # Listed by id, never recognized by name: an unlisted artifact that
        # looks like one (only State reform rows) is refused.
        "local_area_releases": (
            "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z",
        ),
    },
    "UK": {
        "raw_dir": REPO / "sources" / "populace-reform-validation" / "raw_uk",
        "run_prefix": "populace-uk-rv-",
        "registry_mark": "populace_uk_reform_validation",
        "lane": "populace-uk-reform-validation",
        "currency": "gbp",
        "engine_versions": {},
        "local_area_releases": (),
    },
}

# UK artifact publisher -> the CANONICAL source slug the merged UK
# ingests already use. Closed: an unregistered publisher raises rather
# than minting claims under a parallel identity beside the ingested
# 15,858. "hmrc"/"dwp" are the artifact's own shorthand and are NOT the
# claim identities — uk_hmrc and dwp_takeup are.
UK_PUBLISHERS = {
    "hmrc": "uk_hmrc",
    "dwp": "dwp_takeup",
    "obr": "obr",
    "hmt": "hm_treasury",
    "dwp_expenditure": "obr",
}

# Executed-baseline worlds a UK artifact may declare. The US path derives
# real worlds per scoring mode; the UK path used to hard-code current law
# for every row, so a stacked or non-current-law run would have been
# silently mis-stamped. A UK artifact must SAY which world it executed,
# and the value must be a world baselines.py describes.
UK_EXECUTED_BASELINES = {
    "current_law": {"policy": "current_law"},
    "pre_ab2025": {"policy": "pre_ab2025"},
    "pre_frr_uc_deductions": {"policy": "pre_frr_uc_deductions"},
    "hmrc_indexed_baseline_spring_2025": {
        "policy": "hmrc_indexed_baseline_spring_2025"
    },
}


def _uk_executed_baseline(artifact: dict, release_id: str) -> str:
    declared = artifact.get("executed_baseline")
    if declared is None:
        raise ValueError(
            f"{release_id}: a UK reform-validation artifact must declare "
            "`executed_baseline` — the executed world is result provenance "
            "and cannot be assumed to be current law "
            f"(known: {sorted(UK_EXECUTED_BASELINES)})"
        )
    if declared not in UK_EXECUTED_BASELINES:
        raise ValueError(
            f"{release_id}: unregistered executed_baseline {declared!r} — "
            "register the world in scorecard_db/baselines.py and add it "
            "here deliberately"
        )
    return baseline_key(UK_EXECUTED_BASELINES[declared])


def _resolve_existing_claim(db, claim) -> str | None:
    """The claim_id of the ONE ingested claim this row is about, or None.

    A neutral UK row that mints a fresh claim creates a parallel identity
    beside the canonical UK catalog rather than attaching a PE result to
    it. Resolution is exactly-one-match or nothing: two matches are an
    ambiguity a human must resolve, never a silent pick.
    """
    cond = claim.conditions
    rows = db.conn.execute(
        "SELECT claim_id FROM external_scores"
        " WHERE source = ? AND metric = ? AND period = ?"
        "   AND unit_concept = ?"
        "   AND IFNULL(json_extract(conditions, '$.program'), '') = ?"
        "   AND IFNULL(json_extract(conditions, '$.geography'), '') = ?"
        "   AND IFNULL(json_extract(conditions, '$.country'), 'US') = 'UK'",
        (
            claim.source,
            claim.metric.value,
            claim.period,
            claim.unit_concept.value,
            cond.get("program", ""),
            cond.get("geography", ""),
        ),
    ).fetchall()
    if len(rows) > 1:
        raise ValueError(
            f"{claim.source}/{cond.get('program')}/{claim.period}: "
            f"{len(rows)} ingested claims match this row — resolve the "
            "ambiguity deliberately (claim_id-direct), never pick one"
        )
    return rows[0][0] if rows else None


# US alias kept for the module's own US-specific tables below. These are
# the hand-pinned US releases (the historical backfill plus the locally
# produced spm-20260915); a genuinely new release arriving from the
# automated backfill (tools/reform_validation/) carries its own pin in the
# artifact's ``engine`` block, so it ingests without a code edit here — see
# ``_base_engine``.
ENGINE_VERSIONS = COUNTRIES["US"]["engine_versions"]


# The closed vocabulary of OBBBA scoring modes. A release the historical
# OBBBA_SCORING_MODE table below doesn't name must SAY how it scored OBBBA
# in the artifact (backfill.py stamps ``obbba_scoring_mode``); we never
# guess a default, because a silent wrong mode reads as release-over-release
# drift. ``_obbba_scoring_mode`` resolves and validates against this set.
VALID_OBBBA_SCORING_MODES = frozenset({"stacked_chained", "isolated", "jcx_stacked"})


def _obbba_scoring_mode(release_id: str, artifact: dict) -> str:
    """Resolve the release's OBBBA scoring mode, failing loudly.

    Hand-pinned releases are named in OBBBA_SCORING_MODE
    (authoritative). Any other release must carry an explicit, valid
    ``obbba_scoring_mode`` in its artifact — the current producer stamps
    ``jcx_stacked`` (backfill.py), but we validate rather than assume, so a
    producer that changes its stacking can't slip through as drift."""
    mode = OBBBA_SCORING_MODE.get(release_id) or artifact.get("obbba_scoring_mode")
    if mode not in VALID_OBBBA_SCORING_MODES:
        raise SystemExit(
            f"{release_id}: OBBBA scoring mode {mode!r} is missing or not in "
            f"{sorted(VALID_OBBBA_SCORING_MODES)} — the artifact must carry a "
            "valid `obbba_scoring_mode` (backfill.py stamps it) or the release "
            "must be added to OBBBA_SCORING_MODE. Refusing to guess a default."
        )
    return mode


_ATTESTATION_REQUIRED = ("producer_commit", "driver_commit", "h5_sha256")
_HEX = re.compile(r"\A[0-9a-f]+\Z")


def _validate_attestation(
    release_id: str, artifact: dict, engine_versions: dict | None = None
) -> None:
    """Consume AND VERIFY the provenance attestation the automation stamps.
    Hand-pinned releases (the country's ``engine_versions`` map in
    COUNTRIES) predate it and are exempt; a genuinely-new
    (automation-produced) release must carry a complete block whose fields are
    well-FORMED and CROSS-CONSISTENT with the artifact it describes. Presence
    alone (the prior check) let a forged block through — junk commits,
    ``h5_sha256="x"``, an ``engine=9.9.9`` that disagreed with the artifact
    (re-gate blocker 6/2). The producer independently verifies the same fields
    (rehashes the H5, reads back installed engine versions); this is the
    ingest-side gate on a committed raw artifact."""
    pins = ENGINE_VERSIONS if engine_versions is None else engine_versions
    if release_id in pins:
        return
    att = artifact.get("_attestation")
    if not isinstance(att, dict):
        raise SystemExit(
            f"{release_id}: no _attestation block — the automated backfill "
            "stamps one; refusing to ingest un-attested provenance."
        )
    missing = [
        k
        for k in _ATTESTATION_REQUIRED
        if not att.get(k) or str(att.get(k)).strip().lower() == "unknown"
    ]
    if missing:
        raise SystemExit(
            f"{release_id}: _attestation has missing/unknown fields {missing} "
            "— refusing to ingest incomplete provenance."
        )
    # Format: h5_sha256 is 64 lowercase hex; commit ids are 7-64 hex.
    h5 = str(att["h5_sha256"]).strip().lower()
    if len(h5) != 64 or not _HEX.match(h5):
        raise SystemExit(
            f"{release_id}: _attestation.h5_sha256 is not a 64-char sha256 ({h5!r})."
        )
    for k in ("producer_commit", "driver_commit"):
        v = str(att[k]).strip().lower()
        if not (7 <= len(v) <= 64) or not _HEX.match(v):
            raise SystemExit(
                f"{release_id}: _attestation.{k} is not a git sha ({att[k]!r})."
            )
    # Cross-consistency with the artifact the block claims to describe: the
    # attested id and BOTH engine versions must match the artifact's own
    # `engine` block (which drives _base_engine / the pe_results stamp), so a
    # forged engine can't ride in behind a plausible-looking attestation.
    # The attested id is REQUIRED: an absent one used to pass this check
    # vacuously, which is a presence-style gate (re-gate round 3, finding 2).
    if att.get("release_id") != release_id:
        raise SystemExit(
            f"{release_id}: _attestation.release_id {att.get('release_id')!r} "
            "is missing or mismatches the artifact's release_id."
        )
    engine = artifact.get("engine") or {}
    for k in ("policyengine_us", "policyengine_core"):
        av, ev = att.get(k), engine.get(k)
        if av is None or ev is None or str(av) != str(ev):
            raise SystemExit(
                f"{release_id}: _attestation.{k}={av!r} inconsistent with "
                f"artifact.engine.{k}={ev!r}."
            )


def _base_engine(
    release_id: str,
    artifact: dict,
    engine_versions: dict | None = None,
    country: str = "US",
) -> str:
    """Resolve the release's engine pin.

    Hand-pinned releases are in the country's ``engine_versions`` map in
    COUNTRIES (authoritative, including the l0-refit subtlety where the
    release was built at 1.752.2 but named 1.729.0 rows offline — that lives
    in ENGINE_OVERRIDES). A new US release from the automated backfill
    self-describes: backfill.py stamps the release_manifest's versions into
    the artifact's ``engine`` block, so no hand-edit is needed to ingest it.
    The self-describing fallback reads ``engine.policyengine_us`` and so is
    US-only; any other country still needs its pin in COUNTRIES."""
    pins = ENGINE_VERSIONS if engine_versions is None else engine_versions
    pin = pins.get(release_id)
    if pin is not None:
        return pin
    if country == "US":
        pin = (artifact.get("engine") or {}).get("policyengine_us")
        if pin:
            return str(pin)
        raise SystemExit(
            f"{release_id}: no engine pin — not in the US engine_versions map "
            "in COUNTRIES and the artifact carries no engine.policyengine_us "
            "block. Re-run the backfill (it stamps the pin) or add the "
            "release_manifest.json pin."
        )
    raise SystemExit(
        f"{release_id}: no engine pin — missing from the {country} "
        "engine_versions map in COUNTRIES — add its release_manifest.json pin"
    )


# Pin overrides an artifact documents about itself, keyed per category and
# per row id. The l0-refit backfill note names three offline batches scored
# at 1.729.0 on the released H5 (the release itself was built at 1.752.2):
# "State reform rows appended offline … at policyengine-us 1.729.0", the
# microcosm#345 expansion's "7 new program levels (VA/OH/MO/SC EITC-family,
# CO FAC, ID/UT CTC) + 18-row federal EITC by state suite … scored locally
# at pe-us 1.729 on the release H5".
_L0 = "populace-us-2024-sparse-l0-refit-57k-71a0887-national-only-20260701"
_L0_OFFLINE_PROGRAM_LEVELS = (
    "state_va_eitc_cli",
    "state_oh_eitc",
    "state_mo_wftc",
    "state_sc_eitc",
    "state_co_fac",
    "state_id_ctc",
    "state_ut_ctc",
)
ENGINE_OVERRIDES = {
    _L0: {
        "categories": {
            "State reform": "1.729.0",
            "Federal EITC by state": "1.729.0",
        },
        "ids": {i: "1.729.0" for i in _L0_OFFLINE_PROGRAM_LEVELS},
    },
}

# How each release scored the OBBBA provisions, recorded in
# pe_construction so a scoring-mode change can't masquerade as
# release-over-release drift. f0af251 is a STACK — within each measure
# group, every provision's baseline_total equals the previous provision's
# reform_total (the estate/gift row interleaves on its own tax head) —
# but not the buildi+ producer stack: its chain runs through the
# pre-scope-fix exemption row and a separate senior-deduction link, so it
# gets its own label. l0-refit's note speaks only for itself: "this
# release's OBBBA effects were scored in isolation against pre-OBBBA law …
# not stacked; the stacked producer applies from the next release"
# (verified: its 17 income-tax rows share one 2,735.78B baseline; the
# estate/gift row is a different tax head).
OBBBA_SCORING_MODE = {
    "populace-us-2024-f0af251-703bd81a565c-20260620T201958Z": ("stacked_chained"),
    "populace-us-2024-sparse-l0-refit-57k-71a0887-national-only-20260701": "isolated",
    "populace-us-2024-buildi-sparse-rmloss100-6e8e929-20260709T034135Z": "jcx_stacked",
    "populace-us-2024-buildj-sparse-rmloss100-75d5add-20260710T094201Z": "jcx_stacked",
    "populace-us-2024-buildo-sparse-rmloss100-22bd902-20260722T232627Z": "jcx_stacked",
    "populace-us-2024-spm-20260915": "jcx_stacked",
}

# Registry OBBBA row id -> the JCX-35-25 provision label the harvest keyed
# its claims on (conditions["provision"]). Hand-verified against both the
# FY2026 and FY2027 harvest values; ingest re-verifies numerically and
# fails loudly on drift. This is the issue-#15 resolution: the harvested
# claims are canonical, the registry's per-release PE results attach to
# them instead of minting duplicate jct claims.
OBBBA_PROVISIONS = {
    "obbba_reduced_rates": "1. Extension and limited enhancement of reduced rates [1]",
    "obbba_standard_deduction": "2. Extension and enhancement of increased standard deduction [1]",
    "obbba_personal_exemption_termination": "3. Termination of deduction for personal exemptions other than temporary senior deduction [1]",
    "obbba_child_tax_credit": "4. Extension and enhancement of increased child tax credit [1]",
    "obbba_qbi_deduction": "5. Extension and enhancement of deduction for qualified business income",
    "obbba_estate_gift_exemption": "6. Extension and enhancement of increased estate and gift tax exemption amounts",
    "obbba_amt": "7. Extension of increased alternative minimum tax exemption amounts, modification of phaseout thresholds, and increased threshold phaseout rate",
    "obbba_mortgage_interest_limit": "8. Extension of limitation on deduction for qualified residence interest [1]",
    "obbba_casualty_loss_limit": "9. Extension and modification of limitation on casualty loss deduction [1]",
    "obbba_misc_itemized_deductions": "10. Termination of miscellaneous itemized deductions other than educator expenses",
    "obbba_itemized_tax_benefit_limit": "11. Limitation on tax benefit of itemized deductions",
    "obbba_salt_limit": "20. Limitation on individual deductions for certain State and local taxes [1]",
    "obbba_no_tax_on_tips": "1. No tax on tips (sunset 12/31/28) [5]",
    "obbba_no_tax_on_overtime": "2. No tax on overtime (sunset 12/31/28)",
    "obbba_auto_loan_interest": "3. No tax on car loan interest",
    "obbba_cdcc": "5. Enhancement of child and dependent care tax credit [1]",
    "obbba_charitable_nonitemizer_deduction": "4. Permanent and expanded reinstatement of partial deduction for charitable contributions of individuals who do not elect to itemize",
    "obbba_charitable_floor": "5. 0.5 percent floor on deduction of contributions made by individuals",
}

# Repeal rows whose benchmark deliberately differs from the matching
# "actual" row because neutralizing one program mechanically removes
# others. IL: il_ctc is defined as a percentage of il_eitc, so the repeal
# measures — and its benchmark quotes — the combined EITC+CTC actuals
# (the artifact's own entanglement note). These become their own claims.
REPEAL_BUNDLES = {
    "state_repeal_il_eitc": "il_eitc+il_ctc",
}

# Descriptive conditions the artifacts state about their own benchmarks
# (issue #9: descriptive, never normative). IL's bundle sums an IDOR
# TY2023 EITC actual with the IL GOMB TY2024 CTC budget ESTIMATE ($50M);
# KS HB2629's benchmark is "KDOR's single-tax-year liability simulation
# (-$10.4M on TY2024 data)" for TY2026 policy; UT's benchmark counts
# "amount CLAIMED (avg ~$1,007 = the per-child amount, i.e. pre-offset)"
# while PE's ut_ctc is the nonrefundable, liability-capped credit.
ROW_CONDITIONS = {
    "state_repeal_il_eitc": {
        "data_vintage": "ty2023_eitc_actual+ty2024_ctc_estimate",
    },
    "state.ks.hb2629": {"data_vintage": "ty2024_data"},
    "state_ut_ctc": {"benchmark_concept": "amount_claimed_pre_offset"},
}

# Rows the artifact itself flags as measuring a different concept than the
# PE variable (UT: "treat large errors as a concept flag first") — their
# results are concept_mismatch, never comparable.
STATUS_OVERRIDES = {
    "state_ut_ctc": ComparisonStatus.CONCEPT_MISMATCH,
}

_STATES = {
    "al",
    "ak",
    "az",
    "ar",
    "ca",
    "co",
    "ct",
    "de",
    "dc",
    "fl",
    "ga",
    "hi",
    "id",
    "il",
    "in",
    "ia",
    "ks",
    "ky",
    "la",
    "me",
    "md",
    "ma",
    "mi",
    "mn",
    "ms",
    "mo",
    "mt",
    "ne",
    "nv",
    "nh",
    "nj",
    "nm",
    "ny",
    "nc",
    "nd",
    "oh",
    "ok",
    "or",
    "pa",
    "ri",
    "sc",
    "sd",
    "tn",
    "tx",
    "ut",
    "vt",
    "va",
    "wa",
    "wv",
    "wi",
    "wy",
}

_SOI_TAXES = {
    "income_tax",
    "alternative_minimum_tax",
    "net_investment_income_tax",
    "self_employment_tax",
}


def _pe_block(row: dict) -> dict:
    """The row's PE block. The producer keyed it "populace" until the repo
    became microcosm; releases from then on key it "microcosm"."""
    block = row.get("populace", row.get("microcosm"))
    if block is None:
        raise KeyError(f"{row['id']}: no populace/microcosm PE block")
    return block


def _state_of(row: dict) -> str | None:
    """State code from the row's measure or id prefix, else None."""
    for token in (
        (_pe_block(row).get("measure") or "").split("_")[0],
        row["id"]
        .removeprefix("state_repeal_")
        .removeprefix("state_")
        .removeprefix("fed_eitc_")
        .split("_")[0],
        row["id"].rsplit("_", 1)[-1],
    ):
        if token in _STATES:
            return token.upper()
    return None


def _publisher(row: dict, country: str = "US") -> str:
    src = row["jct"].get("source") or ""
    cat = row["category"]
    # Country-neutral categories carry their publisher explicitly — the
    # inference below is US vocabulary and never runs for them.
    if cat in ("Reform", "Program actual"):
        publisher = row["jct"].get("publisher")
        if not publisher:
            raise ValueError(
                f"{row['id']}: neutral category {cat!r} needs jct.publisher"
            )
        if country == "UK":
            # Map to the CANONICAL source slug the merged UK ingests use,
            # so results attach to the existing catalog instead of
            # standing up "hmrc" beside "uk_hmrc".
            if publisher not in UK_PUBLISHERS:
                raise ValueError(
                    f"{row['id']}: unregistered UK publisher {publisher!r} "
                    f"(known: {sorted(UK_PUBLISHERS)}) — a new publisher is "
                    "mapped to a canonical source slug deliberately, never "
                    "passed through as a parallel identity"
                )
            return UK_PUBLISHERS[publisher]
        return publisher
    if cat in ("IRS SOI actual",):
        return "irs_soi"
    if cat == "Federal EITC by state":
        return "irs"
    if cat == "Census state SPM":
        return "census"
    if cat == "Mechanical check":
        return "census_pep"
    if cat in ("OBBBA", "JCT tax expenditure"):
        return "jct"
    if cat in ("Tax expenditure", "Federal reform"):
        if "JCX" in src or src.startswith("JCT"):
            return "jct"
        if "Treasury" in src:
            return "treasury"
        if "CBO" in src:
            return "cbo"
        raise ValueError(f"cannot derive publisher for {row['id']}: {src!r}")
    state = _state_of(row)
    if state is None:
        raise ValueError(f"cannot derive state for {row['id']}")
    if cat == "State reform":
        return f"{state.lower()}_fiscal_note"
    if cat in ("State program", "State program actual"):
        return f"{state.lower()}_admin"
    raise ValueError(f"unmapped category {cat!r} ({row['id']})")


# The year a claim describes, parsed from the benchmark's window string.
# Returns (period, time_basis, period_start, period_end, window_kind).
_SINGLE_TY = re.compile(r"single tax year (\d{4})")
_AVG_3YR = re.compile(r"^(\d{4})-(\d{4}) 3-year average$")
_BIENNIUM = re.compile(r"\((\d{4})-(\d{2}) biennium")
_FY_SPAN = re.compile(r"\bFY(\d{4})-(\d{2})\b")
_FY = re.compile(r"\bFY(\d{4})\b")
_TY_CY = re.compile(r"\b(?:TY|CY)(\d{4})\b")
# UK financial-year label as every merged UK ingest writes it: "2026-27",
# with or without an FY prefix. Period is the END year — the convention of
# every LIVE claim in the DB (models.py, `fy`).
_UK_FY = re.compile(r"^(?:FY)?(\d{4})-(\d{2})$")


def _parse_window(
    window: str | None, fallback: int
) -> tuple[int, TimeBasis, int | None, int | None, str | None]:
    w = (window or "").strip()
    if not w or w.startswith("annual"):
        return fallback, TimeBasis.ANNUAL, None, None, None
    if m := _SINGLE_TY.search(w):
        # JCT FY-straddled scores of a one-year policy ("FY2021+FY2022
        # (single tax year 2021)") describe that tax year.
        return int(m.group(1)), TimeBasis.ANNUAL, None, None, None
    if m := _AVG_3YR.match(w):
        start, end = int(m.group(1)), int(m.group(2))
        return end, TimeBasis.ANNUAL, start, end, "annual_average"
    if m := _BIENNIUM.search(w):
        # "per year (2025-27 biennium ÷ 2)": the 2025-27 biennium spans
        # FY2026+FY2027; the value is the per-fiscal-year average.
        start = int(m.group(1)) + 1
        end = int(m.group(1)) // 100 * 100 + int(m.group(2))
        return end, TimeBasis.FISCAL_YEAR, start, end, "annual_average"
    if m := _FY_SPAN.search(w):
        # "FY2024-25" / "first full year (FY2027-28)": a state fiscal year
        # labeled by both calendar years; period is the ending year.
        end = int(m.group(1)) // 100 * 100 + int(m.group(2))
        return end, TimeBasis.FISCAL_YEAR, None, None, None
    if m := _FY.search(w):
        return int(m.group(1)), TimeBasis.FISCAL_YEAR, None, None, None
    if m := _TY_CY.search(w):
        return int(m.group(1)), TimeBasis.ANNUAL, None, None, None
    if re.fullmatch(r"\d{4}", w):
        return int(w), TimeBasis.ANNUAL, None, None, None
    raise ValueError(f"cannot parse claim period from window {window!r}")


def _uk_period(window, fallback: int) -> tuple[int, TimeBasis, str]:
    """(period, time_basis, fy_label) for a UK row.

    UK claims are financial-year claims and must SAY so. A bare "2026"
    used to fall through to the generic annual branch and mint an
    annual-2026 claim with status=comparable — a fail-open identity, and
    an off-by-one against every merged UK ingest, which keys the FY END
    year. The label is required, and the period is that end year.
    """
    w = str(window or fallback).strip()
    m = _UK_FY.match(w)
    if not m:
        raise ValueError(
            f"UK rows are financial-year claims and need an explicit FY "
            f"label ('2026-27'), got window {window!r} — a bare year mints "
            "an annual claim that no UK ingest can join to"
        )
    start = int(m.group(1))
    if (start + 1) % 100 != int(m.group(2)):
        raise ValueError(f"UK FY label {w!r}: suffix is not start year + 1")
    return start + 1, TimeBasis.FISCAL_YEAR, f"{start}-{m.group(2)}"


def _map_row(
    row: dict,
    currency: UnitConcept = UnitConcept.USD,
    default_geo: str = "US",
    registry_mark: str = REGISTRY_MARK,
    country: str = "US",
) -> tuple[ExternalScore, str] | None:
    """(claim, pe_construction) for one artifact row; None -> skip.

    OBBBA and matching-benchmark "State program" repeal rows never reach
    here — ingest() routes them (harvest attachment / drop) first.
    currency/default_geo come from the country config; the US categories
    keep their historical USD/US literals untouched.
    """
    value = row["jct"].get("score")
    if value is None:
        return None
    cat = row["category"]
    measure = _pe_block(row).get("measure") or ""
    window = row["jct"].get("window")
    period_start = period_end = window_kind = None
    if country == "US":
        period, time_basis, period_start, period_end, window_kind = _parse_window(
            window, int(row["period"])
        )
        conditions: dict[str, str] = {}
    else:
        period, time_basis, fy_label = _uk_period(window, int(row["period"]))
        # country in CONDITIONS, not only in publication: the exporter and
        # the app's country view read conditions["country"] (its absence
        # IS "US"), so a publication-only stamp filed UK rows under US.
        # US claims stay country-less, so their claim ids are unchanged.
        conditions: dict[str, str] = {"country": country, "fy": fy_label}
    if window_kind:
        conditions["window_kind"] = window_kind
    state = _state_of(row)
    reform: ReformRef = BASELINE
    construction = f"level:{measure}"

    if cat == "Reform":
        # Country-neutral scored reform delta (the non-US artifact
        # contract; see module docstring).
        metric, uc, kind = Metric.REVENUE_CHANGE, currency, currency.value
        reform = ReformRef(
            framework="policy_ref",
            reform={"policy": row["id"], "registry": registry_mark},
        )
        conditions["geography"] = default_geo
        construction = f"reform_delta:{measure}"
    elif cat == "Program actual":
        # Country-neutral benefit-cost level.
        metric, uc, kind = Metric.BENEFIT_COST, currency, currency.value
        conditions["geography"] = default_geo
        conditions["program"] = measure or row["id"]
    elif cat in ("Federal reform", "State reform", "Mechanical check"):
        metric, uc, kind = Metric.REVENUE_CHANGE, UnitConcept.USD, "usd"
        if cat == "Mechanical check":
            metric = Metric.BENEFIT_COST
        baseline = None
        # CBO's rate option (Dec 2024) is scored against pre-OBBBA current
        # law — a non-current baseline that must ride on the ReformRef,
        # mirrored into conditions for queryability.
        if row["id"] == "federal.cbo_rates_plus_1pt":
            baseline = {"policy": "pre_obbba_current_law"}
            conditions["baseline_policy"] = "pre_obbba_current_law"
        reform = ReformRef(
            framework="policy_ref",
            reform={"policy": row["id"], "registry": registry_mark},
            baseline=baseline,
        )
        conditions["geography"] = state or "US"
        construction = f"reform_delta:{measure}"
    elif cat == "State program":
        # Only bundle repeals reach here (ingest() drops the rest): the
        # repeal's benchmark quotes combined program actuals, a claim the
        # direct per-program rows don't carry.
        program = REPEAL_BUNDLES[row["id"]]
        metric, uc, kind = Metric.BENEFIT_COST, UnitConcept.USD, "usd"
        conditions["geography"] = state or "US"
        conditions["program"] = program
        construction = f"repeal_delta:{measure}"
    elif cat == "State program actual":
        program = row["id"].removeprefix("state_")
        metric, uc, kind = Metric.BENEFIT_COST, UnitConcept.USD, "usd"
        conditions["geography"] = state or "US"
        conditions["program"] = program
    elif cat == "Federal EITC by state":
        metric, uc, kind = Metric.BENEFIT_COST, UnitConcept.USD, "usd"
        conditions["geography"] = row["id"].rsplit("_", 1)[-1].upper()
        conditions["program"] = "eitc"
    elif cat == "IRS SOI actual":
        uc, kind = UnitConcept.USD, "usd"
        conditions["geography"] = "US"
        if measure in _SOI_TAXES:
            metric = Metric.TAX_LIABILITY
            conditions["tax"] = measure
        else:
            metric = Metric.TAX_CREDITS_APPLIED
            conditions["program"] = measure
    elif cat in ("Tax expenditure", "JCT tax expenditure"):
        metric, uc, kind = Metric.TAX_EXPENDITURE, UnitConcept.USD, "usd"
        conditions["geography"] = "US"
        program = (
            row["id"].split(".")[-2]
            if cat == "JCT tax expenditure"
            else row["id"].removeprefix("te_")
        )
        conditions["program"] = program
        construction = f"repeal_delta:{measure}"
    elif cat == "Census state SPM":
        metric, uc, kind = Metric.POVERTY_RATE, UnitConcept.SHARE, "share"
        geo = row["id"].rsplit("_", 1)[-1]
        conditions["geography"] = geo.upper() if geo != "us" else "US"
        if "child" in row["id"]:
            conditions["subgroup"] = "children_under_18"
    else:
        raise ValueError(f"unmapped category {cat!r} ({row['id']})")

    conditions.update(ROW_CONDITIONS.get(row["id"], {}))
    relationship = "held_out"
    if (
        cat in ("JCT tax expenditure", "IRS SOI actual")
        and row["id"] not in SOI_HELD_OUT
    ) or cat in IN_SAMPLE_CATEGORIES:
        relationship = "consumed_as_target"

    return (
        ExternalScore(
            source=_publisher(row, country),
            metric=metric,
            unit_concept=uc,
            period=period,
            time_basis=time_basis,
            period_start=period_start,
            period_end=period_end,
            value=float(value),
            conditions=conditions,
            reform=reform,
            calibration_relationship=relationship,
            source_column=row["id"],
            publication={
                "title": row["jct"].get("source") or "",
                "url": row["jct"].get("source_url") or "",
                "score_type": row["jct"].get("score_type") or "",
                "window": window or "",
                "name": row.get("name") or "",
                "registry": registry_mark,
            },
            value_kind=kind,
        ),
        construction,
    )


def _pe_value(row: dict, construction: str) -> float:
    """The PE computation for a row, by construction.

    Levels live in baseline_total, except in early artifacts (l0-refit and
    before) which wrote the level into budget_effect; deltas always live in
    budget_effect. A mapped row without a value is a producer bug — fail.
    """
    pop = _pe_block(row)
    if construction.startswith("level:"):
        value = pop.get("baseline_total")
        if value is None:
            value = pop.get("budget_effect")
    else:
        value = pop.get("budget_effect")
    if value is None:
        raise ValueError(f"{row['id']}: no PE value for {construction}")
    return float(value)


def _status(row: dict, claim: ExternalScore, construction: str) -> ComparisonStatus:
    """comparable only when the claim's quantity is what PE computed.

    PE values are single-calendar-year liability at the row's simulation
    period — any fiscal-year claim, vintage-shifted level backtest, window
    average, repeal-delta construction, or stated approximation is
    constructed, not comparable.
    """
    if row["id"] in STATUS_OVERRIDES:
        return STATUS_OVERRIDES[row["id"]]
    sim_period = _pe_block(row).get("period") or row["period"]
    if (
        row["jct"].get("score_type") in ("approximation", "tax_expenditure")
        # MI HB4170's window is "annual (approximate)" with a fiscal_note
        # score_type — the window's own hedge counts too.
        or "approximate" in (row["jct"].get("window") or "")
        or construction.startswith("repeal_delta")
        or claim.time_basis == TimeBasis.FISCAL_YEAR
        or claim.period != int(sim_period)
        or claim.period_start is not None
    ):
        return ComparisonStatus.CONSTRUCTED
    return ComparisonStatus.COMPARABLE


def _release_timestamp(release_id: str) -> str:
    tail = release_id.rsplit("-", 1)[-1]
    if "T" in tail and len(tail) >= 15:
        return f"{tail[0:4]}-{tail[4:6]}-{tail[6:8]}T{tail[9:11]}:{tail[11:13]}:{tail[13:15]}"
    if len(tail) == 8 and tail.isdigit():  # date-only ids (l0-refit)
        return f"{tail[0:4]}-{tail[4:6]}-{tail[6:8]}T00:00:00"
    raise ValueError(f"cannot parse release timestamp from {release_id!r}")


def _harvest_claim(db: ScorecardDB, provision: str, period: int) -> dict | None:
    rows = db.conn.execute(
        "SELECT claim_id, value FROM external_scores"
        " WHERE source='jct' AND metric='revenue_change'"
        " AND time_basis='fiscal_year' AND period=?"
        " AND json_extract(conditions, '$.bill_version')='JCX-35-25'"
        " AND json_extract(conditions, '$.provision')=?"
        " AND json_extract(publication, '$.registry') IS NULL",
        (period, provision),
    ).fetchall()
    if len(rows) > 1:
        raise ValueError(f"ambiguous harvest claim for {provision!r} FY{period}")
    return dict(rows[0]) if rows else None


def _obbba_results(
    db: ScorecardDB,
    row: dict,
    release_id: str,
    engine: str,
    computed_at: str,
    claims: dict[str, ExternalScore],
    tallies: dict,
    validate: bool,
    position: int,
    country: str = "US",
    run_prefix: str = RUN_PREFIX,
    registry_mark: str = REGISTRY_MARK,
    mode: str | None = None,
) -> list[PEResult]:
    """Attach the registry's OBBBA computation to the canonical harvest
    claims — the FY2026 provision claim, and the FY2027 one when the
    registry carries that benchmark. Same PE value both times (calendar-2026
    liability), so both are constructed comparisons; the construction names
    the release's scoring ``mode`` (resolved+validated by the caller) and the
    CY-for-FY approximation."""
    # OBBBA is a JCT scoring exercise: US-only by construction. A
    # non-US artifact must never reach this path — its rows would take
    # the US run prefix/registry mark and become deletable by the US
    # wholesale-delete, the exact cross-country deletion the disjoint
    # prefixes exist to prevent.
    if country != "US":
        raise ValueError(f"OBBBA rows are US-only; got country {country!r}")
    if mode is None:
        # Direct callers that don't pass a mode get the release's pinned
        # mode, validated — never a guessed default.
        mode = _obbba_scoring_mode(release_id, {})
    provision = OBBBA_PROVISIONS.get(row["id"])
    if provision is None:
        raise ValueError(f"OBBBA row {row['id']} missing from OBBBA_PROVISIONS")
    measure = _pe_block(row).get("measure") or ""
    pe_value = _pe_value(row, f"reform_delta:{measure}")
    results = []
    for fy, score in (
        (2026, row["jct"].get("score")),
        (2027, row["jct"].get("score_fy2027")),
    ):
        if score is None:
            continue
        found = _harvest_claim(db, provision, fy)
        if found is not None:
            # Guard the id->provision mapping numerically — but only
            # against the latest artifact: its benchmarks carry the 7/06
            # transcription audit (e.g. mortgage FY2027 3,398M -> 3,110M),
            # while older artifacts keep their superseded columns.
            if validate and abs(found["value"] - score) > max(2e6, 1e-3 * abs(score)):
                raise ValueError(
                    f"{row['id']} FY{fy}: registry benchmark {score:,.0f}"
                    f" != harvest claim value {found['value']:,.0f}"
                )
            cid = found["claim_id"]
            tallies["obbba_attached_results"] += 1
        else:
            # Fresh DB without the harvest (tests): mint a marked claim so
            # the ingest stays self-contained.
            claim = ExternalScore(
                source="jct",
                metric=Metric.REVENUE_CHANGE,
                unit_concept=UnitConcept.USD,
                period=fy,
                time_basis=TimeBasis.FISCAL_YEAR,
                value=float(score),
                conditions={"geography": "US", "scoring": "conventional"},
                reform=ReformRef(
                    framework="policy_ref",
                    reform={"policy": row["id"], "registry": registry_mark},
                ),
                calibration_relationship="held_out",
                source_column=row["id"],
                publication={
                    "title": row["jct"].get("source") or "",
                    "url": row["jct"].get("source_url") or "",
                    "score_type": row["jct"].get("score_type") or "",
                    "window": f"FY{fy}",
                    "name": row.get("name") or "",
                    "registry": registry_mark,
                },
                value_kind="usd",
            )
            cid = claim.claim_id()
            if cid not in claims:
                tallies["obbba_fallback_claims"] += 1
            # Newest artifact wins: releases ingest oldest-first and early
            # artifacts carry superseded benchmark columns (mortgage
            # FY2027 3,398M pre-audit vs 3,110M). The value isn't part of
            # claim_id, so overwriting keeps the id stable.
            claims[cid] = claim
        status, note = ComparisonStatus.CONSTRUCTED, None
        if fy == 2026:
            status, note = _fy2026_timing(
                provision, row["jct"].get("score"), row["jct"].get("score_fy2027")
            )
        results.append(
            PEResult(
                claim_id=cid,
                computed_value=pe_value,
                status=status,
                annotations=[note] if note else [],
                engine_version=engine,
                data_bundle=release_id,
                pe_construction=(
                    f"reform_delta:{measure}:{mode}"
                    + (f":chain_pos{position:02d}" if mode != "isolated" else "")
                    + f":cy2026_for_fy{fy}"
                ),
                run_id=f"{run_prefix}{release_id}",
                computed_at=computed_at,
                baseline_key=_obbba_baseline_key(mode, row["id"]),
            )
        )
    return results


# IRS SOI rows whose quantity no calibration target consumes (diagnosis
# batch 2, B7, extended 2026-10-06). None of the spm-20260915 release's
# 5,659 targets names AMT, education credits, NIIT, self-employment tax or
# the saver's credit in any field, and there is no self-employment-income
# target either; their inputs are disciplined only indirectly through
# income margins, which the doctrine (relationships.py) labels held_out.
# Nonrefundable CTC stays consumed: non_refundable_ctc = ctc -
# refundable_ctc, and both ctc_amount and actc_amount are targets; so do
# refundable CTC and net income tax.
SOI_HELD_OUT = {
    "soi_amt",
    "soi_education_credits",
    "soi_niit",
    "soi_savers_credit",
    "soi_se_tax",
}

# Registry categories whose quantity the release calibrates although the
# registry exports the rows with in_sample=false. "Federal EITC by state"
# (18 rows, IRS EITC Central TY2024 State totals): the spm-20260915
# release targets SOI Historic Table 2 TY2022 State EITC claims and
# amounts, by number of children, for all 51 jurisdictions (510 targets;
# fed_eitc_ny's PE value $3,870,160,244 is the calibrated
# ...state_eitc.ny.ny.eitc_amount estimate). The row measures vintage
# drift, not out-of-sample geography (lane nta-eitc, 2026-10-06).
IN_SAMPLE_CATEGORIES = {"Federal EITC by state"}

_EFFECTIVE: dict[str, str] | None = None


def _jcx_effective(provision: str) -> str:
    """JCX-35-25's verbatim Effective entry for a provision ("" if absent)."""
    global _EFFECTIVE
    if _EFFECTIVE is None:
        _EFFECTIVE = {}
        if JCX_35_25_STAGED.exists():
            for line in JCX_35_25_STAGED.read_text().splitlines():
                r = json.loads(line)
                c = r.get("conditions") or {}
                if (
                    c.get("bill_version") == "JCX-35-25"
                    and r.get("row_kind") == "provision"
                ):
                    _EFFECTIVE[c["provision"]] = r.get("effective_verbatim") or ""
    return _EFFECTIVE.get(provision, "")


def _fy2026_timing(provision: str, score_fy2026, score_fy2027):
    """(status, annotation) for a calendar-2026 liability set against
    JCT's FY2026 receipts (diagnosis batch 2, item A1).

    A provision first applying to taxable years beginning after 12/31/2025
    (or decedents/gifts after it) reaches FY2026 (Oct 2025-Sep 2026) only
    through the TY2026 withholding year, so JCT's FY2026 value is a partial
    ramp and the full-year CY2026 liability is not the same quantity: a
    concept mismatch, compared on FY2027 instead. A provision effective
    from TY2025 mixes the TY2025 settlement with TY2026 withholding in
    FY2026: still constructed, annotated."""
    effective = _jcx_effective(provision)
    share = ""
    if score_fy2026 and score_fy2027:
        share = f" JCT's own FY2026 value is {score_fy2026 / score_fy2027:.0%} of its FY2027 value."
    if effective.endswith("12/31/25"):
        return ComparisonStatus.CONCEPT_MISMATCH, (
            f"JCX-35-25 reports fiscal-year receipts. This provision is effective "
            f"'{effective}', so FY2026 (Oct 2025-Sep 2026) holds only the "
            f"withholding-year part of the TY2026 effect.{share} PolicyEngine "
            "reports one full calendar-2026 liability change: compare with the "
            "FY2027 claim."
        )
    if effective:
        return ComparisonStatus.CONSTRUCTED, (
            f"JCX-35-25 reports fiscal-year receipts. This provision is effective "
            f"'{effective}', so FY2026 mixes the TY2025 settlement with TY2026 "
            "withholding; PolicyEngine reports the calendar-2026 liability change."
        )
    return ComparisonStatus.CONSTRUCTED, None


def ingest_uk(db_path: Path, raw_dir: Path | None = None) -> dict:
    """The UK step for deterministic builds (build_db).

    The UK artifact does not exist yet — issue #79's run produces the
    first one. Until then the lane must still be WRITTEN, as an explicit
    "awaiting artifact" row: a build that simply never invoked the UK
    ingest left the DB indistinguishable from one where the artifact
    existed and was silently ignored, which is the failure this step
    removes. Once the artifact lands, this same call ingests it with no
    further wiring.
    """
    cfg = COUNTRIES["UK"]
    raw_dir = raw_dir or cfg["raw_dir"]
    artifacts = sorted(raw_dir.glob("*.json")) if raw_dir.exists() else []
    if artifacts:
        return ingest(db_path, raw_dir=raw_dir, country="UK")
    from .ingest_harvest import sync_lane_feed

    db = ScorecardDB(db_path)
    with db.conn:
        db.conn.execute(
            LANE_SQL,
            (
                cfg["lane"],
                "registered",
                "0 claims — no Microcosm UK reform_validation.json exists "
                "yet (issue #79 produces the first one); the lane is "
                "declared empty rather than absent",
                LANE_UPDATED,
            ),
        )
    # ...and the lane reaches mission control, filed under UK. Writing it
    # to SQLite alone left it invisible in the app. FEED_UPDATED is the
    # UK family's shared literal (sync_lane_feed's contract).
    sync_lane_feed(
        db,
        REPO / "data" / "lanes.json",
        FEED_UPDATED,
        lanes={cfg["lane"]: LANE_FEED_META},
    )
    db.close()
    return {
        "releases": 0,
        "claims_upserted": 0,
        "results": 0,
        "awaiting_artifact": True,
    }


def _non_rv_fingerprint(
    conn,
    run_prefix: str = RUN_PREFIX,
    registry_mark: str = REGISTRY_MARK,
    lane: str = "populace-reform-validation",
) -> str:
    """Order-independent hash over every row this ingest must NOT touch.

    The rebuild is scoped to the reform-validation slice: it deletes its own
    results (``run_id LIKE 'populace-rv-%'``) and the registry-marked
    external_scores, re-inserts them, and upserts the one
    ``populace-reform-validation`` lane. Everything else — the harvest and
    Urban claims, their results, exhibits, diagnoses, other lanes — must be
    byte-identical before and after. Fingerprinting the complement and
    asserting it is unchanged turns "some rows exist" into a real invariant:
    a bug that dropped or rewrote a non-RV row fails the ingest loudly.

    The slice is per country (#62): the caller passes the country's run
    prefix, registry mark and lane, so a UK ingest excludes its own rows
    and the US slice is part of ITS complement (and vice versa)."""
    import hashlib

    filters = {
        "pe_results": ("run_id NOT LIKE ?", (f"{run_prefix}%",)),
        "external_scores": (
            "COALESCE(json_extract(publication, '$.registry'), '') != ?",
            (registry_mark,),
        ),
        "lanes": ("lane != ?", (lane,)),
    }
    tables = [
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    acc = 0
    for t in tables:
        if t in filters:
            where, params = filters[t]
            cur = conn.execute(f'SELECT * FROM "{t}" WHERE {where}', params)
        else:
            cur = conn.execute(f'SELECT * FROM "{t}"')
        for row in cur:
            digest = hashlib.sha256(repr((t, tuple(row))).encode()).digest()
            acc ^= int.from_bytes(digest, "big")  # XOR: order-independent
    return f"{acc:064x}"


def _row_engine(release_id: str, row: dict, base_engine: str) -> str:
    overrides = ENGINE_OVERRIDES.get(release_id, {})
    return (
        overrides.get("ids", {}).get(row["id"])
        or overrides.get("categories", {}).get(row["category"])
        or base_engine
    )


def _row_definition(row: dict) -> dict:
    """A row without its result: the reform, its window and its benchmark."""
    block = row.get("microcosm") or row.get("populace") or {}
    return {
        **{k: v for k, v in row.items() if k not in ("microcosm", "populace")},
        "microcosm": {k: v for k, v in block.items() if k not in _RESULT_FIELDS},
    }


def _stale_local_area_rows(
    local: dict, national: dict, engine_versions: dict
) -> list[str]:
    """Why a local-area artifact no longer matches a later national one.

    A State reform claim's latest result is its local-area one, so a
    national release that rescored the claim after a registry or engine
    change would otherwise sit in the history with the old local value on
    the headline. Each of the national release's State reform rows must
    have a local-area row with the same definition and benchmark, at the
    same engine pin.
    """
    local_rows = {r["id"]: r for r in local["reforms"]}
    # A release's pin as the ingest resolves it: the hand-kept map, else the
    # engine block an automated backfill stamps into the artifact.
    bases = {
        a["release_id"]: _base_engine(a["release_id"], a, engine_versions)
        for a in (local, national)
    }
    problems = []
    for row in national["reforms"]:
        if row["category"] not in LOCAL_AREA_CATEGORIES:
            continue
        mine = local_rows.get(row["id"])
        if mine is None:
            problems.append(f"{row['id']}: no local-area row")
            continue
        theirs, ours = _row_definition(row), _row_definition(mine)
        changed = sorted(
            k for k in theirs.keys() | ours.keys() if theirs.get(k) != ours.get(k)
        )
        if changed:
            problems.append(f"{row['id']}: {', '.join(changed)} changed")
        engines = (
            _row_engine(local["release_id"], mine, bases[local["release_id"]]),
            _row_engine(national["release_id"], row, bases[national["release_id"]]),
        )
        if engines[0] != engines[1]:
            problems.append(
                f"{row['id']}: engine {engines[0]} here, {engines[1]} nationally"
            )
    return problems


def ingest(db_path: Path, raw_dir: Path | None = None, country: str = "US") -> dict:
    if country not in COUNTRIES:
        raise ValueError(f"unknown country {country!r}; known: {sorted(COUNTRIES)}")
    cfg = COUNTRIES[country]
    raw_dir = raw_dir or cfg["raw_dir"]
    engine_versions = cfg["engine_versions"]
    run_prefix = cfg["run_prefix"]
    registry_mark = cfg["registry_mark"]
    currency = UnitConcept(cfg["currency"])
    db = ScorecardDB(db_path)
    claims: dict[str, ExternalScore] = {}
    results: list[PEResult] = []
    skipped: list[str] = []
    tallies = {
        "superseded_repeal_constructions": 0,
        "obbba_attached_results": 0,
        "obbba_fallback_claims": 0,
        "uk_attached_results": 0,
        "uk_minted_claims": 0,
    }
    releases = sorted(raw_dir.glob("*.json"), key=lambda p: _release_timestamp(p.stem))
    if not releases:
        raise SystemExit(f"no artifacts in {raw_dir}")
    artifacts = {path: json.loads(path.read_text()) for path in releases}
    local_area_releases = set(cfg["local_area_releases"])
    for path, artifact in artifacts.items():
        release_id = artifact["release_id"]
        categories = {r["category"] for r in artifact["reforms"]}
        if release_id in local_area_releases:
            # A local-area release is the dataset a state report runs on;
            # national rows stay on the national releases, so an artifact
            # carrying one would mix datasets in a national claim's history.
            others = sorted(categories - LOCAL_AREA_CATEGORIES)
            if others:
                raise SystemExit(
                    f"{release_id}: a local-area artifact holds only "
                    f"{sorted(LOCAL_AREA_CATEGORIES)} rows, not {others}"
                )
        elif categories and categories <= LOCAL_AREA_CATEGORIES:
            raise SystemExit(
                f"{release_id} holds only {sorted(categories)} rows, as a "
                "local-area artifact does, but is not in "
                f"COUNTRIES[{country!r}]['local_area_releases']: list it there "
                "if it ran on a local-area dataset"
            )
    # OBBBA attachment is validated on the newest NATIONAL release: a
    # local-area artifact carries no OBBBA rows.
    local = [p for p in releases if artifacts[p]["release_id"] in local_area_releases]
    national = [p for p in releases if p not in local]
    last_national = national[-1] if national else None
    if local and national and releases.index(national[-1]) > releases.index(local[-1]):
        problems = _stale_local_area_rows(
            artifacts[local[-1]], artifacts[national[-1]], engine_versions
        )
        if problems:
            raise SystemExit(
                f"{local[-1].stem}'s State reform results would stay the latest "
                f"results of their claims, but the later national release "
                f"{national[-1].stem} scored them differently: "
                + "; ".join(problems)
                + ". Rescore them on the local-area release at the national "
                "release's registry and engine "
                "(pipeline/produce_acs_local_state_reforms.py), or remove the "
                "local-area release from local_area_releases."
            )
    for path in releases:
        artifact = artifacts[path]
        release_id = artifact["release_id"]
        dataset = LOCAL_AREA_DATASET if release_id in local_area_releases else None
        executed_key = (
            _CURRENT_LAW_KEY
            if country == "US"
            else _uk_executed_baseline(artifact, release_id)
        )
        base_engine = _base_engine(release_id, artifact, engine_versions, country)
        _validate_attestation(release_id, artifact, engine_versions)
        overrides = ENGINE_OVERRIDES.get(release_id, {})
        computed_at = _release_timestamp(release_id)
        # Resolve+validate the OBBBA scoring mode once per release, and only
        # when the release actually has OBBBA rows — fails loudly on a
        # missing/unknown mode rather than defaulting.
        obbba_mode = (
            _obbba_scoring_mode(release_id, artifact)
            if country == "US"
            and any(r["category"] == "OBBBA" for r in artifact["reforms"])
            else None
        )
        actuals = {
            r["id"]: r["jct"].get("score")
            for r in artifact["reforms"]
            if r["category"] == "State program actual"
        }
        obbba_position = 0  # raw chain ordinal: counts unscored links too
        for row in artifact["reforms"]:
            if row["category"] == "OBBBA":
                obbba_position += 1
            if row["jct"].get("score") is None:
                skipped.append(f"{release_id[:20]}…:{row['id']}")
                continue
            engine = (
                overrides.get("ids", {}).get(row["id"])
                or overrides.get("categories", {}).get(row["category"])
                or base_engine
            )
            if row["category"] == "OBBBA":
                results.extend(
                    _obbba_results(
                        db,
                        row,
                        release_id,
                        engine,
                        computed_at,
                        claims,
                        tallies,
                        mode=obbba_mode,
                        validate=path == last_national,
                        position=obbba_position,
                        country=country,
                        run_prefix=run_prefix,
                        registry_mark=registry_mark,
                    )
                )
                continue
            if row["category"] == "State program":
                actual_id = "state_" + row["id"].removeprefix("state_repeal_")
                if actual_id not in actuals:
                    raise ValueError(f"{row['id']}: no matching actual row")
                if row["id"] not in REPEAL_BUNDLES:
                    # Same external claim as the direct level row, which is
                    # the better construction — keep one result per claim
                    # per release.
                    if row["jct"]["score"] != actuals[actual_id]:
                        raise ValueError(
                            f"{row['id']}: benchmark differs from"
                            f" {actual_id} but is not a known bundle"
                        )
                    tallies["superseded_repeal_constructions"] += 1
                    continue
            mapped = _map_row(row, currency, country, registry_mark, country)
            if mapped is None:
                skipped.append(f"{release_id[:20]}…:{row['id']}")
                continue
            claim, construction = mapped
            annotations: list[str] = []
            if country == "US":
                cid = claim.claim_id()
                claims.setdefault(cid, claim)
            else:
                # Attach to the canonical UK claim when exactly one exists;
                # only mint when the catalog genuinely has nothing.
                existing = _resolve_existing_claim(db, claim)
                if existing is not None:
                    cid = existing
                    tallies["uk_attached_results"] += 1
                    annotations.append(
                        f"attached to ingested claim {cid} "
                        f"({claim.source}/{claim.conditions.get('program')}/"
                        f"{claim.conditions['fy']})"
                    )
                else:
                    cid = claim.claim_id()
                    claims.setdefault(cid, claim)
                    tallies["uk_minted_claims"] += 1
                # PE-UK's engine time_period is the FY START year while the
                # claim keys the END year. Record the offset as RESULT
                # provenance and assert it, so the one-year gap is a stated
                # fact rather than a silent convention.
                engine_period = claim.period - 1
                if claim.period - engine_period != 1:  # pragma: no cover
                    raise ValueError("UK engine-period offset must be exactly one year")
                annotations.append(
                    f"engine_time_period={engine_period} (PE-UK keys the FY "
                    f"START year; the claim keys the END year {claim.period})"
                )
            results.append(
                PEResult(
                    claim_id=cid,
                    computed_value=_pe_value(row, construction),
                    status=_status(row, claim, construction),
                    engine_version=engine,
                    data_bundle=release_id,
                    pe_construction=construction,
                    run_id=f"{run_prefix}{release_id}",
                    computed_at=computed_at,
                    baseline_key=executed_key,
                    annotations=annotations,
                    dataset=dataset,
                )
            )

    seen: set[tuple[str, str]] = set()
    for r in results:
        key = (r.claim_id, r.data_bundle)
        if key in seen:
            raise ValueError(f"duplicate result for claim in release: {key}")
        seen.add(key)
    if tallies["obbba_attached_results"] and tallies["obbba_fallback_claims"]:
        # A partial harvest would silently split provisions between
        # canonical claims and minted fallbacks — refuse the mixed state.
        raise ValueError(
            f"partial JCX-35-25 harvest: "
            f"{tallies['obbba_attached_results']} results attached but "
            f"{tallies['obbba_fallback_claims']} fallback claims minted"
        )

    # All parsing and validation is done — the replacement happens in ONE
    # transaction (deletes, claims, results, lane), so any failure — above
    # or mid-write — leaves the DB exactly as it was. Deletion scope: this
    # module's own results, then every claim it minted last time (marked
    # in publication — never the harvest claims it only attaches results
    # to).
    # Country rides in publication (not conditions), so claim ids are
    # exactly what they were before the country dimension existed.
    for c in claims.values():
        c.publication["country"] = country
    score_rows = [ScorecardDB.score_row(c) for c in claims.values()]
    result_rows = [ScorecardDB.result_row(r) for r in results]
    n_claims, n_results = len(score_rows), len(result_rows)
    # Snapshot the non-RV data so we can prove the rebuild touched only this
    # country's reform-validation slice (issue #53 re-gate blocker 6).
    pre_fingerprint = _non_rv_fingerprint(
        db.conn, run_prefix, registry_mark, cfg["lane"]
    )
    with db.conn:
        db.conn.execute(
            "DELETE FROM pe_results WHERE run_id LIKE ?", (f"{run_prefix}%",)
        )
        db.conn.execute(
            "DELETE FROM external_scores"
            " WHERE json_extract(publication, '$.registry') = ?",
            (registry_mark,),
        )
        db.conn.executemany(SCORES_SQL, score_rows)
        db.conn.executemany(RESULTS_SQL, result_rows)
        db.conn.execute(
            LANE_SQL,
            (
                cfg["lane"],
                "ingested",
                f"{n_claims} claims, {n_results} per-release results "
                f"({len(releases)} releases,"
                f" {tallies['obbba_attached_results']} attached to harvest"
                f" claims); {len(skipped)} unscoreable rows skipped",
                "2026-08-04",
            ),
        )
        # Assert the invariant INSIDE the transaction: raising here rolls the
        # whole rebuild back (sqlite's `with conn` rolls back on exception),
        # so a cross-slice write is ABORTED, not merely detected after the
        # commit already landed the rogue row (blocker 6). Reads inside the
        # transaction see the pending writes, and the RV rebuild's own rows
        # are excluded from the fingerprint, so a correct rebuild is a no-op.
        post_fingerprint = _non_rv_fingerprint(
            db.conn, run_prefix, registry_mark, cfg["lane"]
        )
        if post_fingerprint != pre_fingerprint:
            raise SystemExit(
                "reform-validation ingest changed non-RV data — the rebuild "
                "must only touch its own results, registry-marked claims, and "
                f"the {cfg['lane']} lane (fingerprint "
                f"{pre_fingerprint[:12]} -> {post_fingerprint[:12]}); rolled back."
            )
    cov = db.coverage()
    db.close()
    return {
        "releases": len(releases),
        "claims_upserted": n_claims,
        "results": n_results,
        "skipped": len(skipped),
        **tallies,
        **cov,
    }


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(out), indent=1))
