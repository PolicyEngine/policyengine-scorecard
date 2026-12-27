"""Certified-event numerical identities, exercised without a population download."""

import copy
import hashlib
import json
import os
import sys
from operator import attrgetter
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from pipeline import compute_uk_ab2025 as ab
from pipeline import compute_uk_event as compute
from pipeline import diagnose_uk_event_models as diagnose
from pipeline import stage_uk_event as stage


@pytest.fixture(autouse=True)
def engine_free_environment(monkeypatch):
    """These tests stub the engine; the installed-environment check that
    precedes every real run is tested in test_uk_replay_variants.py."""
    monkeypatch.setattr(compute, "check_variant_environment", lambda variant: {})
    # The synthetic legacy world below (build "certified-test") stands in for
    # the legacy record's dataset.
    monkeypatch.setattr(
        stage, "legacy_dataset_identity", lambda path: ("a" * 64, "certified-test")
    )


def test_optional_engine_provenance_preserves_legacy_metadata(monkeypatch):
    variable = SimpleNamespace(
        label="Income tax",
        entity=SimpleNamespace(key="person"),
        definition_period="year",
        unit="currency-GBP",
        documentation="The tax formula.",
    )
    system = SimpleNamespace(variables={"income_tax": variable})
    monkeypatch.setattr(
        compute.fiscal.inspect,
        "getsourcefile",
        lambda cls: "/venv/policyengine_uk/variables/income_tax.py",
    )
    legacy = compute.fiscal.variable_metadata(system, ["income_tax"])
    assert legacy == {
        "income_tax": {
            "label": "Income tax",
            "entity": "person",
            "definition_period": "year",
            "unit": "currency-GBP",
        }
    }
    enriched = compute.fiscal.variable_metadata(
        system, ["income_tax"], include_engine_provenance=True
    )
    assert enriched == {
        "income_tax": {
            **legacy["income_tax"],
            "documentation": "The tax formula.",
            "engine_source": "policyengine_uk/variables/income_tax.py",
        }
    }


def test_worker_interrupt_terminates_owned_children_before_shutdown(monkeypatch):
    calls = []

    class Process:
        def is_alive(self):
            return True

        def terminate(self):
            calls.append("terminate")

    class Executor:
        def __init__(self, **kwargs):
            assert kwargs["max_workers"] == 2
            self._processes = {1: Process(), 2: Process()}

        def map(self, *args):
            raise KeyboardInterrupt

        def shutdown(self, **kwargs):
            calls.append(("shutdown", kwargs))

    monkeypatch.setattr(compute, "ProcessPoolExecutor", Executor)
    with pytest.raises(KeyboardInterrupt):
        list(compute.parallel_year_results([{}], 2))
    assert calls == [
        "terminate",
        "terminate",
        ("shutdown", {"wait": True, "cancel_futures": True}),
    ]


def measure(construction="reversal_on_certified_world"):
    return {
        "measure_key": "test_event__tax_and_benefit",
        "title": "An announcement",
        "computability": "partial",
        "construction": construction,
        "commences_fy": "2024-25",
        "pe_baseline_modifier": {"gov.tax.rate": 0.2},
        "head_variables": ["income_tax", "universal_credit"],
        "heads": [
            {
                "obr_head": "Income tax",
                "pe_variables": ["income_tax"],
                "channel": "tax",
            },
            {
                "obr_head": "Welfare inside cap",
                "pe_variables": ["universal_credit"],
                "channel": "spending",
            },
        ],
        "source_rows": [
            {
                "source_row_id": "tax",
                "fy": "2024-25",
                "metric": "revenue_change",
                "tax_head": "Income tax",
                "value_gbp": 100,
            },
            {
                "source_row_id": "benefit",
                "fy": "2024-25",
                "metric": "exchequer_impact",
                "tax_head": "Welfare inside cap",
                "value_gbp": -30,
            },
        ],
    }


def simulation(tax=1000, benefit=1000):
    return {
        "aggregates_gbp": {
            "income_tax": float(tax),
            "universal_credit": float(benefit),
        },
        "variable_metadata": {
            "income_tax": {"entity": "person", "definition_period": "year"},
            "universal_credit": {"entity": "benunit", "definition_period": "year"},
        },
        "policyengine_bundle": {
            "model_version": "2.89.2",
            "certified_data_build_id": "certified-test",
        },
        "dataset_sha256_before": "a" * 64,
        "dataset_sha256_after": "a" * 64,
        "performance": {"wall_seconds": 1},
    }


def artifact(base, reform, construction="reversal_on_certified_world"):
    m = measure(construction)
    if construction != "reversal_on_certified_world":
        m.pop("pe_baseline_modifier")
        m["pe_reform_delta"] = {"gov.tax.rate": 0.3}
    world = ab.worlds_for(m, {m["measure_key"]: m}, years=[2024])
    return compute.build_artifact(
        measure=m,
        world=world,
        year=2024,
        baseline=base,
        reform=reform,
        certified=reform if construction == "reversal_on_certified_world" else base,
        registry_sha256="b" * 64,
        event="test_event",
    )


@settings(deadline=None)
@given(
    st.integers(-(10**10), 10**10),
    st.integers(-(10**10), 10**10),
    st.integers(-(10**10), 10**10),
    st.integers(-(10**10), 10**10),
)
def test_reversal_preserves_literal_delta_and_orients_exchequer_gain(bt, bb, rt, rb):
    a = artifact(simulation(bt, bb), simulation(rt, rb))
    assert a["head_effects"] == {"income_tax": rt - bt, "universal_credit": -(rb - bb)}
    assert a["literal_reversal_minus_certified_gbp"] == {
        "income_tax": bt - rt,
        "universal_credit": -(bb - rb),
    }
    assert all(
        a["head_effects"][v] == -a["literal_reform_minus_baseline"][v]
        for v in a["head_effects"]
    )
    assert sum(a["head_effects"].values()) == a["measure_total_gbp"]
    stage.validate_artifact(a, measure(), 2024, "b" * 64, "a" * 64)


@settings(deadline=None)
@given(st.integers(-(10**10), 10**10), st.integers(-(10**10), 10**10))
def test_forward_tax_receipts_positive_and_benefit_outlays_negative(tax, benefit):
    a = artifact(
        simulation(0, 0), simulation(tax, benefit), "forward_delta_on_certified_world"
    )
    assert a["head_effects"] == {"income_tax": tax, "universal_credit": -benefit}
    assert a["literal_reform_minus_baseline"] == a["head_effects"]
    assert a["measure_total_gbp"] == tax - benefit


def test_artifact_bytes_ignore_nondeterministic_runtime_measurements():
    b, r = simulation(900, 1000), simulation(1000, 1030)
    first = compute.canonical_bytes(artifact(b, r))
    b["performance"] = {"wall_seconds": 200, "peak_rss": 9000}
    r["performance"] = {"wall_seconds": 23, "peak_rss": 3000}
    assert compute.canonical_bytes(artifact(b, r)) == first


def test_shared_ab2025_world_defaults_and_explicit_old_window_identical():
    index = ab.load_registry()
    assert ab.computable(index) == ab.computable(index, years=ab.YEARS)
    assert ab.world_coverage_gaps(index) == ab.world_coverage_gaps(
        index, years=ab.YEARS
    )
    assert ab._windows(0.21) == [("2026-01-01.2035-12-31", 0.21)]
    assert ab._windows(0.21, years=[2023, 2024]) == [("2023-01-01.2035-12-31", 0.21)]
    assert ab._windows({"2023-04-06.2024-04-05": 0.21}) == [
        ("2023-04-06.2024-04-05", 0.21)
    ]
    with pytest.raises(ValueError, match="reversed period"):
        ab._windows({"2024-04-06.2023-04-05": 0.21})


def test_non_january_reform_dates_are_handled_by_explicit_annual_lookup():
    dated = {"gov.tax.rate": {"2023-04-06.2025-04-05": 0.21}}
    assert compute.annual_reform(dated) == {
        "gov.tax.rate": {"2024-01-01.2025-12-31": 0.21}
    }
    # A mid-year start does not acquire an effect in that same FY proxy.
    with pytest.raises(ValueError, match="no 1 January annual lookup"):
        compute.annual_reform({"gov.tax.rate": {"2023-04-06.2023-12-31": 0.21}})
    january = {"gov.tax.rate": {"2023-01-01.2025-12-31": 0.21}}
    assert compute.annual_reform(january) == january
    with pytest.raises(TypeError, match="explicit dated reform windows"):
        compute.annual_reform({"gov.tax.rate": 0.21})


def test_uc_health_reform_uses_managed_scenario_and_other_dicts_keep_path(monkeypatch):
    health = {compute.UC_HEALTH_ELEMENT_PARAMETER: {"2026-01-01.2029-12-31": 437.66}}
    scenario = object()
    monkeypatch.setattr(compute, "uc_health_scenario", lambda reform: scenario)
    calls = []

    def managed(**kwargs):
        calls.append(kwargs)
        return simulation()

    monkeypatch.setattr(compute.fiscal, "run_managed_simulation", managed)
    monkeypatch.setattr(compute.fiscal, "assert_managed_bundle", lambda *args: None)
    pre = {
        "runtime_dataset_source": "/certified.h5",
        "sha256": "a" * 64,
        "release_bundle": {},
    }
    compute.run_sim(2026, ["universal_credit"], health, pre)
    assert calls[0]["reform"] is None
    assert calls[0]["scenario"] is scenario
    tax = {"gov.tax.rate": {"2024-10-30.2035-12-31": 0.21}}
    compute.run_sim(2026, ["income_tax"], tax, pre)
    assert calls[1]["reform"] == {"gov.tax.rate": {"2025-01-01.2035-12-31": 0.21}}
    assert "scenario" not in calls[1]


NATIONAL_INSURANCE = "gov.hmrc.national_insurance."
EMPLOYER_RATE = NATIONAL_INSURANCE + "class_1.rates.employer"
EMPLOYER_RATE_ON_SCALE = NATIONAL_INSURANCE + "class_1.employer_scale[1].rate"


def record_managed_reforms(monkeypatch, *, engine_has_scales):
    """The reform each run_sim call hands to the managed simulation, on a
    stand-in for an engine with or without the National Insurance scales."""
    monkeypatch.setattr(
        ab, "engine_has_national_insurance_scales", lambda: engine_has_scales
    )
    submitted = []

    def managed(**kwargs):
        submitted.append(kwargs["reform"])
        return {**simulation(), "processed_parameter_values": {}}

    monkeypatch.setattr(compute.fiscal, "run_managed_simulation", managed)
    monkeypatch.setattr(compute.fiscal, "assert_managed_bundle", lambda *args: None)
    return submitted


def replay_inputs():
    return {
        "runtime_dataset_source": "/certified.h5",
        "sha256": "a" * 64,
        "release_bundle": {},
        "parameter_checks": [],
    }


def test_a_replay_submits_scale_paths_to_an_engine_that_has_them(monkeypatch):
    submitted = record_managed_reforms(monkeypatch, engine_has_scales=True)
    windows = {"2025-01-01.2035-12-31": 0.138}
    registry_reform = {EMPLOYER_RATE: windows, "gov.tax.rate": windows}
    result = compute.run_sim(2026, ["ni_employer"], registry_reform, replay_inputs())
    assert submitted == [{EMPLOYER_RATE_ON_SCALE: windows, "gov.tax.rate": windows}]
    # The record keeps the registry's paths, so variants compare key by key.
    route = result["parameter_reform_route"]
    assert route["submitted_reform"] == registry_reform

    both_names = {EMPLOYER_RATE: windows, EMPLOYER_RATE_ON_SCALE: windows}
    with pytest.raises(ValueError) as refusal:
        compute.run_sim(2026, ["ni_employer"], both_names, replay_inputs())
    assert EMPLOYER_RATE in str(refusal.value)
    assert EMPLOYER_RATE_ON_SCALE in str(refusal.value)
    assert len(submitted) == 1


def test_a_replay_submits_the_registry_paths_to_an_engine_without_scales(monkeypatch):
    submitted = record_managed_reforms(monkeypatch, engine_has_scales=False)
    windows = {"2025-01-01.2035-12-31": 0.138}
    registry_reform = {EMPLOYER_RATE: windows, "gov.tax.rate": windows}
    result = compute.run_sim(2026, ["ni_employer"], registry_reform, replay_inputs())
    assert submitted == [registry_reform]
    assert result["parameter_reform_route"]["submitted_reform"] == registry_reform


@pytest.mark.parametrize("engine_has_scales", [True, False])
def test_the_scales_are_found_by_their_file_in_the_installed_engine(
    tmp_path, monkeypatch, engine_has_scales
):
    package = tmp_path / "policyengine_uk"
    class_1 = package / "parameters/gov/hmrc/national_insurance/class_1"
    class_1.mkdir(parents=True)
    # Importing the engine takes seconds; finding a file must not need it.
    (package / "__init__.py").write_text("raise AssertionError('imported')\n")
    if engine_has_scales:
        (class_1 / "employee_scale.yaml").write_text("brackets: []\n")
    monkeypatch.delitem(sys.modules, "policyengine_uk", raising=False)
    monkeypatch.syspath_prepend(tmp_path)
    find_scales = ab.engine_has_national_insurance_scales.__wrapped__  # uncached
    assert find_scales() is engine_has_scales


def test_a_health_element_reform_takes_scale_paths_into_its_scenario(monkeypatch):
    submitted = record_managed_reforms(monkeypatch, engine_has_scales=True)
    in_scenario = []
    monkeypatch.setattr(
        compute,
        "uc_health_scenario",
        lambda reform, *, parameter_checks: in_scenario.append(reform) or object(),
    )
    windows = {"2026-01-01.2029-12-31": 0.138}
    health = {compute.UC_HEALTH_ELEMENT_PARAMETER: windows}
    registry_reform = {**health, EMPLOYER_RATE: windows}
    compute.run_sim(2026, ["ni_employer"], registry_reform, replay_inputs())
    assert in_scenario == [{**health, EMPLOYER_RATE_ON_SCALE: windows}]
    assert submitted == [None]


def system_whose_paths_answer_differently():
    """0.15 on the scale and 0.138 at the old path show which one was read."""
    class_1 = SimpleNamespace(
        rates=SimpleNamespace(employer=lambda instant: 0.138),
        employer_scale=SimpleNamespace(
            brackets=[
                SimpleNamespace(rate=lambda instant: 0.0),
                SimpleNamespace(rate=lambda instant: 0.15),
            ]
        ),
    )
    hmrc = SimpleNamespace(national_insurance=SimpleNamespace(class_1=class_1))
    return SimpleNamespace(parameters=SimpleNamespace(gov=SimpleNamespace(hmrc=hmrc)))


def test_a_processed_value_is_read_at_the_scale_and_recorded_under_the_registry_path(
    monkeypatch,
):
    monkeypatch.setattr(ab, "engine_has_national_insurance_scales", lambda: True)
    sim = SimpleNamespace(tax_benefit_system=system_whose_paths_answer_differently())
    check = {"year": 2026, "intended_values": {EMPLOYER_RATE: 0.15}}
    assert compute.check_processed_parameters(sim, [check]) == {EMPLOYER_RATE: 0.15}


@pytest.mark.parametrize("engine_has_scales, value", [(True, 0.15), (False, 0.138)])
def test_a_diagnosis_reads_an_old_path_where_the_engine_holds_it(
    monkeypatch, engine_has_scales, value
):
    monkeypatch.setattr(
        ab, "engine_has_national_insurance_scales", lambda: engine_has_scales
    )
    system = system_whose_paths_answer_differently()
    assert diagnose.resolve(system, EMPLOYER_RATE, "2026-01-01") == value


def test_an_old_path_and_its_scale_path_give_the_same_national_insurance():
    """Skipped in CI, whose Python job has no policyengine-uk."""
    uk = pytest.importorskip("policyengine_uk")
    if not ab.engine_has_national_insurance_scales():
        pytest.skip("the installed policyengine-uk has no National Insurance scales")
    # The thresholds are weekly for Class 1 and annual for Class 4. Pay and
    # profits of £60,000 each lie above every one of them.
    new_values = {
        "class_1.rates.employee.main": 0.10,
        "class_1.rates.employee.additional": 0.03,
        "class_1.thresholds.primary_threshold": 200.0,
        "class_1.thresholds.upper_earnings_limit": 900.0,
        "class_1.rates.employer": 0.16,
        "class_1.thresholds.secondary_threshold": 120.0,
        "class_4.rates.main": 0.08,
        "class_4.rates.additional": 0.04,
        "class_4.thresholds.lower_profits_limit": 11_000.0,
        "class_4.thresholds.upper_profits_limit": 48_000.0,
    }
    new_values = {NATIONAL_INSURANCE + path: v for path, v in new_values.items()}
    assert set(new_values) == set(ab.NATIONAL_INSURANCE_SCALE_PATHS)
    registry_reform = {
        path: {"2026-01-01.2035-12-31": value} for path, value in new_values.items()
    }
    scale_reform = compute.engine_path_reform(registry_reform)
    assert set(scale_reform) == set(ab.NATIONAL_INSURANCE_SCALE_PATHS.values())
    situation = {
        "people": {
            "person": {
                "age": {"2026": 40},
                "employment_income": {"2026": 60_000},
                "self_employment_income": {"2026": 60_000},
            }
        },
        "benunits": {"benunit": {"members": ["person"]}},
        "households": {"household": {"members": ["person"]}},
    }
    variables = (
        "ni_class_1_employee_primary",
        "ni_class_1_employee_additional",
        "ni_class_1_employer",
        "ni_class_4",
        "national_insurance",
    )

    def simulated(reform):
        sim = uk.Simulation(situation=situation, reform=reform)
        tree = sim.tax_benefit_system.parameters
        # Plain attributes reach the old name's own node; get_child would
        # convert the old path to the scale path itself.
        parameters = {
            path: (
                float(attrgetter(path)(tree)("2026-01-01")),
                float(tree.get_child(scale_path)("2026-01-01")),
            )
            for path, scale_path in ab.NATIONAL_INSURANCE_SCALE_PATHS.items()
        }
        contributions = {
            name: round(float(sim.calculate(name, 2026)[0]), 2) for name in variables
        }
        return parameters, contributions

    _, current_law = simulated(None)
    old_parameters, old_contributions = simulated(registry_reform)
    scale_parameters, scale_contributions = simulated(scale_reform)
    print("current law", current_law)
    print("old paths  ", old_contributions)
    print("scale paths", scale_contributions)
    assert old_parameters == {
        path: pytest.approx((value, value)) for path, value in new_values.items()
    }
    assert scale_parameters == old_parameters
    assert scale_contributions == old_contributions
    # The reform changes every one, so equal results are not both current law.
    assert all(old_contributions[name] != current_law[name] for name in variables)


class FakeParameter:
    """The simulation's value inside the reform's years, read at 1 January;
    current law (217.26) on any other date, as a 30 April sample of an
    edited annualised tree would not see a 1 January override."""

    def __init__(self, sim):
        self.sim = sim

    def __call__(self, instant):
        if instant.endswith("-01-01") and 2026 <= int(instant[:4]) <= 2029:
            return self.sim.health_parameter
        return 217.26


def uc_fakes(monkeypatch, calls, *, dated):
    """policyengine-uk's Scenario before (dated=False) and from 2.130
    (dated=True): there, a dict's dated keys reach a built simulation only
    through Scenario.apply; the bare modifier drops them."""

    class Scenario:
        def __init__(self, *, simulation_modifier, dated_reforms=None):
            self.simulation_modifier = simulation_modifier
            self.dated_reforms = dated_reforms

        @classmethod
        def from_reform(cls, reform):
            value = reform[compute.UC_HEALTH_ELEMENT_PARAMETER]["2026-01-01.2029-12-31"]

            def update(simulation):
                calls.append("parameter_update")
                simulation.health_parameter = value

            if not dated:
                return cls(simulation_modifier=update)
            scenario = cls(
                simulation_modifier=lambda simulation: calls.append("legacy_only"),
                dated_reforms=[reform],
            )

            def apply(simulation):
                calls.append("scenario_apply")
                update(simulation)

            scenario.apply = apply
            return scenario

    def uc_modifier(simulation):
        calls.append("uc_modifier")
        simulation.fixed_health_input = simulation.health_parameter * 12

    monkeypatch.setitem(
        sys.modules,
        "policyengine_uk.scenarios.uc_reform",
        SimpleNamespace(add_universal_credit_reform=uc_modifier),
    )
    monkeypatch.setitem(
        sys.modules,
        "policyengine_uk.utils.scenario",
        SimpleNamespace(Scenario=Scenario),
    )


def uc_sim(calls):
    sim = SimpleNamespace(health_parameter=217.26, fixed_health_input=217.26 * 12)
    sim.tax_benefit_system = SimpleNamespace(
        reset_parameter_caches=lambda: calls.append("reset"),
        parameters=SimpleNamespace(get_child=lambda path: FakeParameter(sim)),
    )
    return sim


@pytest.mark.parametrize("dated", [False, True])
def test_uc_health_scenario_updates_parameters_before_refreshing_fixed_inputs(
    monkeypatch, dated
):
    # 6.4.1 qualification: on policyengine-uk 2.130.1 the bare modifier left
    # the reversal inert in 2026-2029; Scenario.apply reaches the parameters.
    calls = []
    uc_fakes(monkeypatch, calls, dated=dated)
    sim = uc_sim(calls)
    reform = {compute.UC_HEALTH_ELEMENT_PARAMETER: {"2026-01-01.2029-12-31": 437.66}}
    compute.uc_health_scenario(reform).simulation_modifier(sim)
    first = "scenario_apply" if dated else "parameter_update"
    assert calls[0] == first and calls[-2:] == ["reset", "uc_modifier"]
    assert "legacy_only" not in calls
    assert sim.fixed_health_input == 437.66 * 12


def test_a_route_that_misses_the_parameters_is_refused(monkeypatch):
    calls = []
    uc_fakes(monkeypatch, calls, dated=True)
    sim = uc_sim(calls)
    reform = {compute.UC_HEALTH_ELEMENT_PARAMETER: {"2026-01-01.2029-12-31": 437.66}}
    # Simulate the old call on the new engine: only the bare modifier runs.
    Scenario = sys.modules["policyengine_uk.utils.scenario"].Scenario  # the fake
    broken = Scenario.from_reform(reform)
    broken.apply = lambda simulation: broken.simulation_modifier(simulation)
    monkeypatch.setattr(Scenario, "from_reform", classmethod(lambda cls, r: broken))
    with pytest.raises(RuntimeError, match="did not reach"):
        compute.uc_health_scenario(reform).simulation_modifier(sim)
    assert "uc_modifier" not in calls


@pytest.mark.skipif(
    os.environ.get("UK_REPLAY_ENGINE_TESTS") != "1",
    reason="set UK_REPLAY_ENGINE_TESTS=1 for the pinned synthetic-household integration check",
)
def test_uc_health_modifier_refresh_changes_awards_without_changing_cohorts():
    uk = pytest.importorskip("policyengine_uk")
    import numpy as np

    # Ten otherwise identical claimants; no population file is needed.
    situation = {"people": {}, "benunits": {}, "households": {}}
    for i in range(10):
        person = f"p{i}"
        situation["people"][person] = {
            "age": {"2026": 40},
            "uc_limited_capability_for_WRA": {str(y): True for y in range(2026, 2030)},
        }
        situation["benunits"][f"b{i}"] = {"members": [person]}
        situation["households"][f"h{i}"] = {"members": [person]}
    status = "uc_receives_new_claimant_health_element"
    supplied_status = (
        status in uk.Simulation(situation=situation).tax_benefit_system.variables
    )
    if supplied_status:
        # policyengine-uk 2.130 onwards: a household situation gets the
        # protected amount unless it says who is a new claimant.
        cohort = np.array([True] * 3 + [False] * 7)
        for i, flag in enumerate(cohort):
            situation["benunits"][f"b{i}"][status] = {
                str(y): bool(flag) for y in range(2026, 2030)
            }
    else:
        # Earlier engines assign the cohort by the modifier's pinned seed.
        cohort = np.random.default_rng(43).random(10) < 0.11
    reform = {compute.UC_HEALTH_ELEMENT_PARAMETER: {"2026-01-01.2029-12-31": 437.66}}
    certified = uk.Simulation(situation=situation)
    at_construction = uk.Simulation(situation=situation, reform=reform)
    fixed = uk.Simulation(
        situation=situation, scenario=compute.uc_health_scenario(reform)
    )
    baseline_awards = certified.calculate("uc_LCWRA_element", 2026)
    fixed_awards = fixed.calculate("uc_LCWRA_element", 2026)
    assert np.array_equal(fixed_awards != baseline_awards, cohort)
    if supplied_status:
        # 2.130 writes a dict reform onto the statutory timeline, so the
        # construction-time route now agrees with the refreshed scenario.
        assert np.array_equal(
            at_construction.calculate("uc_LCWRA_element", 2026), fixed_awards
        )
    else:
        # Before 2.130 the fixed inputs ignored a construction-time dict.
        assert np.array_equal(
            at_construction.calculate("uc_LCWRA_element", 2026), baseline_awards
        )
    assert (
        fixed.calculate("universal_credit", 2026).sum()
        > certified.calculate("universal_credit", 2026).sum()
    )


def test_artifact_rejects_different_worlds_and_mutated_dataset():
    b, r = simulation(), simulation()
    r["dataset_sha256_after"] = "c" * 64
    with pytest.raises(ValueError, match="hashes differ"):
        artifact(b, r)
    r = simulation()
    r["policyengine_bundle"]["certified_data_build_id"] = "different"
    with pytest.raises(ValueError, match="same certified release"):
        artifact(b, r)


def test_head_mappings_cannot_double_count_a_variable():
    m = measure()
    m["heads"].append(
        {"obr_head": "Another tax", "pe_variables": ["income_tax"], "channel": "tax"}
    )
    with pytest.raises(ValueError, match="multiple fiscal heads"):
        compute.variable_channels(m)
    m = measure()
    m["heads"][0]["pe_variables"] = ["income_tax", "income_tax"]
    with pytest.raises(ValueError, match="duplicate variables"):
        compute.variable_channels(m)


def test_stage_exact_inventory_oriented_heads_and_row_classification(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(compute, "ROOT", tmp_path)
    m = measure()
    a = artifact(simulation(900, 1000), simulation(1000, 1030))
    d = tmp_path / "artifacts"
    d.mkdir()
    payload = compute.canonical_bytes(a)
    (d / "measure.json").write_bytes(payload)
    m["source_rows"].append(
        {
            "source_row_id": "corporation",
            "fy": "2024-25",
            "metric": "revenue_change",
            "tax_head": "Corporation tax",
            "value_gbp": 4,
            "classification": "out_of_household_scope",
        }
    )
    registry = {"event": "test_event", "calendar_years": [2024], "measures": [m]}
    manifest = {
        "registry_sha256": "b" * 64,
        "certified_dataset_sha256": "a" * 64,
        "artifacts": {"artifacts/measure.json": hashlib.sha256(payload).hexdigest()},
    }
    rows, tally = stage.stage_event(
        registry, manifest, artifact_dir=d, registry_sha256="b" * 64
    )
    by_id = {row["source_row_id"]: row for row in rows}
    assert by_id["tax"]["pe_value"] == 100
    assert by_id["benefit"]["pe_value"] == -30
    assert by_id["corporation"]["pe_value"] is None
    assert by_id["corporation"]["computability"] == "out_of_household_scope"
    assert tally["source_rows"] == tally["staged_rows"] == 3
    assert tally["source_value_gbp"] == 74
    assert all("population_vintage" in row["axes"] for row in rows)
    second_rows, second_tally = stage.stage_event(
        registry, manifest, artifact_dir=d, registry_sha256="b" * 64
    )
    assert compute.canonical_bytes(rows) == compute.canonical_bytes(second_rows)
    assert tally == second_tally
    duplicate = copy.deepcopy(registry)
    row = copy.deepcopy(duplicate["measures"][0]["source_rows"][0])
    row["source_row_id"] = "duplicate_tax_head"
    duplicate["measures"][0]["source_rows"].append(row)
    with pytest.raises(ValueError, match="mapped to multiple source rows"):
        stage.stage_event(duplicate, manifest, artifact_dir=d, registry_sha256="b" * 64)
    incomplete = copy.deepcopy(manifest)
    incomplete.update({"measures": [m["measure_key"]], "years": [2024, 2025]})
    with pytest.raises(ValueError, match="missing requested"):
        stage.stage_event(
            registry, incomplete, artifact_dir=d, registry_sha256="b" * 64
        )
    explicit_duplicate = copy.deepcopy(registry)
    explicit_duplicate["measures"][0]["source_rows"][0]["pe_variables"] = [
        "income_tax",
        "income_tax",
    ]
    with pytest.raises(ValueError, match="mapping repeats"):
        stage.stage_event(
            explicit_duplicate, manifest, artifact_dir=d, registry_sha256="b" * 64
        )
    (d / "measure.json").write_text("{}")
    with pytest.raises(ValueError, match="bytes differ"):
        stage.stage_event(registry, manifest, artifact_dir=d, registry_sha256="b" * 64)


def test_injected_b1_identical_health_worlds_block_numerical_replay(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(compute, "ROOT", tmp_path)
    m = measure()
    m.update(
        measure_key="spring_statement_2025__uc_health_element_freeze_and_new_claimant_cut",
        commences_fy="2026-27",
        pe_baseline_modifier={compute.UC_HEALTH_ELEMENT_PARAMETER: {"2026": 437.66}},
    )
    for source in m["source_rows"]:
        source["fy"] = "2026-27"
    world = ab.worlds_for(m, {m["measure_key"]: m}, years=[2026])
    # Inject B1's observable defect: the dict changed, but fixed health inputs
    # make every fiscal aggregate identical in the two constructed worlds.
    a = compute.build_artifact(
        measure=m,
        world=world,
        year=2026,
        baseline=simulation(),
        reform=simulation(),
        certified=simulation(),
        registry_sha256="b" * 64,
        event="test_event",
    )
    payload = compute.canonical_bytes(a)
    (tmp_path / "health.json").write_bytes(payload)
    manifest = {
        "registry_sha256": "b" * 64,
        "certified_dataset_sha256": "a" * 64,
        "artifacts": {"health.json": hashlib.sha256(payload).hexdigest()},
    }
    registry = {"event": "test_event", "calendar_years": [2026], "measures": [m]}
    rows, tally = stage.stage_event(
        registry, manifest, artifact_dir=tmp_path, registry_sha256="b" * 64
    )
    assert {row["status"] for row in rows} == {"inert_construction"}
    assert all(row["pe_value"] is None for row in rows)
    assert tally["full_event_complete"] is False
    assert tally["inert_measure_years"] == [
        {"measure_key": m["measure_key"], "year": 2026}
    ]


def test_explicit_delayed_january_activation_keeps_timing_gap(tmp_path, monkeypatch):
    monkeypatch.setattr(compute, "ROOT", tmp_path)
    m = measure()
    m["pe_baseline_modifier"] = {"gov.tax.rate": {"2024-10-30": 0.2}}
    m["annual_activation_fy"] = "2025-26"
    a = artifact(simulation(), simulation())
    payload = compute.canonical_bytes(a)
    (tmp_path / "timing.json").write_bytes(payload)
    manifest = {
        "registry_sha256": "b" * 64,
        "certified_dataset_sha256": "a" * 64,
        "artifacts": {"timing.json": hashlib.sha256(payload).hexdigest()},
    }
    rows, tally = stage.stage_event(
        {"event": "test_event", "calendar_years": [2024], "measures": [m]},
        manifest,
        artifact_dir=tmp_path,
        registry_sha256="b" * 64,
    )
    assert {row["status"] for row in rows} == {"not_computed"}
    assert tally["full_event_complete"] is True
    assert "inert_measure_years" not in tally


def test_injected_original_aa_april_start_blocks_numerical_replay(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(compute, "ROOT", tmp_path)
    m = measure()
    m.update(
        measure_key="spring_budget_2023__pension_annual_allowance_package",
        commences_fy="2023-24",
        pe_baseline_modifier={
            "gov.hmrc.income_tax.allowances.annual_allowance.default": {
                "2023-04-06": 40000
            }
        },
    )
    for source in m["source_rows"]:
        source["fy"] = "2023-24"
    world = ab.worlds_for(m, {m["measure_key"]: m}, years=[2023])
    a = compute.build_artifact(
        measure=m,
        world=world,
        year=2023,
        baseline=simulation(),
        reform=simulation(),
        certified=simulation(),
        registry_sha256="b" * 64,
        event="test_event",
    )
    payload = compute.canonical_bytes(a)
    (tmp_path / "aa.json").write_bytes(payload)
    rows, tally = stage.stage_event(
        {"event": "test_event", "calendar_years": [2023], "measures": [m]},
        {
            "registry_sha256": "b" * 64,
            "certified_dataset_sha256": "a" * 64,
            "artifacts": {"aa.json": hashlib.sha256(payload).hexdigest()},
        },
        artifact_dir=tmp_path,
        registry_sha256="b" * 64,
    )
    assert {row["status"] for row in rows} == {"inert_construction"}
    assert all(row["pe_value"] is None for row in rows)
    assert tally["full_event_complete"] is False
    assert tally["inert_measure_years"] == [
        {"measure_key": m["measure_key"], "year": 2023}
    ]


def test_no_digest_no_simulation(tmp_path, monkeypatch):
    m = measure()
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps({"event": "test_event", "calendar_years": [2024], "measures": [m]})
    )
    monkeypatch.setattr(
        compute.registry_builder, "validate_registry", lambda registry: None
    )
    monkeypatch.setattr(
        compute,
        "preflight",
        lambda *args: (_ for _ in ()).throw(RuntimeError("missing digest")),
    )
    called = []
    monkeypatch.setattr(compute, "run_sim", lambda *args: called.append(args))
    with pytest.raises(RuntimeError, match="missing digest"):
        compute.main(["--event", "test_event", "--registry", str(registry)])
    assert not called


@pytest.mark.parametrize(
    ("classification", "head", "scope_reason"),
    [
        ("partial", "Scottish BGA", None),
        ("not_expressible", "Corporation tax", None),
        (
            "partial",
            "Scottish BGA",
            "A devolved block-grant adjustment is outside household scope.",
        ),
    ],
)
def test_outside_heads_keep_source_reason_within_mixed_packages(
    classification, head, scope_reason, tmp_path, monkeypatch
):
    monkeypatch.setattr(compute, "ROOT", tmp_path)
    m = measure()
    m["computability"] = classification
    m["pe_gap"] = "The household package is missing an unported leg."
    source_reason = f"{head} is outside the household fiscal-head model."
    m["source_rows"].append(
        {
            "source_row_id": "outside",
            "fy": "2024-25",
            "metric": "exchequer_impact"
            if head == "Scottish BGA"
            else "revenue_change",
            "tax_head": head,
            "value_gbp": 4,
            "classification": "out_of_household_scope",
            "classification_reason": source_reason,
            "scope_reason": scope_reason,
            "pe_gap": "A generic package gap must not mask source-head scope.",
        }
    )
    manifest = None
    if classification == "partial":
        payload = compute.canonical_bytes(
            artifact(simulation(900, 1000), simulation(1000, 1030))
        )
        (tmp_path / "measure.json").write_bytes(payload)
        manifest = {
            "registry_sha256": "b" * 64,
            "certified_dataset_sha256": "a" * 64,
            "artifacts": {"measure.json": hashlib.sha256(payload).hexdigest()},
        }
    rows, tally = stage.stage_event(
        {"event": "test_event", "calendar_years": [2024], "measures": [m]},
        manifest,
        artifact_dir=tmp_path,
        registry_sha256="b" * 64,
    )
    by_id = {row["source_row_id"]: row for row in rows}
    assert by_id["outside"]["reason"] == (scope_reason or source_reason)
    assert by_id["outside"]["pe_value"] is None
    assert by_id["outside"]["computability"] == "out_of_household_scope"
    if classification == "partial":
        assert by_id["tax"]["pe_value"] == 100
        assert by_id["benefit"]["pe_value"] == -30
    else:
        assert by_id["tax"]["reason"] == m["pe_gap"]
    assert tally["source_rows"] == tally["staged_rows"] == 3
    assert tally["source_value_gbp"] == 74


def test_staging_rejects_duplicate_source_rows_without_artifacts(tmp_path):
    m = measure()
    m["source_rows"].append(copy.deepcopy(m["source_rows"][0]))
    with pytest.raises(ValueError, match="more than once"):
        stage.stage_event(
            {"calendar_years": [2024], "measures": [m]},
            None,
            artifact_dir=tmp_path,
            registry_sha256="b" * 64,
        )


def test_staging_preserves_fractional_source_gbp_beside_large_values(tmp_path):
    m = measure()
    m["source_rows"] = [
        {
            "source_row_id": str(i),
            "fy": "2024-25",
            "metric": "revenue_change",
            "tax_head": "Income tax",
            "value_gbp": float(value),
            "value_gbp_decimal": value,
        }
        for i, value in enumerate(["1000000000000000000000000000000", "0.1", "0.2"])
    ]
    rows, tally = stage.stage_event(
        {"calendar_years": [2024], "measures": [m]},
        None,
        artifact_dir=tmp_path,
        registry_sha256="b" * 64,
    )
    assert tally["source_value_gbp_decimal"] == "1000000000000000000000000000000.3"
    assert tally["source_value_gbp_decimal"] == tally["staged_value_gbp_decimal"]
    assert [row["external_value_gbp_decimal"] for row in rows] == [
        "1000000000000000000000000000000",
        "0.1",
        "0.2",
    ]


def test_changed_registry_refused_before_preflight(tmp_path, monkeypatch):
    m = measure()
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"calendar_years": [2024], "measures": [m]}))
    monkeypatch.setattr(
        compute.registry_builder,
        "validate_registry",
        lambda document: registry.write_text("{}"),
    )
    called = []
    monkeypatch.setattr(compute, "preflight", lambda *args: called.append("preflight"))
    with pytest.raises(ValueError, match="registry bytes changed"):
        compute.main(["--event", "test_event", "--registry", str(registry)])
    assert not called


def test_compute_reuses_baselines_and_reruns_produce_identical_bytes(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(compute, "ROOT", tmp_path)
    first = measure()
    second = copy.deepcopy(first)
    second["measure_key"] = "test_event__second_measure"
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps({"calendar_years": [2024, 2025], "measures": [first, second]})
    )
    monkeypatch.setattr(
        compute.registry_builder, "validate_registry", lambda registry: None
    )
    monkeypatch.setattr(
        compute.worlds, "engine_resolver", lambda: lambda path, date: None
    )
    monkeypatch.setattr(
        compute,
        "preflight",
        lambda *args: {
            "sha256": "a" * 64,
            "release_bundle": {"certified_data_build_id": "certified-test"},
        },
    )
    calls = []

    def fake_run(year, variables, reform, pre):
        calls.append((year, variables, reform))
        result = simulation(900, 1000) if reform else simulation(1000, 1030)
        result["performance"]["wall_seconds"] = len(calls)
        return result

    monkeypatch.setattr(compute, "run_sim", fake_run)
    output = tmp_path / "results"
    args = [
        "--event",
        "test_event",
        "--registry",
        str(registry),
        "--output-dir",
        str(output),
    ]
    assert compute.main(args) == 0
    assert len(calls) == 6
    assert sum(reform is None for _, _, reform in calls) == 2
    numerical = {
        path.name: path.read_bytes()
        for path in output.glob("*.json")
        if path.name != "RUN_LOG.json"
    }
    assert compute.main(args) == 0
    assert len(calls) == 12
    assert numerical == {name: (output / name).read_bytes() for name in numerical}
    assert compute.main(args + ["--resume"]) == 0
    assert len(calls) == 12
    assert numerical == {name: (output / name).read_bytes() for name in numerical}
    (output / "RUN_MANIFEST.json").unlink()
    assert compute.main(args + ["--resume"]) == 0
    assert len(calls) == 12
    assert numerical == {name: (output / name).read_bytes() for name in numerical}
    assert (
        compute.main(args + ["--measures", first["measure_key"], "--years", "2024"])
        == 0
    )
    assert len(calls) == 14
    manifest = json.loads((output / "RUN_MANIFEST.json").read_bytes())
    assert len(manifest["artifacts"]) == len(manifest["artifact_grid"]) == 4
    assert len(manifest["requested_grid"]) == 1
    assert manifest["full_event_complete"] is True
    assert (
        numerical[f"{first['measure_key']}_2024.json"]
        == (output / f"{first['measure_key']}_2024.json").read_bytes()
    )
    (output / f"{first['measure_key']}_2024.json").write_text("{}")
    with pytest.raises(ValueError, match="retained artifact bytes"):
        compute.main(args + ["--resume"])
    assert len(calls) == 14


def test_cli_event_identity_checked_before_preflight(tmp_path, monkeypatch):
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"event_slug": "another_event"}))
    monkeypatch.setattr(
        compute,
        "preflight",
        lambda *args: (_ for _ in ()).throw(AssertionError("preflight must not run")),
    )
    with pytest.raises(ValueError, match="event identity"):
        compute.main(["--event", "test_event", "--registry", str(path)])
    with pytest.raises(ValueError, match="event identity"):
        stage.main(["--event", "test_event", "--registry", str(path)])


def test_focused_default_rerun_guard_precedes_preflight(tmp_path, monkeypatch):
    monkeypatch.setattr(compute, "ROOT", tmp_path)
    registry, output = compute.event_paths("test_event")
    registry.parent.mkdir(parents=True)
    registry.write_text(json.dumps({"calendar_years": [2024], "measures": [measure()]}))
    output.mkdir(parents=True)
    (output / "RUN_MANIFEST.json").write_text("{}")
    monkeypatch.setattr(
        compute.registry_builder, "validate_registry", lambda document: None
    )
    monkeypatch.setattr(
        compute,
        "preflight",
        lambda *args: (_ for _ in ()).throw(AssertionError("preflight reached")),
    )
    args = ["--event", "test_event", "--measures", measure()["measure_key"]]
    with pytest.raises(ValueError, match="focused reruns"):
        compute.main(args)
    with pytest.raises(AssertionError, match="preflight reached"):
        compute.main(args + ["--resume"])
    with pytest.raises(AssertionError, match="preflight reached"):
        compute.main(args + ["--output-dir", str(tmp_path / "alternative")])


def test_interrupted_compute_resumes_only_receipted_artifacts(tmp_path, monkeypatch):
    monkeypatch.setattr(compute, "ROOT", tmp_path)
    first = measure()
    second = copy.deepcopy(first)
    second["measure_key"] = "test_event__second_measure"
    registry = tmp_path / "registry.json"
    registry.write_text(
        json.dumps({"calendar_years": [2024], "measures": [first, second]})
    )
    monkeypatch.setattr(
        compute.registry_builder, "validate_registry", lambda document: None
    )
    monkeypatch.setattr(
        compute.worlds, "engine_resolver", lambda: lambda path, date: None
    )
    monkeypatch.setattr(
        compute,
        "preflight",
        lambda *args: {
            "sha256": "a" * 64,
            "release_bundle": {"certified_data_build_id": "certified-test"},
        },
    )
    calls = []

    def interrupted(year, variables, reform, pre):
        calls.append(reform)
        if len(calls) == 3:
            raise KeyboardInterrupt
        return simulation(900, 1000) if reform else simulation(1000, 1030)

    monkeypatch.setattr(compute, "run_sim", interrupted)
    output = tmp_path / "results"
    args = [
        "--event",
        "test_event",
        "--registry",
        str(registry),
        "--output-dir",
        str(output),
    ]
    with pytest.raises(KeyboardInterrupt):
        compute.main(args)
    assert not (output / "RUN_MANIFEST.json").exists()
    receipt = json.loads((output / "RUN_PROGRESS_2024.json").read_bytes())
    assert len(receipt["artifacts"]) == 1
    first_path = output / f"{first['measure_key']}_2024.json"
    first_bytes = first_path.read_bytes()
    unreceipted = output / f"{second['measure_key']}_2024.json"
    unreceipted.write_bytes(b"uncommitted interrupted output")
    calls.clear()

    def resumed(year, variables, reform, pre):
        calls.append(reform)
        return simulation(900, 1000) if reform else simulation(1000, 1030)

    monkeypatch.setattr(compute, "run_sim", resumed)
    assert compute.main(args + ["--resume"]) == 0
    assert len(calls) == 2  # One new baseline and the unfinished alternate only.
    assert first_path.read_bytes() == first_bytes
    assert json.loads(unreceipted.read_bytes())["measure_key"] == second["measure_key"]
    manifest = json.loads((output / "RUN_MANIFEST.json").read_bytes())
    assert manifest["full_event_complete"] is True
    assert len(manifest["artifact_grid"]) == 2


def test_supported_years_require_documented_event_window():
    assert compute.validate_years([2025, 2024], {"calendar_years": [2024, 2025]}) == [
        2024,
        2025,
    ]
    with pytest.raises(ValueError, match="outside"):
        compute.validate_years([2025], {"calendar_years": [2024]})
    with pytest.raises(ValueError, match="record"):
        compute.validate_years([2024], {})
    for unsupported in (2022, 2031):
        with pytest.raises(ValueError, match="2023 through 2030"):
            compute.validate_years([unsupported], {"calendar_years": [unsupported]})
