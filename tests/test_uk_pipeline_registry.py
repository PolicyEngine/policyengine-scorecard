"""Registry-consistency tests for the UK compute pipeline (#40).

The pipeline itself needs the policyengine.py-managed environment and
the certified Microcosm UK 2023 bundle; these tests pin what is checkable
anywhere — the declarative registries are internally consistent, the
candidate lists hold no cross-concept fallbacks, argv parsing takes the
year from index 1, the population denominator never emits an unweighted
count as "ok", and the module imports without the engine installed.
"""

import ast
import inspect
import re
import textwrap

import pytest

from pipeline import compute_uk_counterparts as uk
from pipeline.compute_uk_counterparts import (
    BENEFIT_LINES,
    CANDIDATES,
    FULLPART_OVERRIDES,
    HMRC_BAND_CUTS,
    PENSION_AGE_HB_LINE,
    TAKEUP_COMPONENT_PROGRAMS,
    TAKEUP_VALIDATED_PROGRAMS,
    emit,
    emit_population_denominator,
    meta,
    parse_year,
    pe_gap,
    restricted_mask,
    rows,
    weighted_population,
)


def _module_level_imports():
    """Top-level import names only — nested ones (policyengine) don't count."""
    names = []
    for node in ast.parse(inspect.getsource(uk)).body:
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


def test_module_imports_without_engine():
    # the policyengine import lives inside build_sim(), so the registry
    # is inspectable (and testable) on unmanaged machines
    assert CANDIDATES and BENEFIT_LINES and FULLPART_OVERRIDES
    assert "policyengine" not in {m.split(".")[0] for m in _module_level_imports()}


def test_benefit_lines_reference_known_concepts():
    for program, concept, entity, geo in BENEFIT_LINES + [PENSION_AGE_HB_LINE]:
        assert concept in CANDIDATES, f"{program}: unknown concept {concept}"
        assert entity in ("person", "benunit", "household")
        assert geo in ("UK", "GB", "NI")


def test_entity_levels_match_the_engine():
    """ESA/JSA are benefit-unit variables and winter fuel is
    household-level; mapping them lower projects awards onto every
    member and overcounts recipients."""
    levels = {program: entity for program, _, entity, _ in BENEFIT_LINES}
    assert levels["esa_income"] == "benunit"
    assert levels["jsa"] == "benunit"
    assert levels["winter_fuel_allowance"] == "household"


def test_fullpart_overrides_use_the_engine_takeup_vocabulary():
    """The engine's take-up inputs are would_claim_* plus the global
    claims_all_entitled_benefits switch (the set the compute campaign's
    fulltakeup runs used successfully) — not guessed takes_up_* names,
    which would make the first managed run die on its own abort."""
    assert set(FULLPART_OVERRIDES) == {
        "would_claim_pc",
        "would_claim_housing_benefit",
        "would_claim_uc",
        "would_claim_child_benefit",
        "claims_all_entitled_benefits",
    }
    assert all(v is True for v in FULLPART_OVERRIDES.values())


def test_hmrc_band_cuts_match_external_subgroup_vocabulary():
    """sources/hmrc-personal-tax/adapter.py emits taxpayer_count under
    basic_rate/higher_rate/additional_rate; the PE side must cut on the
    same ids. Resolution is the engine's tax_band ENUM first — the three
    boolean band variables do not exist in the certified engine, so
    leading with them guaranteed three uncited band gaps every run — with
    the booleans kept only as fallbacks."""
    assert [s for s, _, _ in HMRC_BAND_CUTS] == [
        "basic_rate",
        "higher_rate",
        "additional_rate",
    ]
    assert "tax_band" in CANDIDATES
    for _, enum_value, concept in HMRC_BAND_CUTS:
        assert enum_value.isupper()
        assert concept in CANDIDATES


def test_takeup_validated_programs_are_emitted_programs():
    emitted = (
        {program for program, _, _, _ in BENEFIT_LINES}
        | {PENSION_AGE_HB_LINE[0]}
        | {program for program, _, _, _, _ in uk.PC_COMPONENT_LINES}
    )
    for program in TAKEUP_VALIDATED_PROGRAMS + TAKEUP_COMPONENT_PROGRAMS:
        assert program in emitted, f"{program}: validated but never emitted"


def test_housing_benefit_is_not_takeup_validated():
    """HB's fullpart rows are a cited gap (the engine cannot express its
    entitled population), so demanding movement would force the
    wrong-direction number back in."""
    for program in ("housing_benefit", "housing_benefit_pensioners"):
        assert program not in TAKEUP_VALIDATED_PROGRAMS
        assert program in uk.FULLPART_UNEXPRESSIBLE


def test_candidate_lists_are_nonempty_and_unique():
    for concept, names in CANDIDATES.items():
        assert names, f"{concept}: empty candidate list"
        assert len(names) == len(set(names)), f"{concept}: duplicate candidates"


# --- no cross-concept fallbacks -------------------------------------------


def test_housing_cost_concepts_never_fall_back_across_measures():
    """BHC and AHC are different HBAI measures, and a housing-cost-agnostic
    in_poverty is neither. A fallback across them emits a wrong-concept
    value under status "ok"."""
    for suffix in ("bhc", "ahc"):
        concept = f"in_relative_poverty_{suffix}"
        other = "ahc" if suffix == "bhc" else "bhc"
        for name in CANDIDATES[concept]:
            assert name.lower().endswith(suffix), (
                f"{concept}: candidate {name} is not a {suffix.upper()} measure"
            )
            assert other not in name.lower(), f"{concept}: {name} crosses to {other}"


def test_no_generic_poverty_fallback_anywhere():
    for concept, names in CANDIDATES.items():
        assert "in_poverty" not in names, (
            f"{concept}: generic in_poverty is not a synonym of any specific "
            "poverty concept"
        )


def test_boolean_concepts_list_no_amount_variables():
    """A GBP amount is not a synonym for a boolean status flag: e.g.
    higher_rate_earned_income_tax is pounds charged at the higher rate,
    not "is a higher-rate taxpayer"."""
    boolean_prefixes = ("is_", "in_", "pays_", "would_", "takes_up_")
    for concept in (
        "pays_basic_rate",
        "pays_higher_rate",
        "pays_additional_rate",
        "is_child",
        "is_SP_age",
    ):
        for name in CANDIDATES[concept]:
            assert name.lower().startswith(boolean_prefixes), (
                f"{concept}: candidate {name} does not read as a boolean flag; "
                "an amount variable is a different concept"
            )


# --- argv parsing ----------------------------------------------------------


def test_parse_year_takes_argv_index_1():
    assert parse_year(["compute_uk_counterparts.py", "2026"]) == 2026
    assert parse_year(["compute_uk_counterparts.py"]) == 2025
    assert parse_year(["compute_uk_counterparts.py"], default=2030) == 2030


def test_parse_year_ignores_no_argument_silently_only_when_absent():
    with pytest.raises(ValueError):
        parse_year(["compute_uk_counterparts.py", "not-a-year"])


def test_main_reads_the_year_from_index_1_not_2():
    src = inspect.getsource(uk)
    assert "sys.argv[2]" not in src, "year must come from argv[1]; there is no argv[2]"
    assert "parse_year(sys.argv)" in inspect.getsource(uk.main)


def test_build_sim_has_no_half_wired_year_param():
    """build_sim reads the module-global YEAR like every sim.calculate;
    a year parameter that callers never pass is a silent divergence
    trap, so it must not exist."""
    assert list(inspect.signature(uk.build_sim).parameters) == ["fullpart"]


def test_fullpart_override_is_an_ndarray_not_a_list():
    """set_input on some core versions expects an ndarray; a Python
    list may coerce oddly or fail silently (US parity: np.ones)."""
    src = inspect.getsource(uk.build_sim)
    assert "[value] * n" not in src
    assert "np.full(n, value, dtype=bool)" in src


# --- poverty denominator ---------------------------------------------------


def _microseries(weighted_count):
    """A MicroSeries carrying `weighted_count` as its weighted count.

    Real when microdf is importable, a type-identity stand-in when it is
    not — the module identifies a MicroSeries by isinstance where microdf
    exists and by TYPE (name + defining module) where it does not, and
    both paths must be exercised where they actually run. The earlier
    stand-in-only helper passed in CI and FAILED in the managed
    environment, where isinstance rejects it: a test that only holds
    where the real dependency is absent tests the fallback, not the
    contract.
    """
    try:
        from microdf import MicroSeries  # type: ignore
    except ImportError:
        cls = type("MicroSeries", (), {"count": lambda self: weighted_count})
        cls.__module__ = "microdf.generic"
        return cls()
    # two records whose weights sum to weighted_count
    return MicroSeries([1.0, 1.0], weights=[weighted_count / 2, weighted_count / 2])


def test_weighted_population_returns_weighted_count():
    assert weighted_population(_microseries(67_000_000.0)) == 67_000_000.0


def _impostor_microseries():
    """Right class name, wrong module: not a microdf type."""
    cls = type("MicroSeries", (), {"count": lambda self: 100_000})
    cls.__module__ = "pandas.core.series"
    return cls()


@pytest.mark.parametrize(
    "unweighted",
    [
        [0, 1, 1],  # plain list
        _impostor_microseries(),  # MicroSeries-named but not microdf's
    ],
)
def test_weighted_population_refuses_non_microseries_objects(unweighted):
    assert weighted_population(unweighted) is None


def test_weighted_population_identity_holds_in_both_environments():
    """Whichever identity path runs here, a real-shaped MicroSeries is
    accepted and a plain sequence is not."""
    assert weighted_population(_microseries(10.0)) == 10.0
    assert weighted_population([0, 1, 1]) is None


def test_weighted_population_never_touches_weight_arrays():
    """The module contract forbids touching weight arrays; the check is
    type identity + MicroSeries.count() (the weighted count), never a
    .weights read. Checked on the AST so docstrings don't count."""
    src = inspect.getsource(uk.weighted_population) + inspect.getsource(
        uk._is_microseries
    )
    accessed = {
        node.attr
        for node in ast.walk(ast.parse(src))
        if isinstance(node, ast.Attribute)
    }
    assert "weights" not in accessed


class _UnweightedPandasLike:
    """Like a pandas Series: answers count() with an unweighted record count
    and has no weights. The old code emitted this ~10^5 number as a
    poverty-rate denominator with status "ok"."""

    def count(self):
        return 100_000


def test_population_denominator_never_emits_unweighted_count_as_ok():
    before = len(rows)
    gaps_before = len(meta["unresolved"])
    out = emit_population_denominator("baseline", "ahc", _UnweightedPandasLike())
    assert out is None
    row = rows[before]
    assert row["status"] == "pe_gap" and row["value"] is None
    assert row["metric"] == "population_ahc"
    assert not any(r["value"] == 100_000.0 for r in rows[before:])
    del rows[before:]
    del meta["unresolved"][gaps_before:]


def test_population_denominator_emits_weighted_count_as_ok():
    before = len(rows)
    out = emit_population_denominator("baseline", "bhc", _microseries(67_000_000.0))
    assert out == 67_000_000.0
    assert rows[before]["status"] == "ok"
    assert rows[before]["value"] == 67_000_000.0
    assert rows[before]["subgroup"] == "total"
    del rows[before:]


def test_population_denominator_carries_its_subgroup():
    """Each numerator cut gets a matching denominator row: the subgroup
    lands on the denominator so a children's rate divides by children."""
    before = len(rows)
    emit_population_denominator(
        "baseline", "ahc", _microseries(12_000_000.0), "children"
    )
    assert rows[before]["subgroup"] == "children"
    assert rows[before]["metric"] == "population_ahc"
    del rows[before:]


# --- geography restriction refusal -----------------------------------------


def test_restricted_mask_refuses_unanchored_restrictions():
    """A GB/NI line whose entity has no country anchor must go pe_gap —
    an unrestricted total is never emitted under a restricted label."""
    masks = {"person": {"UK": [True], "GB": [True], "NI": [False]}}
    _, honoured = restricted_mask(masks, "benunit", "GB")
    assert not honoured
    _, honoured = restricted_mask(masks, "person", "GB")
    assert honoured


def test_restricted_mask_treats_uk_as_unrestricted():
    _, honoured = restricted_mask({}, "household", "UK")
    assert honoured


# --- fullpart verification -------------------------------------------------


def _row(run, program, metric, value, status="ok"):
    return {
        "run": run,
        "country": "UK",
        "program": program,
        "metric": metric,
        "subgroup": "total",
        "geography": "GB",
        "value": value,
        "status": status,
    }


def test_identical_fullpart_is_a_hard_failure():
    base = [_row("baseline", "pension_credit", "recipient_count", 1_320_000.0)]
    same = [_row("fullpart", "pension_credit", "recipient_count", 1_320_000.0)]
    with pytest.raises(RuntimeError, match="pension_credit"):
        uk.assert_fullpart_moved(base, same)


def test_nothing_comparable_is_a_hard_failure():
    base = [_row("baseline", "pension_credit", "recipient_count", None, "pe_gap")]
    full = [_row("fullpart", "pension_credit", "recipient_count", None, "pe_gap")]
    with pytest.raises(RuntimeError, match="nothing verifies"):
        uk.assert_fullpart_moved(base, full)


def test_one_benefit_moving_does_not_bless_another():
    """The silent-100%-take-up failure class: UC moved but PC did not.
    A global any-value-moved check passes this; the per-benefit contract
    must fail it, naming the stuck benefit."""
    base = [
        _row("baseline", "universal_credit", "recipient_count", 5_000_000.0),
        _row("baseline", "pension_credit", "recipient_count", 1_320_000.0),
    ]
    full = [
        _row("fullpart", "universal_credit", "recipient_count", 6_400_000.0),
        _row("fullpart", "pension_credit", "recipient_count", 1_320_000.0),
    ]
    with pytest.raises(RuntimeError, match="pension_credit"):
        uk.assert_fullpart_moved(base, full)


def _pair(run, program, count, spend):
    return [
        _row(run, program, "recipient_count", count),
        _row(run, program, "benefit_spending", spend),
    ]


def _validated_rows(run, bump=0.0):
    out = []
    for program, count, spend in (
        ("pension_credit", 1_320_000.0, 6.0e9),
        ("universal_credit", 5_000_000.0, 70.0e9),
        ("child_benefit", 7_000_000.0, 12.0e9),
    ):
        out += _pair(run, program, count + bump, spend + bump)
    return out


def test_stuck_component_warns_but_does_not_fail():
    """savings_credit_only is closed to new claims: a forced-on PC can
    move the aggregate while the component stays put — warn-only."""
    base = _validated_rows("baseline") + _pair(
        "baseline", "savings_credit_only", 120_000.0, 0.3e9
    )
    full = _validated_rows("fullpart", bump=100_000.0) + _pair(
        "fullpart", "savings_credit_only", 120_000.0, 0.3e9
    )
    uk.assert_fullpart_moved(base, full)
    assert meta["fullpart_moved"]["by_program"]["savings_credit_only"]["moved"] == 0


def test_moved_fullpart_passes_and_is_logged_per_program():
    uk.assert_fullpart_moved(
        _validated_rows("baseline"), _validated_rows("fullpart", 1)
    )
    assert meta["fullpart_moved"]["compared"] == 6
    assert meta["fullpart_moved"]["moved"] == 6
    assert meta["fullpart_moved"]["direction"] == "increase"
    pc = meta["fullpart_moved"]["by_program"]["pension_credit"]
    assert pc["metrics"]["recipient_count"] == {"compared": 1, "moved": 1}
    assert pc["metrics"]["benefit_spending"] == {"compared": 1, "moved": 1}


def test_one_metric_moving_is_not_a_pass():
    """The round-2 probe: a frozen recipient_count with a moved spending
    figure read as "1/2 moved", which lets a broken caseload denominator —
    and hence a 100% take-up error — survive."""
    base = _validated_rows("baseline")
    full = _validated_rows("fullpart", bump=100_000.0)
    for r in full:
        if r["program"] == "pension_credit" and r["metric"] == "recipient_count":
            r["value"] = 1_320_000.0  # frozen caseload, moved spending
    with pytest.raises(RuntimeError, match="did not increase"):
        uk.assert_fullpart_moved(base, full)


def test_a_decrease_is_a_hard_failure():
    """Forcing take-up ON can only ADD recipients and spending. Accepting
    any movement is how a receipt-gated benefit driven toward zero reads
    as healthy."""
    base = _validated_rows("baseline")
    full = _validated_rows("fullpart", bump=100_000.0)
    for r in full:
        if r["program"] == "child_benefit" and r["metric"] == "recipient_count":
            r["value"] = 10.0
    with pytest.raises(RuntimeError, match="made these values FALL"):
        uk.assert_fullpart_moved(base, full)


def test_partial_metric_coverage_is_not_a_pass():
    base = _validated_rows("baseline")
    full = _validated_rows("fullpart", bump=100_000.0)
    base = [
        r
        for r in base
        if not (
            r["program"] == "universal_credit" and r["metric"] == "benefit_spending"
        )
    ]
    full = [
        r
        for r in full
        if not (
            r["program"] == "universal_credit" and r["metric"] == "benefit_spending"
        )
    ]
    with pytest.raises(RuntimeError, match="covers only part of the contract"):
        uk.assert_fullpart_moved(base, full)


# --- period handling -------------------------------------------------------


class _Var:
    def __init__(self, definition_period):
        self.definition_period = definition_period


@pytest.mark.parametrize(
    "period,expected_len,label",
    [("month", 12, "12 months"), ("year", 1, "year"), ("eternity", 1, "eternity")],
)
def test_periods_follow_the_variables_definition_period(period, expected_len, label):
    periods, got_label = uk.periods_for(_Var(period), 2026)
    assert len(periods) == expected_len and got_label == label
    if period == "month":
        assert periods[0] == "2026-01" and periods[-1] == "2026-12"


def test_emit_and_pe_gap_row_shape():
    before = len(rows)
    emit("baseline", "pension_credit", "recipient_count", "total", "GB", 1_320_000)
    pe_gap(
        "baseline", "pension_credit", "recipient_count", "total", "UK", "some_concept"
    )
    ok_row, gap_row = rows[before], rows[before + 1]
    assert ok_row["country"] == "UK" and ok_row["status"] == "ok"
    assert ok_row["value"] == 1_320_000.0
    assert gap_row["status"] == "pe_gap" and gap_row["value"] is None
    assert meta["unresolved"][-1]["concept"] == "some_concept"
    del rows[before:]
    meta["unresolved"].pop()


def test_every_row_says_which_lane_and_unit_it_answers():
    """The closed UK registry keeps DWP benefit_units distinct from UKMOD
    families, so one generic benunit count cannot serve both lanes."""
    before = len(rows)
    emit("baseline", "pension_credit", "recipient_count", "total", "GB", 1.0)
    emit("baseline", "universal_credit", "recipient_count", "total", "GB", 1.0)
    dwp, ukmod = rows[before], rows[before + 1]
    assert (dwp["source"], dwp["unit_concept"]) == ("dwp_takeup", "benefit_units")
    assert (ukmod["source"], ukmod["unit_concept"]) == ("ukmod", "families")
    assert dwp["unit_concept"] != ukmod["unit_concept"]


def test_an_unattributed_row_raises():
    with pytest.raises(RuntimeError, match="no source/unit assignment"):
        emit("baseline", "invented_program", "recipient_count", "total", "GB", 1.0)


def test_gaps_are_citable():
    """Descriptive gate #9: a gap carries a rationale and an action link,
    or it is an absence rather than a finding — and the exporter only
    surfaces claims that already have a result."""
    before = len(rows)
    pe_gap(
        "fullpart",
        "housing_benefit",
        "recipient_count",
        "total",
        "GB",
        "housing_benefit",
        reason="housing_benefit_receipt_gated",
    )
    gap = rows[before]
    assert gap["gap_reason"] == "housing_benefit_receipt_gated"
    assert "receipt-gated" in gap["gap_rationale"].lower()
    assert gap["action_link"].startswith("https://github.com/PolicyEngine/")
    assert "would_claim_uc" in gap["gap_rationale"]


def test_an_unregistered_gap_reason_raises():
    with pytest.raises(RuntimeError, match="unregistered gap reason"):
        pe_gap(
            "baseline",
            "pension_credit",
            "recipient_count",
            "total",
            "GB",
            "x",
            reason="just_because",
        )


def test_pension_credit_components_are_dwps_concepts_not_the_engines():
    """guarantee_credit / savings_credit never consult would_claim_pc —
    only the aggregate does — and the closed registry knows
    savings_credit_only, never a bare savings_credit."""
    programs = [p for p, _, _, _, _ in uk.PC_COMPONENT_LINES]
    assert programs == ["guarantee_credit", "savings_credit_only"]
    # savings-credit-ONLY additionally requires guarantee credit to be zero
    sc_only = next(
        line for line in uk.PC_COMPONENT_LINES if line[0] == "savings_credit_only"
    )
    assert sc_only[4] == "guarantee_credit"
    assert uk.PC_CLAIM_FLAG == "would_claim_pc"
    assert uk.PC_CLAIM_FLAG in CANDIDATES
    # and the raw components are no longer plain benefit lines
    plain = {p for p, _, _, _ in BENEFIT_LINES}
    assert "guarantee_credit" not in plain and "savings_credit" not in plain


# --- output location (decided deliberately post-#74) -----------------------


def test_outputs_land_in_the_tracked_pe_directory():
    """Run OUTPUTS, not derived build artifacts: the operator commits
    them from the managed environment and a later build reads them as an
    input. data/pe/ is already tracked (the US pe_metrics.json lives
    there), so their first creation is a normal commit rather than
    something the no-drift gate has to be taught about."""
    assert uk.OUT.name == "pe" and uk.OUT.parent.name == "data"
    src = inspect.getsource(uk)
    assert "pe_uk_metrics.json" in src and "pe_uk_meta.json" in src
    assert "may be absent from a checkout" in src


def test_every_gap_reason_is_cited():
    for reason, (rationale, link) in uk.GAP_REASONS.items():
        assert len(rationale) > 60, reason
        assert link.startswith("https://github.com/PolicyEngine/"), reason


def test_hbai_gap_path_is_exhaustive():
    """The concrete round-2 instance: when a poverty variable was
    unavailable the loop emitted only the total-numerator gap and
    `continue`d, so an empty-registry probe produced 2 HBAI gaps where 12
    claims were owed — and the other 10 simply vanished."""
    src = inspect.getsource(uk.compute_run)
    assert "def hbai_gaps(" in src
    # 2 bases x 3 subgroups x 2 metrics = 12 owed cells
    assert "hbai_gaps(hc, concept)" in src
    subgroups = ("total", "children", "pensioners")
    metrics = ("poverty_count_{hc}", "population_{hc}")
    assert len(subgroups) * len(metrics) * 2 == 12


# --- verified against a real policyengine-uk 2.89.2 ------------------------


def test_the_band_booleans_are_only_a_fallback():
    """Checked against the certified engine: none of the six boolean band
    variables exists, so `tax_band` must lead. Resolution order matters —
    leading with the booleans guaranteed three uncited gaps per run."""
    enum_first = [c for _, _, c in HMRC_BAND_CUTS]
    assert all(c in CANDIDATES for c in enum_first)
    src = inspect.getsource(uk.compute_run)
    assert src.index('resolve(vs, "tax_band")') < src.index("person_bool(band_concept)")


def test_the_enum_array_is_decoded_before_comparison():
    """An EnumArray holds integer INDICES; decode_to_str() turns them into
    member names. Comparing the undecoded array to "BASIC" would match
    nothing and silently empty every band cut."""
    src = inspect.getsource(uk.compute_run)
    assert "decode_to_str()" in src
    assert "did not come back as a decodable" in src


# --- certified-artifact compute route -------------------------------------


def test_the_certified_bundle_is_committed_so_verification_is_offline():
    """A run checks the artifact it was handed against this digest
    before building a simulation, rather than trusting a filename."""
    b = uk.certified_bundle()
    assert b["revision"] == "populace-uk-2023-dd68c73-4aa4b14-20260619T023711Z"
    assert len(b["sha256"]) == 64
    assert b["compatible_model_packages"] == [
        {"name": "policyengine-uk", "specifier": "==2.89.2"}
    ]


@pytest.mark.parametrize(
    "new, legacy, expected",
    [
        (None, None, None),
        (None, "", None),
        (None, "old.h5", "old.h5"),
        ("", None, None),
        ("", "", None),
        ("", "old.h5", "old.h5"),
        ("new.h5", None, "new.h5"),
        ("new.h5", "", "new.h5"),
        ("new.h5", "old.h5", "new.h5"),
    ],
)
def test_artifact_env_precedence(tmp_path, monkeypatch, new, legacy, expected):
    """Only use the managed harness when neither variable supplies a path."""
    monkeypatch.delenv(uk.UK_ARTIFACT_ENV, raising=False)
    monkeypatch.delenv(uk.UK_ARTIFACT_ENV_OLD, raising=False)
    for name, value in ((uk.UK_ARTIFACT_ENV, new), (uk.UK_ARTIFACT_ENV_OLD, legacy)):
        if value is not None:
            monkeypatch.setenv(name, str(tmp_path / value) if value else "")
    if expected is None:
        assert uk.verified_artifact_path() is None
    else:
        with pytest.raises(SystemExit, match="does not exist") as exc:
            uk.verified_artifact_path()
        assert str(tmp_path / expected) in str(exc.value)


def test_artifact_env_spaces_are_a_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(uk.UK_ARTIFACT_ENV, "   ")
    monkeypatch.setenv(uk.UK_ARTIFACT_ENV_OLD, "old.h5")
    with pytest.raises(SystemExit, match="=    does not exist"):
        uk.verified_artifact_path()


def test_a_wrong_sized_file_is_refused_before_it_is_hashed(tmp_path, monkeypatch):
    f = tmp_path / "not-it.h5"
    f.write_bytes(b"0" * 2048)
    monkeypatch.setenv(uk.UK_ARTIFACT_ENV, str(f))
    with pytest.raises(SystemExit, match="refusing before hashing"):
        uk.verified_artifact_path()


def test_a_missing_file_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv(uk.UK_ARTIFACT_ENV, str(tmp_path / "absent.h5"))
    with pytest.raises(SystemExit, match="does not exist"):
        uk.verified_artifact_path()


def test_the_digest_check_cannot_be_skipped(tmp_path, monkeypatch):
    """The danger this module warned about was a bare Microsimulation on
    its DEFAULT dataset — an uncertified world wearing the same class
    name. What makes the explicit route admissible is that
    certification is asserted by EVIDENCE: the artifact's own digest
    and the engine the artifact declares. So there must be no path from
    the env var to a Simulation that skips either check."""
    artifact = tmp_path / "sample.h5"
    artifact.write_bytes(b"data")
    monkeypatch.setenv(uk.UK_ARTIFACT_ENV, str(artifact))
    bundle = {
        "size_bytes": 4,
        "sha256": uk._sha256(artifact),
        "revision": "test",
        "compatible_model_packages": [
            {"name": "policyengine-uk", "specifier": "==1.0"}
        ],
    }
    monkeypatch.setattr(uk, "certified_bundle", lambda: bundle)
    monkeypatch.setattr(uk.importlib.metadata, "version", lambda name: "1.0")
    assert uk.verified_artifact_path() == (artifact, bundle["sha256"], bundle)
    bundle["compatible_model_packages"][0]["specifier"] = "==2.0"
    with pytest.raises(SystemExit, match="certified bundle declares ==2.0"):
        uk.verified_artifact_path()
    bundle["compatible_model_packages"][0]["specifier"] = "==1.0"
    artifact.write_bytes(b"edit")
    with pytest.raises(SystemExit, match=f"sha256 {uk._sha256(artifact)} != certified"):
        uk.verified_artifact_path()
    build = inspect.getsource(uk.build_sim)
    # the bare Microsimulation is reachable ONLY through the verified path
    assert "from policyengine_uk import Microsimulation" in build
    assert build.index("verified = verified_artifact_path()") < build.index(
        "from policyengine_uk import Microsimulation"
    )


def test_the_run_records_which_harness_actually_served():
    """Results computed through the explicit route must be
    distinguishable from managed-harness results without trusting
    prose."""
    build = inspect.getsource(uk.build_sim)
    assert '"harness": harness' in build
    assert '"engine_version": importlib.metadata.version("policyengine-uk")' in build
    assert "explicit certified artifact (sha256-verified)" in build


# --- fullpart unexpressible: every emission path must consult it -----------


def test_every_unexpressible_program_is_gapped_on_every_emission_path():
    """#128. housing_benefit_pensioners was DECLARED unexpressible and
    still published a number, because the check lived only in the
    BENEFIT_LINES loop while that program is emitted on its own path.
    The declaration is in one place; every path must consult it."""
    # Counting a substring would let a COMMENT mentioning
    # FULLPART_UNEXPRESSIBLE satisfy the pin without a real guard
    # (DTrim99 on #135). Walk the AST and count actual `if` tests, so
    # the pin cannot be spoofed by prose.
    tree = ast.parse(textwrap.dedent(inspect.getsource(uk.compute_run)))
    guards = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.If)
        and any(
            isinstance(n, ast.Name) and n.id == "FULLPART_UNEXPRESSIBLE"
            for n in ast.walk(node.test)
        )
    ]
    emitted_outside_benefit_lines = {
        p
        for p in uk.FULLPART_UNEXPRESSIBLE
        if p not in {b[0] for b in uk.BENEFIT_LINES}
    }
    # one guard for the BENEFIT_LINES loop, plus one per program that is
    # emitted somewhere else
    assert len(guards) >= 1 + len(emitted_outside_benefit_lines), (
        f"{emitted_outside_benefit_lines} are emitted outside BENEFIT_LINES "
        "and need their own FULLPART_UNEXPRESSIBLE guard"
    )


def test_pension_age_hb_is_declared_unexpressible_and_guarded():
    assert uk.PENSION_AGE_HB_LINE[0] == "housing_benefit_pensioners"
    assert uk.PENSION_AGE_HB_LINE[0] in uk.FULLPART_UNEXPRESSIBLE
    assert uk.PENSION_AGE_HB_LINE[0] not in {b[0] for b in uk.BENEFIT_LINES}
    src = inspect.getsource(uk.compute_run)
    # the guard sits on the pension-age path, before the SP-age anchor
    i_guard = src.index("PENSION_AGE_HB_LINE")
    i_anchor = src.index('person_bool("is_SP_age")')
    assert "in FULLPART_UNEXPRESSIBLE" in src[i_guard:i_anchor]


def test_the_guard_does_not_skip_the_rows_that_follow():
    """The first fix used an early `return`, which would have silently
    dropped the HBAI poverty counterparts emitted after the HB block."""
    src = inspect.getsource(uk.compute_run)
    i_guard = src.index("PENSION_AGE_HB_LINE")
    i_hbai = src.index("hbai poverty counterparts")
    between = src[i_guard:i_hbai]
    # Any depth, not just the 8-space one the first version
    # matched (DTrim99 on #135): a return nested deeper would
    # skip the same rows.
    assert re.search(r"\n\s+return\b", between) is None
    assert "else:" in between


def test_unexpressible_programs_are_never_in_the_movement_contract():
    """A program that cannot be built must not also be required to move
    — that would force the wrong-direction number back in."""
    for program in uk.FULLPART_UNEXPRESSIBLE:
        assert program not in uk.TAKEUP_VALIDATED_PROGRAMS


def _synthetic_run(monkeypatch, tmp_path):
    import json

    def compute(run, fullpart):
        meta["runs"][run] = {
            "engine_version": "2.89.2",
            "bundle": uk.certified_bundle(),
            "year": uk.YEAR,
        }
        emit(run, "income_tax", "tax_liability", "total", "UK", 100)
        emit(run, "hbai_low_income", "poverty_count_bhc", "children", "UK", 3)
        emit(run, "hbai_low_income", "population_bhc", "children", "UK", 12)
        for program in uk.TAKEUP_VALIDATED_PROGRAMS:
            for metric in uk.TAKEUP_SENSITIVE_METRICS:
                emit(run, program, metric, "total", "GB", 10 if fullpart else 8)
        pe_gap(run, "income_tax", "taxpayer_count", "total", "UK", "tax_band")

    monkeypatch.setattr(uk, "OUT", tmp_path)
    monkeypatch.setattr(uk.sys, "argv", ["compute", "2023"])
    monkeypatch.setattr(uk, "compute_run", compute)
    monkeypatch.setattr(uk, "YEAR", uk.YEAR)
    uk.main()
    return json.loads((tmp_path / "pe_uk_metrics.json").read_text())


def test_equal_uk_amounts_identify_their_runs(monkeypatch, tmp_path):
    import json

    first = _synthetic_run(monkeypatch, tmp_path)
    assert first[0]["value"] == 100
    assert first[0]["engine_version"] == "2.89.2"
    second = _synthetic_run(monkeypatch, tmp_path)
    assert len(first) == len(second)
    assert first[0]["run_id"] != second[0]["run_id"]
    runs = json.loads((tmp_path / "pe_uk_meta.json").read_text())["runs"]
    for row in second:
        assert row["data_bundle"] == uk.certified_bundle()["revision"]
        for key in ("engine_version", "data_bundle", "computed_at", "run_id"):
            assert row[key] and row[key] == runs[row["run"]][key]


def test_uk_results_match_claim_identity_and_derive_rates(monkeypatch, tmp_path):
    from dataclasses import replace

    from scorecard_db.db import ScorecardDB
    from scorecard_db.models import ExternalScore
    from scorecard_db.produce_uk_counterparts import produce

    path = tmp_path / "claims.db"
    assert produce(path, tmp_path) == 0
    raw = _synthetic_run(monkeypatch, tmp_path)
    assert not any(row["metric"].endswith("_rate") for row in raw)
    common = {"country": "UK", "geography": "UK", "fy": "2023-24"}
    tax = ExternalScore(
        "uk_hmrc",
        "tax_liability",
        "gbp",
        2024,
        "fiscal_year",
        90,
        conditions=dict(common, program="income_tax"),
    )
    takeup = replace(
        tax,
        source="dwp_takeup",
        metric="participation_rate",
        unit_concept="share",
        conditions=dict(
            common, program="pension_credit", geography="GB", basis="caseload"
        ),
    )
    poverty = replace(
        takeup,
        source="dwp_hbai",
        metric="poverty_rate",
        conditions=dict(
            common,
            housing_costs="bhc",
            equivalisation="modified_oecd",
            poverty_line="relative_60_median",
            subgroup="children",
        ),
    )
    db = ScorecardDB(path)
    db.upsert_scores(
        [
            tax,
            takeup,
            poverty,
            replace(tax, conditions=dict(tax.conditions, country="US")),
            replace(tax, source="ukmod"),
            replace(tax, unit_concept="persons"),
            replace(tax, metric="taxpayer_count", unit_concept="persons"),
            replace(tax, conditions=dict(tax.conditions, income_group="upper")),
        ]
    )
    assert produce(path, tmp_path) == 4
    attached = {r["claim_id"]: r for r in db.comparisons() if r["pe_status"]}
    assert attached[tax.claim_id()]["pe_value"] == 100
    assert attached[takeup.claim_id()]["pe_value"] == pytest.approx(0.8)
    assert attached[poverty.claim_id()]["pe_value"] == pytest.approx(0.25)
    assert sum(r["pe_status"] == "pe_gap" for r in attached.values()) == 1
    stored = db.conn.execute(
        "SELECT run_id FROM pe_results WHERE claim_id = ?", (tax.claim_id(),)
    ).fetchone()
    assert stored[0] == raw[0]["run_id"]
    db.close()


@pytest.mark.parametrize(
    "field", ["engine_version", "data_bundle", "computed_at", "run_id"]
)
def test_missing_uk_row_metadata_rejected(monkeypatch, tmp_path, field):
    from scorecard_db.produce_uk_counterparts import _index

    raw = _synthetic_run(monkeypatch, tmp_path)
    del raw[0][field]
    with pytest.raises(ValueError, match="provenance"):
        _index(raw, meta)


def test_uncertified_uk_run_rejected(monkeypatch, tmp_path):
    _synthetic_run(monkeypatch, tmp_path)
    run = meta["runs"]["baseline"]
    with pytest.raises(ValueError, match="bundle"):
        uk.run_provenance(dict(run, bundle={}))
    with pytest.raises(ValueError, match="engine_version"):
        uk.run_provenance(dict(run, engine_version=None))
