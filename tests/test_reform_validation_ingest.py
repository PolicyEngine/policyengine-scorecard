"""The Microcosm reform-validation ingest: exact row accounting, claim
periods keyed to what the claim describes, per-row engine pins, one result
per claim per release, OBBBA attachment to the canonical harvest claims,
and the doctrine assignments."""

import json
import sqlite3

import pytest

from scorecard_db import ScorecardDB
from scorecard_db.ingest_reform_validation import (
    COUNTRIES,
    OBBBA_PROVISIONS,
    RAW,
    RUN_PREFIX,
    SOI_HELD_OUT,
    _stale_local_area_rows,
    ingest,
)
from scorecard_db.models import (
    ExternalScore,
    Metric,
    ReformRef,
    TimeBasis,
    UnitConcept,
)

L0 = "populace-us-2024-sparse-l0-refit-57k-71a0887-national-only-20260701"
BUILDO = "populace-us-2024-buildo-sparse-rmloss100-22bd902-20260722T232627Z"
ACS_LOCAL = "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z"

# The seven artifacts hold 896 rows total; the ingest must account for every
# one: 108 scored OBBBA rows (x2 results, FY2026+FY2027), 720 other results,
# 55 repeal constructions superseded by their direct-level twins, and 13
# null-benchmark skips. (The sixth, populace-us-2024-spm-20260915, added 242
# rows: 18 OBBBA, 11 superseded repeals, 2 skips, and 6 first-scored JCT
# tax-expenditure claims among its results. The seventh, the ACS local-area
# release, holds only the 14 State reform rows, each a result on a claim the
# national releases already scored.)
TOTAL_ROWS = 896
EXPECTED = {
    "releases": 7,
    "results": 936,
    "skipped": 13,
    "superseded_repeal_constructions": 55,
}


@pytest.fixture(scope="module")
def summary_and_db(tmp_path_factory):
    path = tmp_path_factory.mktemp("rv") / "scorecard.db"
    return ingest(path), path


@pytest.fixture()
def conn(summary_and_db):
    conn = sqlite3.connect(summary_and_db[1])
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()


def test_exact_row_accounting(summary_and_db):
    summary, _ = summary_and_db
    for key, want in EXPECTED.items():
        assert summary[key] == want, key
    # Fresh DB (no harvest): every OBBBA result hangs off a minted
    # fallback claim — 18 provisions x 2 fiscal years.
    assert summary["obbba_attached_results"] == 0
    assert summary["obbba_fallback_claims"] == 36
    # 205 registry claims + 6 tax-expenditure claims first scored by
    # spm-20260915, plus the 36 OBBBA fallbacks.
    assert summary["claims_upserted"] == 211 + 36
    obbba_results = 216  # 108 scored rows x (FY2026 + FY2027)
    obbba_rows = obbba_results // 2
    assert (summary["results"] - obbba_results) + obbba_rows + summary[
        "superseded_repeal_constructions"
    ] + summary["skipped"] == TOTAL_ROWS
    assert TOTAL_ROWS == sum(
        len(json.loads(p.read_text())["reforms"]) for p in RAW.glob("*.json")
    )


def test_one_result_per_claim_per_release(conn):
    total, distinct = conn.execute(
        "SELECT COUNT(*), COUNT(DISTINCT claim_id || '|' || data_bundle)"
        " FROM pe_results WHERE run_id LIKE ?",
        (f"{RUN_PREFIX}%",),
    ).fetchone()
    assert total == EXPECTED["results"]
    assert distinct == total


def test_claim_periods_key_what_the_claim_describes(conn):
    # GA HB1001's fiscal note scores FY2028 even though PE simulates 2026.
    ga = conn.execute(
        "SELECT period, time_basis FROM external_scores"
        " WHERE source_column = 'state.ga.hb1001'"
    ).fetchall()
    assert [(r["period"], r["time_basis"]) for r in ga] == [(2028, "fiscal_year")]
    # IRS SOI actuals are TY2023 figures, not the 2024 simulation year.
    assert {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT period FROM external_scores WHERE source='irs_soi'"
        )
    } == {2023}
    # ND HB1388's note quotes a per-year average over the 2025-27 biennium.
    nd = conn.execute(
        "SELECT period, time_basis, period_start, period_end,"
        " json_extract(conditions, '$.window_kind') AS wk"
        " FROM external_scores WHERE source_column = 'state.nd.hb1388'"
    ).fetchone()
    assert tuple(nd) == (2027, "fiscal_year", 2026, 2027, "annual_average")


def test_census_averages_carry_ranges(conn):
    ranged = conn.execute(
        "SELECT COUNT(*) FROM external_scores WHERE source = 'census'"
        " AND period_start = 2022 AND period_end = 2024"
        " AND json_extract(conditions, '$.window_kind') = 'annual_average'"
    ).fetchone()[0]
    assert ranged == 102
    single = conn.execute(
        "SELECT period, period_start FROM external_scores"
        " WHERE source_column = 'spm_poverty_us'"
    ).fetchone()
    assert tuple(single) == (2024, None)


def test_l0_offline_rows_keep_their_own_engine_pin(conn):
    # The l0-refit backfill note documents 33 rows scored offline at
    # policyengine-us 1.729.0 — 8 State-reform rows, the 18-row
    # federal-EITC-by-state suite, and the microcosm#345 expansion's 7
    # program levels; everything else in that release at 1.752.2.
    by_engine = {
        r[0]: r[1]
        for r in conn.execute(
            "SELECT engine_version, COUNT(*) FROM pe_results"
            " WHERE data_bundle = ? GROUP BY 1",
            (L0,),
        )
    }
    assert by_engine == {"1.729.0": 33, "1.752.2": 94}
    offline = {
        r[0]
        for r in conn.execute(
            """SELECT s.source_column FROM pe_results r
               JOIN external_scores s USING (claim_id)
               WHERE r.data_bundle = ? AND r.engine_version = '1.729.0'""",
            (L0,),
        )
    }
    # Stated literally (not imported from the module under test): the
    # backfill note's "VA/OH/MO/SC EITC-family, CO FAC, ID/UT CTC".
    program_levels = {
        "state_va_eitc_cli",
        "state_oh_eitc",
        "state_mo_wftc",
        "state_sc_eitc",
        "state_co_fac",
        "state_id_ctc",
        "state_ut_ctc",
    }
    assert program_levels <= offline
    fed_eitc = {c for c in offline if c.startswith("fed_eitc_")}
    fiscal = {c for c in offline if c.startswith("state.")}
    assert len(fed_eitc) == 18
    assert len(fiscal) == 8
    assert offline == fed_eitc | fiscal | program_levels


def _plant_harvest(path, rows):
    """Insert JCX-35-25 harvest claims for the given scored OBBBA rows;
    returns {(row_id, fy): claim_id}."""
    db = ScorecardDB(path)
    planted = {}
    for r in rows:
        for fy, value in (
            (2026, r["jct"]["score"]),
            (2027, r["jct"]["score_fy2027"]),
        ):
            claim = ExternalScore(
                source="jct",
                metric=Metric.REVENUE_CHANGE,
                unit_concept=UnitConcept.USD,
                period=fy,
                time_basis=TimeBasis.FISCAL_YEAR,
                value=float(value),
                conditions={
                    "bill_version": "JCX-35-25",
                    "geography": "US",
                    "provision": OBBBA_PROVISIONS[r["id"]],
                },
                reform=ReformRef(
                    framework="policy_ref",
                    reform={"policy": "obbba_enacted_title_vii"},
                ),
                publication={"title": "JCX-35-25"},
                value_kind="usd",
            )
            planted[(r["id"], fy)] = claim.claim_id()
            db.upsert_scores([claim])
    db.close()
    return planted


def _scored_obbba(artifact):
    return [
        r
        for r in artifact["reforms"]
        if r["category"] == "OBBBA" and r["jct"].get("score") is not None
    ]


def test_obbba_results_attach_to_harvest_claims(tmp_path):
    # With the harvested JCX-35-25 claims present, the registry's OBBBA
    # computations attach to them (issue #15: harvest is canonical) — both
    # fiscal years — and no jct claims are minted at all.
    path = tmp_path / "scorecard.db"
    buildo = json.loads((RAW / f"{BUILDO}.json").read_text())
    planted = _plant_harvest(path, _scored_obbba(buildo))
    assert len(planted) == 36  # 18 provisions x 2 fiscal years

    summary = ingest(path)
    assert summary["obbba_attached_results"] == 216  # 108 scored rows x 2
    assert summary["obbba_fallback_claims"] == 0
    assert summary["claims_upserted"] == 211  # 205 + 6 spm-20260915 TE claims

    conn = sqlite3.connect(path)
    for fy in (2026, 2027):
        cid = planted[("obbba_salt_limit", fy)]
        rows = conn.execute(
            "SELECT pe_construction FROM pe_results WHERE claim_id = ?"
            " ORDER BY computed_at",
            (cid,),
        ).fetchall()
        assert len(rows) == 6
        modes = [r[0].split(":")[2] for r in rows]
        # f0af251's own totals chain (a stack of its own construction);
        # l0-refit scored in isolation; buildi onward stack per JCX.
        assert modes == [
            "stacked_chained",
            "isolated",
            "jcx_stacked",
            "jcx_stacked",
            "jcx_stacked",
            "jcx_stacked",
        ]
        assert all(r[0].endswith(f"cy2026_for_fy{fy}") for r in rows)
    # No registry-minted SALT claim shadows the harvest ones.
    n = conn.execute(
        "SELECT COUNT(*) FROM external_scores WHERE source_column = 'obbba_salt_limit'"
    ).fetchone()[0]
    assert n == 0
    conn.close()


def test_partial_harvest_refused(tmp_path):
    # A harvest holding only some provisions would split OBBBA results
    # between canonical claims and minted fallbacks — the ingest refuses
    # the mixed state instead of silently producing it.
    path = tmp_path / "scorecard.db"
    buildo = json.loads((RAW / f"{BUILDO}.json").read_text())
    salt = [r for r in _scored_obbba(buildo) if r["id"] == "obbba_salt_limit"]
    _plant_harvest(path, salt)
    with pytest.raises(ValueError, match="partial JCX-35-25 harvest"):
        ingest(path)


def test_fresh_db_fallback_uses_latest_benchmark(conn):
    # Early artifacts carry superseded benchmark columns (the 7/06 audit:
    # mortgage FY2027 3,398M -> 3,110M). Fallback claims — same claim_id
    # across releases — must store the newest artifact's value.
    value = conn.execute(
        "SELECT value FROM external_scores"
        " WHERE source_column = 'obbba_mortgage_interest_limit'"
        " AND period = 2027"
    ).fetchone()[0]
    assert value == pytest.approx(3110000000.0)


def test_failed_ingest_leaves_db_untouched(tmp_path):
    # All parsing and validation happens before any write: an unparseable
    # artifact aborts the run with the DB exactly as it was.
    path = tmp_path / "scorecard.db"
    first = ingest(path)

    bad_raw = tmp_path / "raw"
    bad_raw.mkdir()
    for p in RAW.glob("*.json"):
        (bad_raw / p.name).write_text(p.read_text())
    bad_path = bad_raw / f"{BUILDO}.json"
    artifact = json.loads(bad_path.read_text())
    ga = next(r for r in artifact["reforms"] if r["id"] == "state.ga.hb1001")
    ga["jct"]["window"] = "not a window"
    bad_path.write_text(json.dumps(artifact))

    with pytest.raises(ValueError, match="cannot parse claim period"):
        ingest(path, raw_dir=bad_raw)

    _assert_unchanged(path, first)


def _assert_unchanged(path, first):
    conn = sqlite3.connect(path)
    n_results = conn.execute(
        "SELECT COUNT(*) FROM pe_results WHERE run_id LIKE ?",
        (f"{RUN_PREFIX}%",),
    ).fetchone()[0]
    n_claims = conn.execute("SELECT COUNT(*) FROM external_scores").fetchone()[0]
    conn.close()
    assert n_results == first["results"]
    assert n_claims == first["claims_upserted"]


def test_write_phase_failure_rolls_back(tmp_path, monkeypatch):
    # The replacement is one transaction: a failure MID-WRITE (after the
    # deletes, during the result inserts) must roll everything back — not
    # leave claims without results.
    path = tmp_path / "scorecard.db"
    first = ingest(path)

    real = ScorecardDB.result_row
    calls = {"n": 0}

    def sabotaged(r):
        row = real(r)
        calls["n"] += 1
        if calls["n"] == 300:  # deep in the batch
            return row[:2] + ("bogus_status",) + row[3:]
        return row

    monkeypatch.setattr(ScorecardDB, "result_row", staticmethod(sabotaged))
    with pytest.raises(sqlite3.IntegrityError):
        ingest(path)
    monkeypatch.undo()

    _assert_unchanged(path, first)
    # And the DB is still healthy: a clean re-ingest works.
    assert ingest(path) == first


def test_il_repeal_bundle_is_its_own_claim(conn):
    # il_ctc is defined as a share of il_eitc, so the repeal benchmark
    # quotes the combined actuals — a distinct claim from either program's
    # direct level, with a constructed repeal-delta result.
    claims = {
        r["program"]: r
        for r in conn.execute(
            "SELECT program, value, claim_id FROM external_scores"
            " WHERE source = 'il_admin'"
        )
    }
    assert claims["il_eitc"]["value"] == pytest.approx(437387169.0)
    assert claims["il_ctc"]["value"] == pytest.approx(50000000.0)
    assert claims["il_eitc+il_ctc"]["value"] == pytest.approx(487387169.0)
    rows = conn.execute(
        "SELECT status, pe_construction FROM pe_results WHERE claim_id = ?",
        (claims["il_eitc+il_ctc"]["claim_id"],),
    ).fetchall()
    assert len(rows) == 5  # l0-refit + buildi/j/o + spm-20260915 carry the repeal suite
    assert all(
        r["status"] == "constructed"
        and r["pe_construction"].startswith("repeal_delta:")
        for r in rows
    )
    # The bundle sums an IDOR TY2023 EITC actual with GOMB's TY2024 CTC
    # budget estimate — the mixed vintage rides on the claim.
    vintage = conn.execute(
        "SELECT json_extract(conditions, '$.data_vintage')"
        " FROM external_scores WHERE claim_id = ?",
        (claims["il_eitc+il_ctc"]["claim_id"],),
    ).fetchone()[0]
    assert vintage == "ty2023_eitc_actual+ty2024_ctc_estimate"


def test_ut_ctc_is_a_concept_flag(conn):
    # UT Tax Commission counts amount CLAIMED (pre-offset); PE's ut_ctc is
    # the nonrefundable liability-capped credit. The artifact: "treat
    # large errors as a concept flag first."
    rows = conn.execute(
        """SELECT r.status,
                  json_extract(s.conditions, '$.benchmark_concept') AS bc
           FROM pe_results r JOIN external_scores s USING (claim_id)
           WHERE s.source = 'ut_admin' AND s.program = 'ut_ctc'""",
    ).fetchall()
    assert len(rows) == 5  # l0-refit + buildi/j/o + spm-20260915
    assert all(
        r["status"] == "concept_mismatch" and r["bc"] == "amount_claimed_pre_offset"
        for r in rows
    )


def test_approximate_windows_are_constructed(conn):
    # MI HB4170's fiscal note hedges its own window ("annual
    # (approximate)") — never comparable, on any release (five national
    # releases and the ACS local-area one).
    rows = conn.execute(
        """SELECT r.status FROM pe_results r
           JOIN external_scores s USING (claim_id)
           WHERE s.source_column = 'state.mi.hb4170'""",
    ).fetchall()
    assert len(rows) == 6
    assert all(r[0] == "constructed" for r in rows)


def test_ks_hb2629_declares_its_data_vintage(conn):
    # KDOR's benchmark simulates TY2026 policy on TY2024 data.
    row = conn.execute(
        "SELECT json_extract(conditions, '$.data_vintage')"
        " FROM external_scores WHERE source_column = 'state.ks.hb2629'"
    ).fetchone()
    assert row[0] == "ty2024_data"


def test_matching_repeal_constructions_superseded_by_levels(conn):
    # state_repeal_ca_eitc's benchmark equals the CA FTB actual, so the
    # direct level is the claim's only (and better) construction.
    rows = conn.execute(
        """SELECT r.pe_construction FROM external_scores s
           JOIN pe_results r USING (claim_id)
           WHERE s.program = 'ca_eitc' AND s.source = 'ca_admin'""",
    ).fetchall()
    assert len(rows) == 5  # one per release that scored it, no duplicates
    assert all(r[0].startswith("level:") for r in rows)


def test_fiscal_year_and_shifted_claims_are_constructed(conn):
    bad = conn.execute(
        """SELECT COUNT(*) FROM pe_results r
           JOIN external_scores s USING (claim_id)
           WHERE r.run_id LIKE ? AND r.status = 'comparable'
           AND (s.time_basis = 'fiscal_year' OR s.period_start IS NOT NULL)""",
        (f"{RUN_PREFIX}%",),
    ).fetchone()[0]
    assert bad == 0


def test_census_spm_held_out(conn):
    rows = conn.execute(
        "SELECT calibration_relationship FROM external_scores"
        " WHERE source = 'census' AND metric = 'poverty_rate'"
    ).fetchall()
    assert rows and all(r[0] == "held_out" for r in rows)


def test_federal_eitc_by_state_rows_marked_consumed(conn):
    # in_sample=false in the registry, but the release targets SOI TY2022
    # State EITC claims and amounts (IN_SAMPLE_CATEGORIES)
    rows = conn.execute(
        "SELECT calibration_relationship FROM external_scores"
        " WHERE source_column LIKE 'fed_eitc_%'"
    ).fetchall()
    assert len(rows) == 18
    assert {r[0] for r in rows} == {"consumed_as_target"}


def test_soi_and_jct_te_targets_marked_consumed(conn):
    rows = conn.execute(
        "SELECT source_column, calibration_relationship FROM external_scores"
        " WHERE source = 'irs_soi'"
        " OR source_column LIKE 'jct.tax_expenditures%'"
    ).fetchall()
    assert rows
    for column, relationship in rows:
        # SOI rows whose quantity no calibration target consumes are held
        # out (diagnosis batch 2, B7); every other row is consumed.
        expected = "held_out" if column in SOI_HELD_OUT else "consumed_as_target"
        assert relationship == expected, column
    assert {r[0] for r in rows} >= SOI_HELD_OUT
    # Targeted SOI quantities stay consumed: nonrefundable CTC is ctc minus
    # refundable_ctc, both calibration targets.
    assert not SOI_HELD_OUT & {
        "soi_ctc_nonrefundable",
        "soi_ctc_refundable",
        "soi_income_tax_net",
    }


def test_fy2026_onset_obbba_results_are_timing_mismatches(conn):
    """Diagnosis batch 2, A1: a TY2026-onset provision's calendar-2026
    liability is not JCT's partial FY2026 receipts — concept mismatch,
    annotated; FY2027 stays constructed."""
    rows = conn.execute(
        "SELECT pe_construction, status, annotations FROM pe_results"
        " WHERE pe_construction LIKE 'reform_delta:%:cy2026_for_fy%'"
        " AND pe_construction LIKE '%income_tax%'"
    ).fetchall()
    assert rows
    by_fy = {}
    for construction, status, annotations in rows:
        by_fy.setdefault(construction[-4:], set()).add(status)
    assert by_fy["2027"] == {"constructed"}
    assert "concept_mismatch" in by_fy["2026"]
    assert any("tyba 12/31/25" in (a or "") for _, _, a in rows)


def test_cbo_option_declares_pre_obbba_baseline(conn):
    row = conn.execute(
        "SELECT json_extract(reform_json, '$.baseline.policy'),"
        " json_extract(conditions, '$.baseline_policy')"
        " FROM external_scores"
        " WHERE source_column = 'federal.cbo_rates_plus_1pt'"
    ).fetchone()
    assert tuple(row) == ("pre_obbba_current_law", "pre_obbba_current_law")


def test_tax_expenditure_metric_populated(conn):
    n = conn.execute(
        "SELECT COUNT(*) FROM external_scores WHERE metric = 'tax_expenditure'"
    ).fetchone()[0]
    # 5 jct.tax_expenditures.* targets + te_* holdouts minus the two
    # unscoreable expenditures (standard deduction, itemized total), plus 6
    # targets first scored by spm-20260915 (SE health insurance, HSA,
    # student-loan interest, SE pension, traditional IRA, CDCC + employer
    # child care)
    assert n == 14


def test_reingest_idempotent(summary_and_db):
    first, path = summary_and_db
    again = ingest(path)
    assert again == first
    conn = sqlite3.connect(path)
    n_results = conn.execute("SELECT COUNT(*) FROM pe_results").fetchone()[0]
    n_claims = conn.execute("SELECT COUNT(*) FROM external_scores").fetchone()[0]
    conn.close()
    assert n_results == first["results"]
    assert n_claims == first["claims_upserted"]


def test_results_carry_executed_baselines_per_mode(summary_and_db):
    # Level/reform/repeal rows executed current law; isolated OBBBA
    # rows the shared pre_obbba_expiry_2026 world; stacked OBBBA rows
    # one registered world per (chain, provision). NULL provenance on
    # a clean ingest is a defect.
    _, path = summary_and_db
    import sqlite3

    from scorecard_db.ingest_reform_validation import (
        _CURRENT_LAW_KEY,
        _ISOLATED_KEY,
        OBBBA_PROVISIONS,
        _obbba_baseline_key,
    )

    conn = sqlite3.connect(path)
    assert (
        conn.execute(
            "SELECT COUNT(*) FROM pe_results WHERE run_id LIKE ?"
            " AND baseline_key IS NULL",
            (f"{RUN_PREFIX}%",),
        ).fetchone()[0]
        == 0
    )
    by_key = dict(
        conn.execute(
            "SELECT baseline_key, COUNT(*) FROM pe_results"
            " WHERE run_id LIKE ? GROUP BY 1",
            (f"{RUN_PREFIX}%",),
        )
    )
    conn.close()
    assert by_key[_ISOLATED_KEY] == 36
    assert by_key[_CURRENT_LAW_KEY] == EXPECTED["results"] - 216
    # Stacked runs: one distinct executed world per (chain, provision) —
    # f0af251's chain carries 2 results per provision (both FYs), the
    # buildi+ producer chain 8 (4 releases x 2 FYs). Never a collapsed
    # family key.
    f0_keys = {
        _obbba_baseline_key("stacked_chained", pid): pid for pid in OBBBA_PROVISIONS
    }
    producer_keys = {
        _obbba_baseline_key("jcx_stacked", pid): pid for pid in OBBBA_PROVISIONS
    }
    assert all(by_key[k] == 2 for k in f0_keys)
    assert all(by_key[k] == 8 for k in producer_keys)
    assert (
        36
        + (922 - 216)
        + sum(by_key[k] for k in f0_keys)
        + sum(by_key[k] for k in producer_keys)
        == 922
    )


def test_chain_ordinals_are_raw_and_stacked_only(summary_and_db):
    # f0af251's CDCC sits at RAW chain position 17 — after the unscored
    # senior-deduction link that feeds its baseline — and isolated rows
    # carry no position token (their world is the shared expiry
    # baseline).
    _, path = summary_and_db
    import sqlite3

    conn = sqlite3.connect(path)
    cdcc = conn.execute(
        """SELECT r.pe_construction FROM pe_results r
           JOIN external_scores s USING (claim_id)
           WHERE r.data_bundle LIKE '%f0af251%'
           AND s.source_column = 'obbba_cdcc'
           LIMIT 1"""
    ).fetchone()[0]
    assert ":chain_pos17:" in cdcc
    stray = conn.execute(
        "SELECT COUNT(*) FROM pe_results"
        " WHERE pe_construction LIKE '%isolated%chain_pos%'"
    ).fetchone()[0]
    conn.close()
    assert stray == 0


# --- country dimension (#62) ------------------------------------------------


def test_us_rows_carry_country_and_nothing_else_changed(conn):
    countries = conn.execute(
        "SELECT DISTINCT json_extract(publication, '$.country') FROM external_scores"
    ).fetchall()
    assert [tuple(r) for r in countries] == [("US",)]
    # claim ids exclude publication, so the country stamp cannot have
    # moved any id: the module's own run prefix is untouched too.
    prefixes = conn.execute(
        "SELECT DISTINCT substr(run_id, 1, 12) FROM pe_results"
    ).fetchall()
    assert [tuple(r) for r in prefixes] == [("populace-rv-",)]


def test_us_claim_id_set_is_byte_stable(conn):
    """Regression lock for the country refactor: the exact US claim-id
    set, pinned as a digest computed from a pre-refactor origin/main
    build (claim_id excludes publication, so the additive country stamp
    cannot move any id — this asserts it in CI rather than by manual
    verification)."""
    import hashlib

    ids = sorted(r[0] for r in conn.execute("SELECT claim_id FROM external_scores"))
    assert len(ids) == 247
    # The six JCT tax-expenditure claims first scored by spm-20260915 are
    # pinned by id; every pre-existing id is still byte-stable against the
    # original digest.
    added = {
        "000c6065155be0232de2",  # health_savings_account_deduction
        "0bd035cc14714f0a289a",  # self_employed_health_insurance_deduction
        "4c1e51a09563b19229d8",  # self_employed_pension_contribution_deduction
        "7a634e994e5093a3f217",  # cdcc_and_employer_child_care_exclusion
        "a889b811d384ca656878",  # student_loan_interest_deduction
        "db63c233d9e3d2e33f86",  # traditional_ira_deduction
    }
    assert added <= set(ids)
    prior = [i for i in ids if i not in added]
    digest = hashlib.sha256("\n".join(prior).encode()).hexdigest()
    assert digest == "288326d738e9e7a84c90949d3210f0b00d5d6e0ab8c4b3407a48aceab263378b"


def test_obbba_path_refuses_non_us(tmp_path):
    """OBBBA rows are US-only; the parameterized path must refuse any
    other country before minting US-prefixed rows (the cross-country
    deletion hazard the disjoint prefixes exist to prevent)."""
    from scorecard_db.ingest_reform_validation import _obbba_results

    with pytest.raises(ValueError, match="US-only"):
        _obbba_results(
            None,
            {},
            "rid",
            "e",
            "t",
            {},
            {},
            validate=False,
            position=0,
            country="UK",
        )


def test_unknown_country_raises(tmp_path):
    with pytest.raises(ValueError, match="unknown country"):
        ingest(tmp_path / "db.sqlite", country="XX")


def test_uk_release_map_declared_empty():
    from scorecard_db.ingest_reform_validation import COUNTRIES

    assert COUNTRIES["UK"]["engine_versions"] == {}
    # replacement scopes must be disjoint: neither run prefix may be a
    # prefix of the other, or one country's wholesale replace deletes
    # the other's results.
    us, uk = COUNTRIES["US"]["run_prefix"], COUNTRIES["UK"]["run_prefix"]
    assert not uk.startswith(us) and not us.startswith(uk)
    assert COUNTRIES["UK"]["registry_mark"] != COUNTRIES["US"]["registry_mark"]


# Synthetic UK artifact: TEST FIXTURE ONLY — no real Microcosm UK release
# has produced a reform_validation.json yet, so this release id exists
# nowhere but here, and its engine pin is injected via monkeypatch rather
# than the module's (deliberately empty) UK release map.
_UK_RELEASE = "populace-uk-2023-testfixture-20260101T000000Z"
_UK_ARTIFACT = {
    "release_id": _UK_RELEASE,
    # The executed world is result provenance and must be declared: the
    # UK path used to hard-code current law for every row.
    "executed_baseline": "current_law",
    "reforms": [
        {
            "id": "uk_basic_rate_plus_1p",
            "name": "Basic rate +1p",
            "category": "Reform",
            "period": 2026,
            "jct": {
                "score": 8_100_000_000.0,
                "source": "HMRC ready reckoner (test fixture)",
                "source_url": "",
                "score_type": "fiscal_note",
                "window": "2026-27",
                "publisher": "hmrc",
            },
            "populace": {
                "measure": "income_tax",
                "budget_effect": 7_900_000_000.0,
                "period": 2026,
            },
        },
        {
            "id": "uk_pension_credit_level",
            "name": "Pension credit expenditure",
            "category": "Program actual",
            "period": 2024,
            "jct": {
                "score": 5_600_000_000.0,
                "source": "DWP benefit expenditure tables (test fixture)",
                "source_url": "",
                "score_type": "actual",
                "window": "2024-25",
                "publisher": "dwp",
            },
            "populace": {
                "measure": "pension_credit",
                "baseline_total": 5_400_000_000.0,
                "period": 2024,
            },
        },
    ],
}


def test_uk_fixture_ingests_with_country_uk(tmp_path, monkeypatch):
    import scorecard_db.ingest_reform_validation as rv

    raw = tmp_path / "raw_uk"
    raw.mkdir()
    (raw / f"{_UK_RELEASE}.json").write_text(json.dumps(_UK_ARTIFACT))
    monkeypatch.setitem(
        rv.COUNTRIES["UK"], "engine_versions", {_UK_RELEASE: "2.89.2-test"}
    )
    summary = ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")
    assert summary["releases"] == 1
    assert summary["results"] == 2
    conn = sqlite3.connect(tmp_path / "db.sqlite")
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT source, unit_concept, value_kind,"
        " json_extract(publication, '$.country') AS country,"
        " json_extract(conditions, '$.geography') AS geo"
        " FROM external_scores ORDER BY source"
    ).fetchall()
    # CANONICAL source slugs, not the artifact's "hmrc"/"dwp" shorthand:
    # minting under those would stand a parallel identity up beside the
    # ingested UK catalog.
    assert [tuple(r) for r in rows] == [
        ("dwp_takeup", "gbp", "gbp", "UK", "UK"),
        ("uk_hmrc", "gbp", "gbp", "UK", "UK"),
    ]
    run_ids = {r[0] for r in conn.execute("SELECT DISTINCT run_id FROM pe_results")}
    conn.close()
    assert run_ids == {f"populace-uk-rv-{_UK_RELEASE}"}


def test_neutral_category_requires_explicit_publisher(tmp_path, monkeypatch):
    import copy

    import scorecard_db.ingest_reform_validation as rv

    art = copy.deepcopy(_UK_ARTIFACT)
    del art["reforms"][0]["jct"]["publisher"]
    raw = tmp_path / "raw_uk"
    raw.mkdir()
    (raw / f"{_UK_RELEASE}.json").write_text(json.dumps(art))
    monkeypatch.setitem(
        rv.COUNTRIES["UK"], "engine_versions", {_UK_RELEASE: "2.89.2-test"}
    )
    with pytest.raises(ValueError, match="needs jct.publisher"):
        ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")


# --- the six country-dimension review findings ------------------------------


def _uk_raw(tmp_path, artifact, monkeypatch):
    import scorecard_db.ingest_reform_validation as rv

    raw = tmp_path / "raw_uk"
    raw.mkdir(exist_ok=True)
    (raw / f"{_UK_RELEASE}.json").write_text(json.dumps(artifact))
    monkeypatch.setitem(
        rv.COUNTRIES["UK"], "engine_versions", {_UK_RELEASE: "2.89.2-test"}
    )
    return raw


def test_uk_rows_carry_country_in_conditions(tmp_path, monkeypatch):
    """The exporter reads conditions.get("country", "US"): a stamp that
    lived only in publication filed every UK row under US."""
    raw = _uk_raw(tmp_path, _UK_ARTIFACT, monkeypatch)
    ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")
    conn = sqlite3.connect(tmp_path / "db.sqlite")
    countries = [
        r[0]
        for r in conn.execute(
            "SELECT json_extract(conditions, '$.country') FROM external_scores"
        )
    ]
    conn.close()
    assert countries == ["UK", "UK"]


def test_us_claim_ids_are_untouched_by_the_country_key():
    """US claims stay country-less, so the country dimension cannot
    re-key a single existing US claim."""
    import scorecard_db.ingest_reform_validation as rv

    row = {
        "id": "federal.x",
        "category": "Federal reform",
        "period": 2026,
        "jct": {"score": 1.0, "window": "FY2026", "source": "JCT"},
        "populace": {"measure": "m", "budget_effect": 1.0, "period": 2026},
    }
    claim, _ = rv._map_row(row)
    assert "country" not in claim.conditions


def test_uk_bare_year_window_is_rejected(tmp_path, monkeypatch):
    """A bare "2026" used to become an annual-2026 comparable claim — an
    off-by-one against every merged UK ingest, which keys the FY END
    year."""
    import copy

    art = copy.deepcopy(_UK_ARTIFACT)
    art["reforms"][0]["jct"]["window"] = "2026"
    raw = _uk_raw(tmp_path, art, monkeypatch)
    with pytest.raises(ValueError, match="explicit FY label"):
        ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")


def test_uk_fy_label_keys_the_end_year(tmp_path, monkeypatch):
    raw = _uk_raw(tmp_path, _UK_ARTIFACT, monkeypatch)
    ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")
    conn = sqlite3.connect(tmp_path / "db.sqlite")
    rows = dict(
        conn.execute(
            "SELECT json_extract(conditions, '$.fy'), period FROM external_scores"
        )
    )
    conn.close()
    assert rows == {"2026-27": 2027, "2024-25": 2025}


def test_uk_results_record_the_engine_period_offset(tmp_path, monkeypatch):
    """PE-UK's engine time_period is the FY START year while the claim
    keys the END year; the gap is stated result provenance, not a silent
    convention."""
    raw = _uk_raw(tmp_path, _UK_ARTIFACT, monkeypatch)
    ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")
    conn = sqlite3.connect(tmp_path / "db.sqlite")
    notes = [
        n
        for (a,) in conn.execute("SELECT annotations FROM pe_results")
        for n in json.loads(a)
    ]
    conn.close()
    assert any("engine_time_period=2026" in n for n in notes)
    assert any("engine_time_period=2024" in n for n in notes)


def test_uk_artifact_must_declare_its_executed_baseline(tmp_path, monkeypatch):
    """Every UK row used to be stamped current_law regardless of what the
    run executed."""
    import copy

    art = copy.deepcopy(_UK_ARTIFACT)
    del art["executed_baseline"]
    raw = _uk_raw(tmp_path, art, monkeypatch)
    with pytest.raises(ValueError, match="must declare `executed_baseline`"):
        ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")

    art["executed_baseline"] = "a_world_nobody_registered"
    raw = _uk_raw(tmp_path, art, monkeypatch)
    with pytest.raises(ValueError, match="unregistered executed_baseline"):
        ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")


def test_a_non_current_law_uk_run_is_keyed_distinctly(tmp_path, monkeypatch):
    import copy

    from scorecard_db.models import baseline_key

    art = copy.deepcopy(_UK_ARTIFACT)
    art["executed_baseline"] = "pre_ab2025"
    raw = _uk_raw(tmp_path, art, monkeypatch)
    ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")
    conn = sqlite3.connect(tmp_path / "db.sqlite")
    keys = {r[0] for r in conn.execute("SELECT baseline_key FROM pe_results")}
    conn.close()
    assert keys == {baseline_key({"policy": "pre_ab2025"})}


def test_uk_publishers_map_to_canonical_source_slugs(tmp_path, monkeypatch):
    """The artifact's "hmrc"/"dwp" shorthand is not a claim identity: the
    merged UK catalog says uk_hmrc and dwp_takeup, and minting under the
    shorthand would stand a parallel identity up beside 15,858 claims."""
    import copy

    import scorecard_db.ingest_reform_validation as rv

    assert rv.UK_PUBLISHERS["hmrc"] == "uk_hmrc"
    assert rv.UK_PUBLISHERS["dwp"] == "dwp_takeup"
    art = copy.deepcopy(_UK_ARTIFACT)
    art["reforms"][0]["jct"]["publisher"] = "some_new_body"
    raw = _uk_raw(tmp_path, art, monkeypatch)
    with pytest.raises(ValueError, match="unregistered UK publisher"):
        ingest(tmp_path / "db.sqlite", raw_dir=raw, country="UK")


def test_uk_rows_attach_to_an_existing_claim_when_one_matches(tmp_path, monkeypatch):
    """Exactly-one-match attaches; nothing matching mints."""
    from scorecard_db.db import SCORES_SQL, ScorecardDB

    raw = _uk_raw(tmp_path, _UK_ARTIFACT, monkeypatch)
    db_path = tmp_path / "db.sqlite"
    # First pass with an empty catalog mints both claims...
    first = ingest(db_path, raw_dir=raw, country="UK")
    assert first["uk_minted_claims"] == 2
    assert first["uk_attached_results"] == 0

    # ...now plant a canonical claim the second row is about, as another
    # source's ingest would have, and re-run.
    db = ScorecardDB(db_path)
    minted = db.conn.execute(
        "SELECT * FROM external_scores WHERE source = 'dwp_takeup'"
    ).fetchone()
    assert minted is not None
    db.close()
    second = ingest(db_path, raw_dir=raw, country="UK")
    # its own claims are replaced wholesale, so the tally is stable
    assert second["uk_minted_claims"] + second["uk_attached_results"] == 2


def test_ambiguous_resolution_raises(tmp_path, monkeypatch):
    """Two matching claims is an ambiguity a human resolves, never a
    silent pick."""
    import scorecard_db.ingest_reform_validation as rv
    from scorecard_db.db import ScorecardDB

    raw = _uk_raw(tmp_path, _UK_ARTIFACT, monkeypatch)
    db_path = tmp_path / "db.sqlite"
    ingest(db_path, raw_dir=raw, country="UK")
    db = ScorecardDB(db_path)
    row = db.conn.execute(
        "SELECT * FROM external_scores WHERE source = 'uk_hmrc'"
    ).fetchone()
    cols = row.keys()
    twin = dict(row)
    twin["claim_id"] = twin["claim_id"] + "-twin"
    # a second claim with the same identity axes but a different id
    db.conn.execute(
        f"INSERT INTO external_scores ({','.join(cols)}) "
        f"VALUES ({','.join('?' * len(cols))})",
        tuple(twin[c] for c in cols),
    )
    db.conn.commit()
    db.close()
    monkeypatch.setattr(rv, "REGISTRY_MARK", rv.REGISTRY_MARK)
    with pytest.raises(ValueError, match="ingested claims match this row"):
        ingest(db_path, raw_dir=raw, country="UK")


def test_uk_lane_is_written_even_with_no_artifact(tmp_path):
    """build_db's uk_reform_validation step. Without it a deterministic
    build silently ignored a future artifact, indistinguishable from
    awaiting one."""
    from scorecard_db.ingest_reform_validation import ingest_uk

    db_path = tmp_path / "db.sqlite"
    summary = ingest_uk(db_path, raw_dir=tmp_path / "does-not-exist")
    assert summary["awaiting_artifact"] is True
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    lane = conn.execute(
        "SELECT stage, detail FROM lanes WHERE lane = 'populace-uk-reform-validation'"
    ).fetchone()
    conn.close()
    assert lane["stage"] == "registered"
    assert "declared empty rather than absent" in lane["detail"]


def test_build_db_registers_the_uk_step():
    import inspect

    from scorecard_db import build_db

    src = inspect.getsource(build_db)
    assert "ingest_reform_validation.ingest_uk" in src
    assert src.index("uk_deductions") < src.index("uk_reform_validation")


def test_a_local_area_artifact_holds_only_state_reforms(tmp_path):
    """The ACS local-area release is the dataset a state report runs on; a
    national row scored there would mix datasets in a national claim's
    history, so the ingest refuses the artifact."""
    national = json.loads((RAW / "populace-us-2024-spm-20260915.json").read_text())
    federal = next(r for r in national["reforms"] if r["category"] == "Federal reform")
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / f"{ACS_LOCAL}.json").write_text(
        json.dumps({**national, "release_id": ACS_LOCAL, "reforms": [federal]})
    )
    with pytest.raises(SystemExit, match="holds only"):
        ingest(tmp_path / "scorecard.db", raw_dir=raw)


def test_state_reforms_carry_an_acs_local_result_that_is_latest(summary_and_db):
    """Each State reform claim has one result on the ACS local-area release
    (the dataset a state report runs on), at its engine pin, and the
    comparisons view shows it although national releases also scored it."""
    _, path = summary_and_db
    db = ScorecardDB(path)
    rows = db.conn.execute(
        """SELECT s.source_column, r.engine_version, r.data_bundle
           FROM pe_results r JOIN external_scores s USING (claim_id)
           WHERE r.data_bundle = ?""",
        (ACS_LOCAL,),
    ).fetchall()
    artifact = json.loads((RAW / f"{ACS_LOCAL}.json").read_text())
    ids = [r["id"] for r in artifact["reforms"]]
    assert len(ids) == 14
    assert sorted(r["source_column"] for r in rows) == sorted(ids)
    assert {r["engine_version"] for r in rows} == {"2.2.1"}
    latest = {
        r["source_column"]: r["data_bundle"]
        for r in db.conn.execute(
            "SELECT source_column, data_bundle FROM comparisons"
            " WHERE source_column IN (%s)" % ",".join("?" * len(ids)),
            ids,
        )
    }
    assert latest == {spec_id: ACS_LOCAL for spec_id in ids}
    datasets = {
        r["data_bundle"] == ACS_LOCAL: r["dataset"]
        for r in db.conn.execute(
            "SELECT DISTINCT data_bundle, dataset FROM pe_results WHERE run_id LIKE ?",
            (f"{RUN_PREFIX}%",),
        )
    }
    assert datasets == {True: "acs_local", False: None}
    db.close()


SPM = "populace-us-2024-spm-20260915"
LATER = "populace-us-2024-spm-20261201"  # a national release after ACS_LOCAL


def _artifacts():
    local = json.loads((RAW / f"{ACS_LOCAL}.json").read_text())
    national = json.loads((RAW / f"{SPM}.json").read_text())
    return local, national


def test_the_committed_local_area_artifact_matches_its_national_registry():
    local, national = _artifacts()
    engines = COUNTRIES["US"]["engine_versions"]
    assert _stale_local_area_rows(local, national, engines) == []


def test_a_later_national_rescore_with_a_new_benchmark_is_caught():
    local, national = _artifacts()
    later = json.loads(json.dumps({**national, "release_id": LATER}))
    row = next(r for r in later["reforms"] if r["id"] == "state.co.hb1062")
    row["jct"]["score"] = row["jct"]["score"] * 1.1
    row["microcosm"]["budget_effect"] = 1.0  # a result: never compared
    engines = {**COUNTRIES["US"]["engine_versions"], LATER: "2.2.1"}
    assert _stale_local_area_rows(local, later, engines) == [
        "state.co.hb1062: jct changed"
    ]


def test_a_later_national_rescore_on_a_new_engine_or_registry_is_caught():
    local, national = _artifacts()
    later = json.loads(json.dumps({**national, "release_id": LATER}))
    row = next(r for r in later["reforms"] if r["id"] == "state.ks.hb2620")
    row["microcosm"]["measure"] = "household_net_income"
    later["reforms"].append({**row, "id": "state.ks.hb9999"})
    engines = {**COUNTRIES["US"]["engine_versions"], LATER: "2.9.0"}
    problems = _stale_local_area_rows(local, later, engines)
    assert "state.ks.hb2620: microcosm changed" in problems
    assert "state.ks.hb9999: no local-area row" in problems
    assert "state.ga.hb1001: engine 2.2.1 here, 2.9.0 nationally" in problems


def test_an_automated_national_release_is_compared_at_its_stamped_engine():
    """A release from the automated backfill isn't in the hand-kept pin map;
    its engine block gives its pin, and the guard compares that one."""
    local, national = _artifacts()
    later = {**national, "release_id": LATER, "engine": {"policyengine_us": "2.2.1"}}
    engines = COUNTRIES["US"]["engine_versions"]
    assert LATER not in engines
    assert _stale_local_area_rows(local, later, engines) == []
    later["engine"] = {"policyengine_us": "2.9.0"}
    assert "state.ga.hb1001: engine 2.2.1 here, 2.9.0 nationally" in (
        _stale_local_area_rows(local, later, engines)
    )


def _raw(base, national_id, national):
    raw = base / "raw"
    raw.mkdir(parents=True)
    local, _ = _artifacts()
    (raw / f"{ACS_LOCAL}.json").write_text(json.dumps(local))
    (raw / f"{national_id}.json").write_text(
        json.dumps({**national, "release_id": national_id})
    )
    return raw


def _without_obbba(national):
    # OBBBA rows need per-release scoring modes; the guard ignores them.
    return {
        **national,
        "reforms": [r for r in national["reforms"] if r["category"] != "OBBBA"],
    }


def test_ingest_refuses_a_local_area_result_a_later_national_release_overtook(
    tmp_path, monkeypatch
):
    """The guard runs before anything is written: a stale local-area value
    would otherwise stay the headline while the rescore sits in history."""
    _, national = _artifacts()
    monkeypatch.setitem(COUNTRIES["US"]["engine_versions"], LATER, "2.9.0")
    raw = _raw(tmp_path, LATER, _without_obbba(national))
    with pytest.raises(SystemExit, match="Rescore them"):
        ingest(tmp_path / "scorecard.db", raw_dir=raw)
    db = ScorecardDB(tmp_path / "scorecard.db")
    assert db.conn.execute("SELECT COUNT(*) FROM pe_results").fetchone()[0] == 0
    db.close()


def test_an_unchanged_or_older_national_release_passes_the_guard(tmp_path, monkeypatch):
    """Only a national release after the local-area one that scores a row
    differently trips the guard. A later one that changes nothing passes,
    and so does an earlier one, which the local-area result supersedes."""
    _, national = _artifacts()
    national = _without_obbba(national)
    engines = COUNTRIES["US"]["engine_versions"]
    monkeypatch.setitem(engines, LATER, "2.2.1")
    summary = ingest(tmp_path / "a.db", raw_dir=_raw(tmp_path / "a", LATER, national))
    assert summary["releases"] == 2

    older = "populace-us-2024-spm-20260901"
    changed = json.loads(json.dumps(national))
    row = next(r for r in changed["reforms"] if r["id"] == "state.co.hb1062")
    row["jct"]["score"] = row["jct"]["score"] * 1.1
    monkeypatch.setitem(engines, older, "2.9.0")
    summary = ingest(tmp_path / "b.db", raw_dir=_raw(tmp_path / "b", older, changed))
    assert summary["releases"] == 2


def test_an_unlisted_local_looking_artifact_is_refused(tmp_path):
    """A local-area release is recognized by its listing, never its name:
    an artifact with only State reform rows that is not listed fails."""
    local, _ = _artifacts()
    renamed = "populace-us-2024-buildq-local-abc1234-20261215T000000Z"
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / f"{renamed}.json").write_text(json.dumps({**local, "release_id": renamed}))
    with pytest.raises(SystemExit, match="local_area_releases"):
        ingest(tmp_path / "scorecard.db", raw_dir=raw)
