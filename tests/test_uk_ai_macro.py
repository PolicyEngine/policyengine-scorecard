import importlib.util
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "compare_uk_ai_macro",
    Path(__file__).resolve().parent.parent / "pipeline" / "compare_uk_ai_macro.py",
)
mod = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mod)


def rows():
    return {r["id"]: r for r in mod.build()["rows"]}


def test_committed_files_are_current():
    assert mod.main(["--check"]) == 0


def test_every_claim_is_kept_with_a_locator():
    r = rows()
    assert len(r) == 10
    assert all(x["locator"] and x["url"] and x["basis"] for x in r.values())


def test_imposed_agreement_is_never_comparable():
    r = rows()["obr_displacement_gdp"]
    assert r["imposed"] and r["status"] == "concept_mismatch"
    assert abs(r["delta"]) < 0.05


def test_only_year_5_policy_claims_have_a_model_run():
    policy = {
        k: x for k, x in rows().items() if x["metric"] == "policy_effect_on_gdp_level"
    }
    assert len(policy) == 4
    for claim, x in policy.items():
        solved = claim.endswith("_y5")
        assert (x["pe_value"] is not None) == solved
        assert x["status"] == ("concept_mismatch" if solved else "not_computed")


def test_no_row_claims_full_comparability():
    assert not [x for x in rows().values() if x["status"] == "comparable"]
