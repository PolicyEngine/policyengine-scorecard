"""Build the scorecard database from committed inputs — the ONE entrypoint.

The database is a DERIVED artifact: every table is a deterministic
function of the vendored primary sources, staged campaign/RV files, and
feed inputs committed to this repo. It therefore does not live in git
(the committed blob reached 55 MB, and rebuild-vs-committed diffs showed
the blob silently lagging the code: solo exhibits it never received,
placeholder timestamps, unstamped legacy baseline provenance). CI builds
it fresh before the test suite; the publish step uploads the built file
so consumers can fetch instead of rebuilding.

Chain order is dependency order and is part of the contract:
    urban        Urban SotSN claims + platform-era results (tidy CSV)
    harvest      seven 2026-08-02 US source adapters + registry + lanes
    reform_validation  Microcosm RV registry (committed raw artifacts)
    platform     full comparison grid results (data/comparison.json)
    solo         solo-counterfactual results + exhibits
    diagnoses    curated diagnosis rows
    campaign_us  staged day-1/day-2 campaign results (claim matching), the
                us-6.2.1 recompute, and families added after it (Tax
                Foundation CTC expansion, 2026-12-04; CBO budget options and
                JCT tax expenditures, 2026-12-10; Tax Foundation childless
                EITC, 2026-12-15)
    harvest_lane_stages  harvest lanes ingested -> computed where results
                attached (derived from the DB, so the feed can't drift)
    fns_snap_rates  FNS state SNAP participation rates + PE counterparts
    irs_eitc_participation  IRS/Census EITC participation + PE counterparts
    aspe_welfare_indicators  ASPE Indicator 4 (TRIM3/FNS) + PE counterparts
    census_stc  Census STC State income tax collections + PE counterparts
    ca_fiscal_notes  CA FTB fiscal notes (YCTC bills) + PE counterparts
    tracker_state_bills  the state legislative tracker's 73 2026 state bills:
                stored fiscal notes and outside analyses + ACS-local re-scores
    tracker_state_bills_2027  each state bill the tracker approved and scored
                since (a daily pull request): its comparison rows + the
                tracker's published estimate
    student_debt_payments  printed household bills and PE counterparts
    diagnoses_batch3  diagnosis batch 3 on the FNS, EITC and ASPE lanes
    us_admin_outturns  US admin outturns -> data/ledger (Chronicle; no claims)
    uk_externals five UK primary-source families + Chronicle staging
    uk_deductions FRR family
    dwp_pensions  workplace pension participation (ASHE, GB)
    lpc_minimum_wage  LPC coverage + bite (jobs, not people)
    hmt_distributional    HMT Budget distributional analysis (zero claims,
                          declared: 132 chart cells, none digitized)
    obr_divergence        OBR costings divergence decomposition (#59)
    uk_reform_validation  the UK reform-validation lane (declared empty
                          until issue #79's artifact lands)
    uk_thinktanks IFS + Resolution Foundation (independent models)
    ons_etb       ONS effects of taxes and benefits (5 income concepts)
    uk_policy_effects  OBR published economic effects of policy
    produce_uk + campaign_uk  archive-resolved UK reckoner attaches
    uk_benefit_uprating  September 2026 CPI claims + pe-uk benefit-rate
                read-backs (also on the HMT and RF uprating claims)
    uk_childcare_100k  CenTax + CBP costings of removing the £100,000
                  childcare limit, certified-pair counterparts
    fiscal_lab  Fiscal Lab Memo Bill Scores (110 health bills, FY2027-2036
                totals and each year; pe_gap verdicts on the bills, and 15
                score-table line claims with fiscal-lab-comparison results)
    nz_budget_scores New Zealand Treasury Budget score tables (official-only)
    analysis_comparables  pre-publish comparables records (sources/analysis-*)
    be_pit_reform Belgian PIT-reform claims + Axiom result attachments
    be_jrc      JRC EUROMOD-BE model claims + honest demo attachments;
                final so its 2026-08-21 lane update cannot be regressed by
                an older feed sync

Usage:
    PYTHONPATH=. python -m scorecard_db.build_db [data/scorecard.db]
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from pathlib import Path

from be import ingest_jrc_country_report, ingest_pit_reform_2026
from nz import ingest_official_budget_scores

from . import (
    ingest_analysis_comparables,
    ingest_aspe_welfare_indicators,
    ingest_ca_fiscal_notes,
    ingest_campaign,
    ingest_census_stc,
    ingest_diagnoses,
    ingest_dwp_pensions,
    ingest_fiscal_lab,
    ingest_fns_snap_rates,
    ingest_harvest,
    ingest_hmt_distributional,
    ingest_irs_eitc_participation,
    ingest_lpc_minimum_wage,
    ingest_obr_costings,
    ingest_obr_divergence,
    ingest_obr_pmd,
    ingest_obr_pmd_march2026,
    ingest_obr_policy_effects,
    ingest_ons_etb,
    ingest_platform,
    ingest_reform_validation,
    ingest_solo,
    ingest_student_debt_payments,
    ingest_tracker_state_bills,
    ingest_tracker_state_bills_2027,
    ingest_uk_ab2025,
    ingest_uk_benefit_uprating,
    ingest_uk_childcare_100k,
    ingest_uk_deductions,
    ingest_uk_externals,
    ingest_uk_thinktanks,
    ingest_uk_two_child_limit_poverty,
    ingest_urban,
    ingest_us_admin_outturns,
    produce_campaign_uk,
    produce_obr_costings,
    produce_uk_counterparts,
)
from .db import historical_pin_sql


def _assert_every_imported_ingest_runs(steps) -> None:
    """Every ingest module imported at the top must appear in `steps`.

    The chain is one ordered list that many branches add to at the same
    anchor, so `build_db.py` conflicts on nearly every merge — and the
    conflict region splits a step tuple, which means a careless
    resolution either breaks the syntax (loud) or DROPS A STEP (silent).
    A silently dropped step ships a database missing a whole lane while
    every test still passes, because the tests that would notice are the
    ones the dropped ingest brought with it.

    So the import list is the contract: if a module is imported here it
    must run here. Adding an ingest means adding both, and removing one
    means removing both, deliberately.
    """
    registered = set()
    for _, fn in steps:
        registered.update(
            name
            for name in fn.__code__.co_names
            if name.startswith(("ingest_", "produce_"))
        )
    imported = {
        name
        for name in globals()
        if name.startswith(("ingest_", "produce_"))
        and hasattr(globals()[name], "__file__")
    }
    missing = sorted(imported - registered)
    if missing:
        raise SystemExit(
            f"build_db imports {missing} but never runs them. Either the "
            "chain lost a step in a merge resolution (build_db.py conflicts "
            "on nearly every branch, and the conflict splits a step tuple), "
            "or the import is dead. Both are decided deliberately, never "
            "left to a silently shorter database."
        )


def content_hash(db_path: Path) -> str:
    """Order-insensitive logical hash over every table (autoincrement
    ids excluded) — two builds from the same inputs must match."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    digest = hashlib.sha256()
    tables = sorted(
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%'"
        )
    )
    for t in tables:
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})") if r[1] != "id"]
        sel = ", ".join(cols)
        rows = sorted(repr(tuple(r)) for r in conn.execute(f"SELECT {sel} FROM {t}"))
        digest.update(t.encode())
        for row in rows:
            digest.update(row.encode())
    conn.close()
    return digest.hexdigest()


def _assert_deterministic_result_order(db_path: Path) -> None:
    # Physical IDs are excluded from the content hash. Reject rows that
    # still need an ID to break a tie after ordering by pin status, date and
    # the canonical recipe of each superseded comparables pin.
    conn = sqlite3.connect(db_path)
    try:
        ties = conn.execute(
            f"SELECT claim_id, computed_at, {historical_pin_sql('r')}, COUNT(*)"
            " FROM pe_results r GROUP BY 1, 2, 3 HAVING COUNT(*) > 1"
        ).fetchall()
    finally:
        conn.close()
    if ties:
        raise SystemExit(f"pe_results ordering ties: {ties[:3]}")


def build(db_path: Path) -> dict:
    """Build from scratch. Refuses to overwrite an existing file so a
    stale artifact can never absorb a partial chain — delete it first."""
    if db_path.exists():
        raise SystemExit(
            f"{db_path} exists — the build is from-scratch only; delete the "
            "old artifact first (it is derived, nothing is lost)"
        )
    steps = [
        ("urban", lambda: ingest_urban.ingest(db_path)),
        ("harvest", lambda: ingest_harvest.ingest(db_path)),
        ("reform_validation", lambda: ingest_reform_validation.ingest(db_path)),
        ("platform", lambda: ingest_platform.ingest(db_path)),
        ("solo", lambda: ingest_solo.ingest(db_path)),
        ("diagnoses", lambda: ingest_diagnoses.ingest(db_path)),
        ("campaign_us", lambda: ingest_campaign.ingest(db_path)),
        (
            "campaign_us_20261006",
            lambda: ingest_campaign.ingest(db_path, ingest_campaign.STAGED_US_20261006),
        ),
        # Tax Foundation's CTC-expansion options (2026-12-04): counterparts
        # on us-6.2.1 for the claims the harvest step staged from
        # sources/tax-foundation-ctc-expansion.
        (
            "campaign_us_20261204",
            lambda: ingest_campaign.ingest(db_path, ingest_campaign.STAGED_US_20261204),
        ),
        # CBO's budget options (publication 62259, 2026-12-10) and JCT's tax
        # expenditures (JCX-56-26, 2026-12-08): counterparts on us-6.2.1 for
        # the claims the harvest step staged from
        # sources/cbo-budget-options-2026 (lane cbo-budget-options) and
        # sources/jct-tax-expenditures-2026 (each-provision-alone repeal
        # scores). Both families stage in sources/campaign-20261210/us.
        (
            "campaign_us_20261210",
            lambda: ingest_campaign.ingest(db_path, ingest_campaign.STAGED_US_20261210),
        ),
        # Tax Foundation's childless-EITC options (2026-12-15): counterparts
        # on us-6.2.1 for the claims the harvest step staged from
        # sources/tax-foundation-arpa-eitc.
        (
            "campaign_us_20261215",
            lambda: ingest_campaign.ingest(db_path, ingest_campaign.STAGED_US_20261215),
        ),
        (
            "harvest_lane_stages",
            lambda: ingest_harvest.advance_computed_lanes(db_path),
        ),
        # FNS state SNAP participation rates (#2): the first US mode-1
        # source after Urban; claims + federal-rules PE counterparts.
        ("fns_snap_rates", lambda: ingest_fns_snap_rates.ingest(db_path)),
        # IRS/Census EITC participation rates (#2, lane nta-eitc).
        (
            "irs_eitc_participation",
            lambda: ingest_irs_eitc_participation.ingest(db_path),
        ),
        # ASPE Welfare Indicators, Indicator 4 (#2): TANF/SNAP/SSI
        # participation among the eligible (TRIM3 + FNS series).
        (
            "aspe_welfare_indicators",
            lambda: ingest_aspe_welfare_indicators.ingest(db_path),
        ),
        ("census_stc", lambda: ingest_census_stc.ingest(db_path)),
        ("ca_fiscal_notes", lambda: ingest_ca_fiscal_notes.ingest(db_path)),
        (
            "tracker_state_bills",
            lambda: ingest_tracker_state_bills.ingest(db_path),
        ),
        # The bills the tracker approves from the 2027 sessions on, staged
        # by the daily pull request (.github/workflows/tracker-state-bills-pr.yml).
        (
            "tracker_state_bills_2027",
            lambda: ingest_tracker_state_bills_2027.ingest(db_path),
        ),
        ("student_debt_payments", lambda: ingest_student_debt_payments.ingest(db_path)),
        # Diagnosis batch 3 (FNS, EITC, ASPE lanes): after their claims exist.
        ("diagnoses_batch3", lambda: ingest_diagnoses.ingest_batch3(db_path)),
        # US administrative outturns staged for Chronicle (boundary rule
        # 2026-08-02): HUD Picture of Subsidized Households. No claims.
        ("us_admin_outturns", lambda: ingest_us_admin_outturns.ingest(db_path)),
        (
            "uk_externals",
            lambda: (
                ingest_uk_externals.ingest(db_path)
                | {"counterparts": produce_uk_counterparts.produce(db_path)}
            ),
        ),
        ("uk_deductions", lambda: ingest_uk_deductions.ingest(db_path)),
        # DWP workplace pension participation (#98): the first external
        # validation of any pensions quantity in the UK scorecard.
        ("dwp_pensions", lambda: ingest_dwp_pensions.ingest(db_path)),
        # Low Pay Commission (#88): the first external validation of
        # PE-UK's minimum-wage machinery.
        ("lpc_minimum_wage", lambda: ingest_lpc_minimum_wage.ingest(db_path)),
        # A ZERO-claim lane, registered on purpose: HMT publishes the
        # Budget decile impacts as unlabeled chart bars, and without this
        # step a fresh build contained no trace of the lane at all —
        # indistinguishable from never having harvested it.
        (
            "hmt_distributional",
            lambda: ingest_hmt_distributional.ingest(db_path),
        ),
        # The divergence decomposition's artifact vanished on every CI
        # rebuild because nothing registered it; the lane is written
        # either way, so a build says "not run" rather than saying
        # nothing.
        (
            "obr_divergence",
            lambda: ingest_obr_divergence.ingest(db_path),
        ),
        # The UK reform-validation lane. Registered even though issue
        # #79's artifact does not exist yet: without this step a
        # deterministic build silently ignored a future artifact and left
        # the DB indistinguishable from "awaiting artifact".
        (
            "uk_reform_validation",
            lambda: ingest_reform_validation.ingest_uk(db_path),
        ),
        # Two independent UK models (#86), harvested in the 2026-08-02
        # sweep and unused until now.
        ("uk_thinktanks", lambda: ingest_uk_thinktanks.ingest(db_path)),
        # ONS effects of taxes and benefits (#90): the distributional
        # population HMT publishes only as charts.
        ("ons_etb", lambda: ingest_ons_etb.ingest(db_path)),
        (
            "uk_policy_effects",
            lambda: ingest_obr_policy_effects.ingest(db_path),
        ),
        # The OBR-certified costings PR #56's lane scores: 621 Policy
        # Measures Database / EFO Table 3.17 rows keyed to
        # data/uk/obr_measure_reforms.yaml, with announcement-time
        # baselines (#13).
        ("obr_costings", lambda: ingest_obr_costings.ingest(db_path)),
        # The complementary PMD cells: all original tax/spending scores
        # from Budget 1970 onward, with no counterpart prerequisite.
        ("obr_pmd", lambda: ingest_obr_pmd.ingest(db_path)),
        # Edition delta only: November identities and replay sources stay frozen.
        (
            "obr_pmd_march2026",
            lambda: ingest_obr_pmd_march2026.ingest(db_path),
        ),
        # Every Autumn Budget 2025 score (#136): 25 harvest families from
        # 27 producers, keyed to data/uk/ab2025_measures.json, with exact
        # per-family accounting.
        ("uk_ab2025", lambda: ingest_uk_ab2025.ingest(db_path)),
        ("produce_uk", lambda: produce_campaign_uk.produce(db_path)),
        (
            "campaign_uk",
            lambda: ingest_campaign.ingest(db_path, produce_campaign_uk.RESOLVED),
        ),
        # The tranche-3 PolicyEngine counterparts for AB2025 claims (#136):
        # computed on the certified bundle by pipeline/compute_uk_ab2025.py,
        # staged claim_id-direct with the executed pre-Budget world stamped.
        (
            "campaign_uk_ab2025",
            lambda: ingest_campaign.ingest(
                db_path, ingest_uk_ab2025.STAGED_COUNTERPARTS
            ),
        ),
        # #56's computed counterparts: the compute staging resolved to
        # claim ids and executed worlds, then attached like any campaign.
        ("produce_uk_obr_costings", lambda: produce_obr_costings.produce(db_path)),
        (
            "campaign_uk_obr_costings",
            lambda: ingest_campaign.ingest(db_path, produce_obr_costings.RESOLVED),
        ),
        # The pe_gap verdicts for AB2025 claims on measures the certified
        # engine cannot express: a result row AND a diagnosis row carrying
        # the registry's action_link, so the gap is a finding with somewhere
        # to go rather than a blank (#136, gate #9).
        ("uk_ab2025_verdicts", lambda: ingest_uk_ab2025.ingest_verdicts(db_path)),
        # After the HMT (uk_ab2025) and RF (uk_thinktanks) uprating claims
        # exist: the read-backs attach to them by claim_id.
        (
            "uk_benefit_uprating",
            lambda: ingest_uk_benefit_uprating.ingest(db_path),
        ),
        # The £100,000 childcare limit costings: CenTax (Table 4.2) and the
        # Centre for British Progress appendix, with the certified pair's
        # static counterparts and the published dashboard figure as history.
        ("uk_childcare_100k", lambda: ingest_uk_childcare_100k.ingest(db_path)),
        # The two-child limit poverty benchmarks on the certified Microcosm
        # pair: DWP's Budget 2025 note minted here, and new results on the
        # RF and HM Treasury AB2025 claims above, so it runs after them.
        (
            "uk_two_child_limit_poverty",
            lambda: ingest_uk_two_child_limit_poverty.ingest(db_path),
        ),
        # Uprating and two-child poverty both attach results to AB2025 claims.
        ("uk_ab2025_lanes", lambda: ingest_uk_ab2025.advance_lanes(db_path)),
        ("fiscal_lab", lambda: ingest_fiscal_lab.ingest(db_path)),
        ("nz_budget_scores", lambda: ingest_official_budget_scores.ingest(db_path)),
        # Pre-publish comparables (docs/COMPARABLES.md): held-out claims from
        # logged searches, with the analysis's figure where one is attached.
        # Incomplete sources/analysis-* records fail the build.
        (
            "analysis_comparables",
            lambda: ingest_analysis_comparables.ingest(db_path),
        ),
        ("be_pit_reform", lambda: ingest_pit_reform_2026.ingest(db_path)),
        ("be_jrc", lambda: ingest_jrc_country_report.ingest(db_path)),
    ]
    _assert_every_imported_ingest_runs(steps)
    summary: dict = {"steps": {}}
    for name, fn in steps:
        summary["steps"][name] = fn()
    _assert_deterministic_result_order(db_path)
    summary["content_hash"] = content_hash(db_path)
    summary["bytes"] = db_path.stat().st_size
    return summary


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(build(out), indent=1, default=str))
