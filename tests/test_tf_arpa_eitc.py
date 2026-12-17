"""Tax Foundation's December 2026 childless-EITC scores (tax-foundation-scores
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
from scorecard_db.ingest_campaign import STAGED_US_20261215, _normalize
from scorecard_db.models import Metric

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "sources" / "tax-foundation-arpa-eitc"
EXTRACT = REPO / "data" / "externals" / "tax-foundation-arpa-eitc.json"
STAGED = STAGED_US_20261215 / "tf_arpa_eitc.jsonl"
RUN_LOG = REPO / "pipeline" / "campaign_us" / "runs" / "tf_arpa_eitc__us-6.2.1.json"
EITC = "gov.irs.credits.eitc"


def _load(name, path):
    # unique module names: several lanes ship an adapter.py
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def adapter():
    return _load("tf_arpa_eitc_adapter", SRC / "adapter.py")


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
        "tf_arpa_eitc_campaign",
        REPO / "pipeline" / "campaign_us" / "tf_arpa_eitc.py",
    )


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def test_raw_file_matches_its_recorded_hash():
    recorded = json.loads((SRC / "source.json").read_text())["raw_sha256"]
    assert recorded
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
    assert list(totals.values()) == [-80.1, -143.2]
    years = [
        r["value"]
        for r in rows
        if r["proposed_metric"] == "revenue_change"
        and "window" not in r["conditions"]
        and r["reform_hint"] == adapter.OPTIONS[0]
    ]
    assert years == [-7.3, -7.6, -7.7, -7.8, -7.8, -8.0, -8.3, -8.5, -8.5, -8.6]
    bottom = [
        r["value"] for r in rows if r["conditions"].get("income_group") == "0%-20%"
    ]
    assert bottom == [1.0, 1.5]
    bounds = [r for r in rows if r["status"] == "suppressed"]
    assert len(bounds) == 8
    assert all(r["value"] is None for r in bounds)
    assert {r["value_verbatim"] for r in bounds} == {"Less than +0.05%"}
    assert {r["publication"]["vintage"] for r in rows} == {
        "Tax Foundation General Equilibrium Model, December 2026"
    }
    assert {r["conditions"]["scoring"] for r in rows} == {"conventional"}


def test_the_adapter_fails_loudly_on_a_changed_cell(adapter, page):
    with pytest.raises(ValueError, match="QC failed"):
        adapter.parse_page(page.replace(">-80.1<", ">-81.1<"))
    with pytest.raises(ValueError, match="QC failed"):
        adapter.parse_page(page.replace(">1.0%<", ">1.00%<"))
    with pytest.raises(ValueError, match="QC failed"):
        adapter.parse_page(page.replace(">Less than +0.05%<", ">Less than 0.05%<", 1))


def test_the_adapter_rejects_an_extra_cell_or_a_negative_bound(adapter, page):
    # an extra cell after option 2's bottom quintile must not shift the rest
    cell = '<td class="column-2">1.5%</td>'
    assert page.count(cell) == 1
    with pytest.raises(ValueError, match="QC failed: Table 3 row"):
        adapter.parse_page(page.replace(cell, cell + "<td>0.4%</td>"))
    # only the positive bound is accepted
    with pytest.raises(ValueError, match="QC failed: distribution cell"):
        adapter.parse_page(page.replace(">Less than +0.05%<", ">Less than -0.05%<", 1))


def test_the_option_labels_agree_everywhere(adapter, campaign):
    assert tuple(campaign.OPTIONS.values()) == adapter.OPTIONS
    assert tuple(tf.EITC_EXPANSION_REFORMS) == adapter.OPTIONS
    assert set(tf.OPTION_REFORMS) == set(tf.CTC_EXPANSION_REFORMS) | set(
        tf.EITC_EXPANSION_REFORMS
    )


def test_the_campaign_constants_are_table_4(campaign, spec):
    columns = {"arpa_nominal": "arpa", "arpa_indexed": "arpa_indexed"}
    for option, column in columns.items():
        table = spec[column]
        for year, constants in (
            (2027, campaign.TABLE_4_2027),
            (2036, campaign.TABLE_4_2036),
        ):
            single, joint = table[f"thresholds_{year}"]
            assert constants[option] == {
                "earned_income_amount": table[f"earned_income_amount_{year}"],
                "max": table[f"max_{year}"],
                "single": single,
                "joint": joint,
            }
        assert table["phase_in_rate"] == table["phase_out_rate"] == campaign.RATE
        assert table["earnings_threshold"] == 1
        assert table["effective"] == "2027-01-01"
    law = spec["current_law"]
    for year in (2027, 2036):
        single, joint = law[f"thresholds_{year}"]
        assert campaign.TF_CURRENT_LAW[year] == {
            "max": law[f"max_{year}"],
            "earned_income_amount": law[f"earned_income_amount_{year}"],
            "single": single,
            "joint": joint,
        }
    page_2026 = spec["current_law_2026"]
    assert campaign.PAGE_2026 == {
        campaign.MAX: page_2026["max"],
        campaign.PHASE_IN: page_2026["phase_in_rate"],
        campaign.PHASE_OUT_START: page_2026["thresholds"][0],
        campaign.PHASE_OUT: page_2026["phase_out_rate"],
    }
    assert campaign.PAGE_2026_JOINT == page_2026["thresholds"][1]
    assert spec["prose_2027_max"] == (1502, 1883)
    assert spec["prose_rates"] == (law["phase_in_rate"], campaign.RATE)
    assert spec["indexing"]["first_indexed_year"] == 2028


def test_the_maximum_rule_reproduces_table_4(campaign, spec):
    # Every Table 4 maximum is the phase-in rate times the earnings at which
    # it is reached, to the dollar: the rule the schedule applies.
    for column in ("arpa", "arpa_indexed", "current_law"):
        table = spec[column]
        for year in (2027, 2036):
            assert table[f"max_{year}"] == campaign.round_half_up(
                table["phase_in_rate"] * table[f"earned_income_amount_{year}"], 1
            )
    # Both options and current law put the joint threshold the same
    # distance above the single one.
    for year in (2027, 2036):
        gaps = {
            spec[c][f"thresholds_{year}"][1] - spec[c][f"thresholds_{year}"][0]
            for c in ("arpa", "arpa_indexed", "current_law")
        }
        assert len(gaps) == 1


def test_the_reforms_change_only_the_childless_parameters(campaign):
    flat = {y: 100.0 for y in campaign.YEARS}  # no inflation: 2027 held
    for option in campaign.OPTIONS:
        sched = campaign.schedule(flat, option)
        reform = campaign.reform_from_schedule(option, sched)
        assert set(reform) == {
            campaign.MAX,
            campaign.PHASE_IN,
            campaign.PHASE_OUT_START,
            campaign.JOINT_BONUS,
            campaign.PHASE_OUT,
        }
        assert all("[0]" in path for path in reform)
        start = "2027-01-01.2027-12-31"
        t = campaign.TABLE_4_2027[option]
        assert reform[campaign.MAX][start] == t["max"]
        assert reform[campaign.PHASE_OUT_START][start] == t["single"]
        assert reform[campaign.JOINT_BONUS][start] == t["joint"] - t["single"] == 7460
        assert reform[campaign.PHASE_IN] == {"2027-01-01.2100-12-31": 0.153}
        assert reform[campaign.PHASE_OUT] == {"2027-01-01.2100-12-31": 0.153}
        assert list(reform[campaign.MAX])[-1] == "2036-01-01.2100-12-31"
        ages = campaign.reform_from_schedule(f"{option}{campaign.AGE_SUFFIX}", sched)
        assert set(ages) - set(reform) == {
            campaign.AGE_MIN,
            campaign.AGE_MIN_STUDENT,
            campaign.AGE_MAX,
        }
        assert ages[campaign.AGE_MIN] == {"2027-01-01.2100-12-31": 19}
        assert ages[campaign.AGE_MIN_STUDENT] == {"2027-01-01.2100-12-31": 24}
        assert ages[campaign.AGE_MAX] == {
            "2027-01-01.2100-12-31": campaign.NO_UPPER_AGE
        }
    with pytest.raises(ValueError, match="unknown option"):
        campaign.reform_from_schedule("arpa", sched)


def test_the_round_half_up_rule(campaign):
    assert campaign.round_half_up(11_705, 10) == 11_710
    assert campaign.round_half_up(11_704.9, 10) == 11_700
    assert campaign.round_half_up(1_502.46, 1) == 1_502
    assert campaign.round_half_up(1_800.81, 1) == 1_801


def test_the_schedule_from_the_run_log(campaign):
    if not RUN_LOG.exists():
        pytest.skip("run log not written yet")
    log = json.loads(RUN_LOG.read_text())
    uprating = {int(y): v for y, v in log["uprating"].items()}
    for option in campaign.OPTIONS:
        sched = campaign.schedule(uprating, option)
        first = sched[2027]
        assert {k: first[k] for k in campaign.TABLE_4_2027[option]} == (
            campaign.TABLE_4_2027[option]
        )
        maxima = [sched[y]["max"] for y in campaign.YEARS]
        assert maxima == sorted(maxima)
        # the run log's schedule is this one
        assert {int(y): s for y, s in log["schedules"][option].items()} == sched
    # PE's implied 2036 values (NOTES.md): PE's index runs below Tax
    # Foundation's, so each misses Table 4's 2036 row by under 1%.
    implied = {
        o: {k: campaign.schedule(uprating, o)[2036][k] for k in t}
        for o, t in campaign.TABLE_4_2036.items()
    }
    assert implied == {
        "arpa_nominal": {
            "earned_income_amount": 11710,
            "max": 1792,
            "single": 13850,
            "joint": 22750,
        },
        "arpa_indexed": {
            "earned_income_amount": 14680,
            "max": 2246,
            "single": 17360,
            "joint": 26260,
        },
    }
    for option, values in implied.items():
        for key, value in values.items():
            table = campaign.TABLE_4_2036[option][key]
            assert value < table
            assert (table - value) / table < 0.01


def test_arpa_ages_cost_more_than_current_law_ages(campaign):
    if not RUN_LOG.exists():
        pytest.skip("run log not written yet")
    totals = json.loads(RUN_LOG.read_text())["revenue_totals"]
    for option in campaign.OPTIONS:
        assert totals[f"{option}{campaign.AGE_SUFFIX}"] < totals[option] < 0


def test_the_claims_carry_the_arpa_ages_worlds(campaign):
    """Each option restores ARPA's childless EITC, age rules included: the
    staged ten-year rows are the *_arpa_ages worlds' totals."""
    if not RUN_LOG.exists() or not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    totals = json.loads(RUN_LOG.read_text())["revenue_totals"]
    by_label = {label: key for key, label in campaign.OPTIONS.items()}
    seen = set()
    for row in _rows(STAGED):
        m = row["external_claim_match"]
        if m["conditions"].get("window_kind") != "total":
            continue
        option = by_label[m["conditions"]["option"]]
        world = campaign.ATTACHED[option]
        assert world == f"{option}{campaign.AGE_SUFFIX}"
        assert row["pe_value"] == float(round(totals[world]))
        assert "age.min 25 -> 19" in row["pe_construction"]
        seen.add(option)
    assert seen == set(campaign.OPTIONS)


def test_every_pe_value_recomputes_from_the_jobs(campaign):
    """Every staged value, annual, ten-year and distribution, recomputed here
    from the logged job totals of the option's ARPA-ages world against the
    baseline, and each cell's current-law-ages sensitivity from the option
    world, by option, period, window and group."""
    if not RUN_LOG.exists() or not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    jobs = {j["key"]: j["values"] for j in json.loads(RUN_LOG.read_text())["jobs"]}

    def revenue(world, y):
        return jobs[f"{world}@{y}"]["income_tax"] - jobs[f"baseline@{y}"]["income_tax"]

    def pct(world, g):
        base = jobs["baseline@2036"]
        change = jobs[f"{world}@2036"][f"{g}|income_tax"] - base[f"{g}|income_tax"]
        return 100 * -change / base[f"{g}|after_tax_income"]

    def billions(x):
        return f"{'-' if x < 0 else ''}${abs(x) / 1e9:,.1f}B"

    by_label = {label: key for key, label in campaign.OPTIONS.items()}
    groups = {
        "0%-20%": "q1",
        "20%-40%": "q2",
        "40%-60%": "q3",
        "60%-80%": "q4",
        "80%-100%": "q5",
        "Total": "total",
    }
    seen = set()
    for row in _rows(STAGED):
        m = row["external_claim_match"]
        cond = m["conditions"]
        option = by_label[cond["option"]]
        attached, sensitivity = f"{option}_arpa_ages", option
        ages = next(a for a in row["annotations"] if a.startswith("ages: "))
        if "income_group" in cond:
            g = groups[cond["income_group"]]
            assert row["pe_value"] == round(pct(attached, g), 6) + 0.0, (option, g)
            assert f"{pct(sensitivity, g) + 0.0:+.3f}% for this cell" in ages
            key = (option, "2036 distribution", g)
        elif cond.get("window_kind") == "total":
            want = sum(revenue(attached, y) for y in range(2027, 2037))
            assert row["pe_value"] == float(round(want)), option
            other = sum(revenue(sensitivity, y) for y in range(2027, 2037))
            assert f"{billions(other)} for this cell" in ages
            key = (option, "2027-2036 total")
        else:
            y = m["period"]
            assert row["pe_value"] == float(round(revenue(attached, y))), (option, y)
            assert f"{billions(revenue(sensitivity, y))} for this cell" in ages
            key = (option, y)
        assert key not in seen
        seen.add(key)
    assert len(seen) == 34


def test_claims_staged_beside_the_harvest():
    scores = [
        s
        for s in tf.stage_scores()
        if s.publication.get("date_published") == "2026-12-15"
    ]
    assert len(scores) == tf.EITC_EXPANSION_CLAIMS == 34
    policies = {s.reform.reform["policy"] for s in scores}
    assert policies == set(tf.EITC_EXPANSION_REFORMS.values())
    revenue = [s for s in scores if s.metric == Metric.REVENUE_CHANGE]
    assert len(revenue) == 22
    assert all(s.value < 0 for s in revenue)
    totals = [s for s in revenue if s.period_start is not None]
    assert {(s.period_start, s.period_end) for s in totals} == {(2027, 2036)}
    assert {s.conditions.get("window_kind") for s in totals} == {"total"}
    assert sorted(s.value for s in totals) == [-143.2e9, -80.1e9]
    dist = [s for s in scores if s.metric == Metric.PCT_CHANGE_AFTER_TAX_INCOME]
    assert len(dist) == 12
    assert sum(s.status == "suppressed" for s in dist) == 8
    assert {s.conditions["income_axis"] for s in dist} == {"market_income_percentile"}


def test_the_tf_normalizer_resolves_eitc_options():
    label, slug = next(iter(tf.EITC_EXPANSION_REFORMS.items()))
    cond, policy = _normalize(
        "tf",
        {"conditions": {"geography": "US", "scoring": "conventional", "option": label}},
    )
    assert cond == {"geography": "US", "scoring": "conventional"}
    assert policy == slug == "eitc_childless_arpa_2027_2021_amounts"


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
    assert len(rows) == 34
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
        assert policy in tf.EITC_EXPANSION_REFORMS.values()
        assert row["status"] == "constructed"
        assert row["run_id"] == "campaign-20261215-tf-arpa-eitc"
        assert (row["engine_version"], row["data_bundle"]) == (
            "2.2.1",
            "populace-us-2024-spm-20260915",
        )
        assert row["annotations"] and all(row["annotations"])
        assert any(a.startswith("ages: ") for a in row["annotations"])
        assert f"{EITC}." in row["pe_construction"]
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
    assert set(totals) == set(years) == set(tf.EITC_EXPANSION_REFORMS)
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
        assert set(a.get("periods", [])) <= set(campaign.YEARS)
