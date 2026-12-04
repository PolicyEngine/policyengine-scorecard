"""Tax Foundation's December 2026 CTC-expansion scores (tax-foundation-scores
lane): the committed extract is the adapter's output from the pinned page,
the PolicyEngine reforms encode the page's Table 4, and every staged
counterpart resolves to exactly one claim."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from scorecard_db import ingest_tax_foundation as tf
from scorecard_db.ingest_campaign import STAGED_US_20261204, _normalize
from scorecard_db.models import Metric

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "sources" / "tax-foundation-ctc-expansion"
EXTRACT = REPO / "data" / "externals" / "tax-foundation-ctc-expansion.json"
STAGED = STAGED_US_20261204 / "tf_ctc_expansion.jsonl"
RUN_LOG = REPO / "pipeline" / "campaign_us" / "runs" / "tf_ctc_expansion__us-6.2.1.json"
CTC = "gov.irs.credits.ctc"


def _load(name, path):
    # unique module names: several lanes ship an adapter.py
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def adapter():
    return _load("tf_ctc_expansion_adapter", SRC / "adapter.py")


@pytest.fixture(scope="module")
def page(adapter):
    return adapter.RAW.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def spec(adapter, page):
    return adapter.parse_spec(page)


@pytest.fixture(scope="module")
def campaign():
    sys.path.insert(0, str(REPO / "pipeline" / "campaign_us"))
    return _load(
        "tf_ctc_expansion_campaign",
        REPO / "pipeline" / "campaign_us" / "tf_ctc_expansion.py",
    )


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def test_raw_file_matches_its_recorded_hash():
    recorded = json.loads((SRC / "source.json").read_text())["raw_sha256"]
    for name, digest in recorded.items():
        assert hashlib.sha256((SRC / "raw" / name).read_bytes()).hexdigest() == digest


def test_committed_extract_is_the_adapters_output(adapter, page):
    rows = adapter.parse_page(page)
    assert rows == json.loads(EXTRACT.read_text())
    totals = {
        r["reform_hint"]: r["value"]
        for r in rows
        if r["conditions"].get("window") == "2027-2036"
    }
    assert list(totals.values()) == [-553.2, -706.6, -205.5, -14.8, -22.7, -42.7]
    bottom = [
        r["value"] for r in rows if r["conditions"].get("income_group") == "0%-20%"
    ]
    assert bottom == [3.0, 4.2, 1.6, 0.2, 0.2, 0.4]
    bounds = [r for r in rows if r["status"] == "suppressed"]
    assert len(bounds) == 21
    assert all(r["value"] is None for r in bounds)
    assert {r["value_verbatim"] for r in bounds} == {"<+0.05%", "<-0.05%"}
    assert {r["publication"]["vintage"] for r in rows} == {
        "Tax Foundation General Equilibrium Model, Dec. 2026"
    }


def test_the_adapter_fails_loudly_on_a_changed_cell(adapter, page):
    with pytest.raises(ValueError, match="QC failed"):
        adapter.parse_page(page.replace(">-553.2<", ">-563.2<"))
    with pytest.raises(ValueError, match="QC failed"):
        adapter.parse_page(page.replace(">3.00%<", ">3.10%<"))


def test_the_option_labels_agree_everywhere(adapter, campaign):
    assert tuple(campaign.OPTIONS.values()) == adapter.OPTIONS
    assert tuple(tf.CTC_EXPANSION_REFORMS) == adapter.OPTIONS


def test_the_reforms_encode_table_4(campaign, spec):
    arpa, indexed, law = spec["arpa"], spec["arpa_indexed"], spec["current_law"]
    assert campaign.ARPA[f"{CTC}.amount.arpa[0].amount"] == (
        arpa["base_2027"] + arpa["bonus_2027"]
    )
    assert campaign.ARPA[f"{CTC}.amount.arpa[1].amount"] == arpa["base_2027"]
    assert campaign.ARPA[f"{CTC}.refundable.fully_refundable"] is True
    assert arpa["itin_allowed"] and indexed["itin_allowed"]
    assert campaign.ARPA[f"{CTC}.child_ssn_requirement_applies"] is False
    assert campaign.ARPA[f"{CTC}.adult_ssn_requirement_applies"] is False
    assert not law["itin_allowed"]
    assert (campaign.ARPA_BASE, campaign.ARPA_BONUS) == (
        arpa["base_2036"],
        arpa["bonus_2036"],
    )  # not indexed
    assert campaign.ARPA_THRESHOLD_SINGLE == arpa["thresholds_2027"][0][0]
    assert arpa["thresholds_2027"][1] == law["thresholds_2027"][0]
    assert campaign.INDEXED_BASE_2036 == indexed["base_2036"]
    rules = spec["indexing"]
    assert campaign.AMOUNT_ROUNDING == rules["amount_rounding"]
    assert campaign.THRESHOLD_ROUNDING == rules["threshold_rounding"]
    assert campaign.HOH_MULTIPLE == rules["head_of_household_multiple"]
    assert campaign.JOINT_MULTIPLE == rules["joint_multiple"]
    reference = campaign.CURRENT_LAW
    assert reference[2027][f"{CTC}.amount.base[0].amount"] == law["base_2027"]
    assert reference[2036][f"{CTC}.amount.base[0].amount"] == law["base_2036"]
    assert (
        reference[2027][f"{CTC}.refundable.individual_max"]
        == (law["refundable_cap_2027"])
    )
    assert (
        reference[2027][f"{CTC}.refundable.phase_in.threshold"]
        == (law["earnings_threshold"])
    )
    assert reference[2027][f"{CTC}.refundable.phase_in.rate"] == law["phase_in_rate"]
    assert (
        reference[2027][f"{CTC}.phase_out.threshold.SINGLE"],
        reference[2027][f"{CTC}.phase_out.threshold.JOINT"],
    ) == law["thresholds_2027"][0]
    assert spec["cap_removed_refundable_max_2027"] == law["base_2027"]


def test_the_indexed_schedule_reaches_table_4s_2036_values(campaign, spec):
    if not RUN_LOG.exists():
        pytest.skip("run log not written yet")
    uprating = {
        int(y): v for y, v in json.loads(RUN_LOG.read_text())["uprating"].items()
    }
    indexed = spec["arpa_indexed"]
    sched = campaign.indexed_schedule(uprating, campaign.INDEXED_BASE_2036)
    last = sched[2036]
    assert (last["base"], last["bonus"]) == (
        indexed["base_2036"],
        indexed["bonus_2036"],
    )
    assert (last["SINGLE"], last["JOINT"]) == indexed["thresholds_2036"][0]
    assert last["HEAD_OF_HOUSEHOLD"] == 1.5 * last["SINGLE"]
    first = sched[2027]
    assert (first["base"], first["bonus"], first["SINGLE"]) == (3000, 600, 75000)
    bases = [sched[y]["base"] for y in sorted(sched)]
    assert bases == sorted(bases)
    # the engine's own path misses the base by one rounding step
    engine = campaign.indexed_schedule(uprating, None)[2036]
    assert engine["base"] == indexed["base_2036"] - 10
    assert (engine["bonus"], engine["SINGLE"]) == (
        indexed["bonus_2036"],
        indexed["thresholds_2036"][0][0],
    )


def test_the_round_half_up_rule(campaign):
    assert campaign.round_half_up(3585, 10) == 3590
    assert campaign.round_half_up(3584.9, 10) == 3580
    assert campaign.round_half_up(87_500, 5000) == 90_000


def test_claims_staged_beside_the_harvest():
    scores = [
        s
        for s in tf.stage_scores()
        if s.publication.get("date_published") == "2026-12-04"
    ]
    assert len(scores) == tf.CTC_EXPANSION_CLAIMS == 102
    policies = {s.reform.reform["policy"] for s in scores}
    assert policies == set(tf.CTC_EXPANSION_REFORMS.values())
    revenue = [s for s in scores if s.metric == Metric.REVENUE_CHANGE]
    assert len(revenue) == 66
    assert all(s.value < 0 for s in revenue)
    totals = [s for s in revenue if s.period_start is not None]
    assert {(s.period_start, s.period_end) for s in totals} == {(2027, 2036)}
    assert {s.conditions.get("window_kind") for s in totals} == {"total"}
    dist = [s for s in scores if s.metric == Metric.PCT_CHANGE_AFTER_TAX_INCOME]
    assert len(dist) == 36
    assert sum(s.status == "suppressed" for s in dist) == 21
    assert {s.conditions["income_axis"] for s in dist} == {"market_income_percentile"}


def test_the_tf_normalizer():
    label = next(iter(tf.CTC_EXPANSION_REFORMS))
    cond, policy = _normalize(
        "tf",
        {"conditions": {"geography": "US", "scoring": "conventional", "option": label}},
    )
    assert cond == {"geography": "US", "scoring": "conventional"}
    assert policy == "ctc_arpa_2027_under17_not_indexed"
    with pytest.raises(ValueError, match="unknown option"):
        _normalize("tf", {"conditions": {"option": "Expand the CTC"}})


def test_every_counterpart_resolves_to_one_claim():
    if not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    scores = tf.stage_scores()
    index = {}
    for s in scores:
        key = (
            s.metric.value,
            s.period,
            json.dumps(s.conditions, sort_keys=True),
            s.reform.reform["policy"],
        )
        index.setdefault(key, []).append(s)
    rows = _rows(STAGED)
    assert len(rows) == 102
    seen = set()
    for row in rows:
        match = row["external_claim_match"]
        cond, policy = _normalize("tf", match)
        key = (
            match["metric"],
            match["period"],
            json.dumps(cond, sort_keys=True),
            policy,
        )
        assert len(index.get(key, [])) == 1, key
        claim = index[key][0]
        assert claim.claim_id() not in seen
        seen.add(claim.claim_id())
        assert row["status"] == "constructed"
        assert row["run_id"] == "campaign-20261204-tf-ctc-expansion"
        assert (row["engine_version"], row["data_bundle"]) == (
            "2.2.1",
            "populace-us-2024-spm-20260915",
        )
        assert row["annotations"] and all(row["annotations"])
        assert "gov.irs.credits.ctc." in row["pe_construction"]
        if claim.metric == Metric.REVENUE_CHANGE:
            assert row["pe_value"] < 0  # each option is a credit expansion
        if claim.status == "suppressed":
            assert any(
                a.startswith("Tax Foundation prints") for a in row["annotations"]
            )


def test_window_totals_add_up_the_years():
    if not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    years, totals = {}, {}
    for row in _rows(STAGED):
        m = row["external_claim_match"]
        if m["metric"] != "revenue_change":
            continue
        option = m["conditions"]["option"]
        if m["conditions"].get("window_kind") == "total":
            totals[option] = row["pe_value"]
        else:
            years.setdefault(option, []).append(row["pe_value"])
    assert set(totals) == set(years) == set(tf.CTC_EXPANSION_REFORMS)
    for option, values in years.items():
        assert len(values) == 10
        # each year is rounded to the dollar; the total rounds their sum
        assert abs(sum(values) - totals[option]) <= 5


def test_every_annotation_has_a_basis_and_a_home(campaign):
    spec = json.loads((SRC / "annotations.json").read_text())
    ids = [a["id"] for a in spec["annotations"]]
    assert len(ids) == len(set(ids))
    for a in spec["annotations"]:
        assert a["basis"]
        assert a["options"] == "all" or set(a["options"]) <= set(campaign.OPTIONS)
        assert set(a["metrics"]) <= {"revenue_change", "pct_change_after_tax_income"}
