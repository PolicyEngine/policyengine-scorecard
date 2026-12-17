"""CBO's December 2026 budget options (lane cbo-budget-options): the
committed extract is the adapter's output from the pinned PDF, every
claimed number re-reads from the PDF, the PolicyEngine reforms encode the
option pages, and every staged counterpart resolves to exactly one
claim."""

import hashlib
import importlib.util
import json
import math
import re
import shutil
import string
import subprocess
import sys
from pathlib import Path

import pytest

from scorecard_db import ingest_cbo_budget_options as cbo
from scorecard_db.ingest_campaign import STAGED_US_20261210, _normalize
from scorecard_db.ingest_harvest import LANE_FEED, _harvest_lane
from scorecard_db.models import CalibrationRelationship, Metric, TimeBasis
from scorecard_db.signs import SAME, classify

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "sources" / "cbo-budget-options-2026"
EXTRACT = REPO / "data" / "externals" / "cbo-budget-options-2026.json"
STAGED = STAGED_US_20261210 / "cbo_budget_options.jsonl"
RUN_LOG = (
    REPO / "pipeline" / "campaign_us" / "runs" / "cbo_budget_options__us-6.2.1.json"
)
CELL = re.compile(r"-?\d{1,3}(?:,\d{3})*\.\d")

# The printed 2027-2031 and 2027-2036 totals, read from the rendered
# table pages (PDF pages 33, 55-58, 61, 65, 68 and 69) and cross-checked.
PRINTED_TOTALS = {
    (16, 1): ("-4.0", "-10.1"),
    (37, 1): ("-1,268.4", "-2,933.1"),
    (37, 2): ("-327.5", "-763.5"),
    (37, 3): ("-155.6", "-353.3"),
    (38, 1): ("-1,372.6", "-3,157.7"),
    (38, 2): ("-510.2", "-1,191.2"),
    (38, 3): ("-196.1", "-455.4"),
    (39, 1): ("-136.2", "-324.1"),
    (39, 2): ("-49.8", "-121.3"),
    (40, 1): ("-584.9", "-1,242.1"),
    (40, 2): ("-688.0", "-1,483.5"),
    (40, 3): ("-328.9", "-711.2"),
    (40, 4): ("-426.7", "-946.9"),
    (42, 1): ("-53.7", "-114.3"),
    (42, 2): ("-55.6", "-125.2"),
    (45, 1): ("-49.5", "-129.0"),
    (48, 1): ("-1,184.6", "-2,732.6"),
    (48, 2): ("-1,599.1", "-3,689.9"),
    (49, 1): ("-822.9", "-1,893.3"),
    (49, 2): ("-812.7", "-1,827.2"),
}


def _load(name, path):
    # unique module names: several lanes ship an adapter.py
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def adapter():
    return _load("cbo_budget_options_adapter", SRC / "adapter.py")


@pytest.fixture(scope="module")
def text(adapter):
    return adapter.PAGES.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def campaign():
    sys.path.insert(0, str(REPO / "pipeline" / "campaign_us"))
    return _load(
        "cbo_budget_options_campaign",
        REPO / "pipeline" / "campaign_us" / "cbo_budget_options.py",
    )


@pytest.fixture(scope="module")
def extract():
    return json.loads(EXTRACT.read_text())


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


@pytest.fixture(scope="module")
def prose(adapter):
    """A page's running text, read from the PDF with pypdf: the layout
    extract interleaves the two text columns, pypdf reads them in order."""
    pypdf = pytest.importorskip("pypdf")
    reader = pypdf.PdfReader(adapter.PDF)
    return lambda pdf_page: " ".join(reader.pages[pdf_page - 1].extract_text().split())


def test_raw_files_match_their_recorded_hashes():
    recorded = json.loads((SRC / "source.json").read_text())["raw_sha256"]
    assert set(recorded) == {"62259-budget-options.pdf", "pages_layout.txt"}
    for name, digest in recorded.items():
        assert hashlib.sha256((SRC / "raw" / name).read_bytes()).hexdigest() == digest


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="needs poppler")
def test_page_extract_is_a_faithful_extract_of_the_pdf(adapter, text):
    """Every page of the extract re-extracts from the PDF byte for byte."""
    spec = json.loads((SRC / "source.json").read_text())
    pages = adapter.pages(text)
    assert list(pages) == spec["pages_extracted"]["pdf_pages"]
    for page, entry in pages.items():
        fresh = subprocess.run(
            [
                "pdftotext",
                "-layout",
                "-f",
                str(page),
                "-l",
                str(page),
                str(adapter.PDF),
                "-",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert entry["body"] == fresh, f"PDF page {page}"


def test_every_claimed_number_rereads_from_the_pdf(adapter, extract):
    """An extractor independent of the vendored text (pypdf) finds each
    table's numeric rows on its page, in order, cell for cell."""
    pypdf = pytest.importorskip("pypdf")
    reader = pypdf.PdfReader(adapter.PDF)
    for spec in adapter.OPTIONS:
        page = reader.pages[spec["pdf_page"] - 1].extract_text()
        printed = []
        for line in page.splitlines():
            cells = CELL.findall(line)
            if len(cells) == 12 and line.rstrip().endswith(cells[-1]):
                printed.append(cells)
        claimed = {}
        for r in extract:
            if r["option"] == spec["option"]:
                claimed.setdefault(r["alternative_index"], []).append(
                    r["value_verbatim"]
                )
        assert printed == [claimed[k] for k in sorted(claimed)], spec["option"]


def test_committed_extract_is_the_adapters_output(adapter, extract):
    rows = adapter.parse()
    assert rows == extract
    assert len(rows) == adapter.EXPECTED_ROWS == 240
    totals = {}
    for r in rows:
        if r["period"] in ("2027-2031", "2027-2036"):
            totals.setdefault((r["option"], r["alternative_index"]), []).append(
                r["value_verbatim"]
            )
    assert {k: tuple(v) for k, v in totals.items()} == PRINTED_TOTALS
    assert all(r["value"] < 0 for r in rows)  # every option cuts the deficit
    assert {r["row"] for r in rows if r["option"] == 16} == {cbo.OUTLAY_ROW}
    assert {r["row"] for r in rows if r["option"] != 16} == {cbo.DEFICIT_ROW}
    assert {r["effective"] for r in rows if r["option"] == 16} == {"July 2027"}
    assert {r["effective"] for r in rows if r["option"] != 16} == {"January 2027"}
    assert {r["printed_page"] for r in rows} == {r["pdf_page"] - 6 for r in rows}
    offset = [r for r in rows if r["option"] == 49][0]["table_notes"][0]
    assert offset == (
        "An offset to reflect reduced income and payroll taxes has been "
        "applied to the estimates in this table."
    )


def test_the_adapter_fails_loudly_on_a_changed_cell(adapter, text):
    # a 10-year total that no longer adds up
    assert text.count("-2,933.1") == 1
    with pytest.raises(ValueError, match="years add to"):
        adapter.parse(text.replace("-2,933.1", "-2,943.1"))
    # a dropped row
    with pytest.raises(ValueError):
        adapter.parse(text.replace("-174.7", "x"))
    # a label CBO did not print
    with pytest.raises(ValueError):
        adapter.parse(
            text.replace("Eliminate head-of-household", "Repeal head-of-household")
        )


def test_the_alternative_labels_agree_everywhere(adapter, campaign, extract):
    labels = []
    for spec in adapter.OPTIONS:
        for alt in spec["alternatives"]:
            labels.append(spec["title"] if alt is None else adapter._label(alt)[0])
    assert labels == [a[1] for a in campaign.ALTERNATIVES.values()]
    assert labels == list(cbo.BUDGET_OPTION_REFORMS)
    assert [r["alternative"] for r in extract if r["period"] == "2027"] == labels
    policies = list(cbo.BUDGET_OPTION_REFORMS.values())
    reforms = json.loads((SRC / "source.json").read_text())["reforms"]
    assert policies == list(reforms)
    for (option, _, _, _), policy in zip(campaign.ALTERNATIVES.values(), policies):
        assert policy.startswith(f"cbo_options_2026_{option}_")
    assert campaign.DEFICIT_ROW == cbo.DEFICIT_ROW == adapter.DEFICIT_ROW
    assert campaign.OUTLAY_ROW == cbo.OUTLAY_ROW == adapter.OUTLAY_ROW
    assert campaign.SIGN_CONVENTION == cbo.SIGN_CONVENTION
    assert campaign.DATA_VINTAGE == cbo.DATA_VINTAGE


def test_the_reforms_encode_the_option_pages(campaign, prose):
    years = campaign.YEARS
    uprating = {y: 1.0 + 0.03 * (y - 2027) for y in years}
    itemizing = {
        y: ["qualified_business_income_deduction", "wagering_losses_deduction", "x"]
        for y in years
    }
    start = f"2027-01-01.{campaign.FAR_END}"
    rates = "gov.irs.income.bracket.rates"

    # Option 37: +2 points on all, the four highest and the two highest of
    # the seven brackets.
    assert "2 percentage points" in prose(55)
    for world, n in (("37a", range(1, 8)), ("37b", range(4, 8)), ("37c", range(6, 8))):
        r = campaign.build_reform(world)
        assert set(r) == {f"{rates}.{k}" for k in n}
        for k in n:
            assert r[f"{rates}.{k}"] == {
                start: round(campaign.CURRENT_LAW[f"{rates}.{k}"] + 0.02, 4)
            }
    assert [campaign.CURRENT_LAW[f"{rates}.{k}"] for k in range(1, 8)] == [
        0.10,
        0.12,
        0.22,
        0.24,
        0.32,
        0.35,
        0.37,
    ]

    # Option 38: the thresholds in CBO's labels, indexed after 2027.
    page = prose(56)
    assert (
        "After 2027, the thresholds for the surtax would be adjusted for inflation."
        in page
    )
    labels = [campaign.ALTERNATIVES[w][1] for w in ("38a", "38b", "38c")]
    for world, label in zip(("38a", "38b", "38c"), labels):
        single, joint = (
            int(x.replace(",", ""))
            for x in re.findall(r"\$([\d,]+) for (?:single|joint) filers", label)
        )
        assert campaign.SURTAX_THRESHOLDS[world] == (single, joint)
        r = campaign.build_reform(world, uprating)
        assert r[f"{campaign.SURTAX}.in_effect"] == {start: True}
        for k, status in enumerate(("single", "joint")):
            sched = r[f"{campaign.SURTAX}.rate.{status}[1].threshold"]
            assert sched["2027-01-01.2027-12-31"] == (single, joint)[k]
            assert sched[f"2036-01-01.{campaign.FAR_END}"] == pytest.approx(
                (single, joint)[k] * uprating[2036]
            )
            assert r[f"{campaign.SURTAX}.rate.{status}[1].rate"] == {start: 0.02}
            assert r[f"{campaign.SURTAX}.rate.{status}[2].rate"] == {start: 0.02}
        assert f"{campaign.SURTAX}.increased_base.in_effect" not in r

    # Option 39, alternative 1: no head-of-household status. A separated
    # taxpayer with a qualifying child (unmarried under section 7703(b))
    # then files as single, not separately.
    assert "would eliminate head-of-household filing status" in prose(57)
    assert campaign.build_reform("39a") == {campaign.HOH: {start: True}}
    assert campaign._extras("39a") == ["former_heads"]
    np = pytest.importorskip("numpy")
    t, f = True, False
    # (married, surviving spouse, separated, qualifying child) -> status
    cases = {
        (t, f, f, t): "JOINT",
        (f, t, f, f): "SURVIVING_SPOUSE",
        (f, f, t, f): "SEPARATE",
        (f, f, t, t): "SINGLE",
        (f, f, f, t): "SINGLE",
        (f, f, f, f): "SINGLE",
    }
    columns = [np.array(c) for c in zip(*cases)]
    assert list(campaign.former_heads_status(*columns)) == list(cases.values())

    # Option 40, alternative 1: no itemized deductions, wagering losses too.
    assert "eliminate all itemized deductions" in prose(58)
    r = campaign.build_reform("40a", itemizing=itemizing)
    assert r[campaign.ITEMIZED] == {start: []}
    for value in r[campaign.IF_ITEMIZING].values():
        assert value == ["qualified_business_income_deduction", "x"]

    # Option 42: both credits; the student loan interest limit falls $250 a
    # year over ten years.
    page = prose(61)
    assert "reducing the limit by $250 per year over a 10-year period" in page
    a, b = campaign.build_reform("42a"), campaign.build_reform("42b")
    assert a == {campaign.AOTC: {start: True}, campaign.LLC: {start: True}}
    assert a.items() <= b.items()  # both credit switches, same dates and values
    assert set(b) - set(a) == {f"{campaign.SLI_CAP}.{s}" for s in campaign.SLI_STATUSES}
    # the applied limit, year by year, for each filing status but separate
    # (which current law already gives no deduction)
    assert set(campaign.SLI_STATUSES) == {
        "SINGLE",
        "JOINT",
        "HEAD_OF_HOUSEHOLD",
        "SURVIVING_SPOUSE",
    }
    for status in campaign.SLI_STATUSES:
        assert b[f"{campaign.SLI_CAP}.{status}"] == {
            (
                f"{y}-01-01.{campaign.FAR_END}" if y == 2036 else f"{y}-01-01.{y}-12-31"
            ): 2250 - 250 * (y - 2027)
            for y in years
        }
    sli = campaign.sli_schedule()
    assert [sli[y] for y in years] == [2250 - 250 * k for k in range(10)]
    assert sli[2036] == 0

    # Option 45: the rates CBO names.
    page = prose(65)
    assert "The new rates would then be 2 percent, 17 percent, and 22 percent." in page
    assert campaign.build_reform("45") == {
        f"gov.irs.capital_gains.rates.{n}": {start: r}
        for n, r in ((1, 0.02), (2, 0.17), (3, 0.22))
    }

    # Option 48, alternative 1: a new 2 percent tax on all earnings, paid by
    # employees, the same rate for the self-employed, existing payroll taxes
    # unchanged; so the counterpart is the new tax on the current-law bases,
    # and the Medicare-rate encoding runs only as a sensitivity.
    page = prose(68)
    assert "self-employed people would face the same tax rate" in page
    assert "would not make any changes to existing payroll taxes" in page
    assert campaign.NEW_PAYROLL_RATE == 0.02
    assert campaign.ALTERNATIVES["48a"][2] == campaign.EARNINGS_TAX
    assert campaign.EARNINGS_BASE == (
        "payroll_tax_gross_wages",
        "taxable_self_employment_income",
    )
    assert campaign.build_reform("48a") == {
        campaign.MEDICARE_EMPLOYEE: {start: 0.0345},
        campaign.SE_MEDICARE: {start: 0.049},
    }

    # Option 49, alternative 1: no taxable maximum (positive infinity).
    page = prose(69)
    assert (
        "both of which would eliminate the taxable maximum for the Social "
        "Security payroll tax"
    ) in page
    r = campaign.build_reform("49a")
    assert list(r) == [campaign.SS_CAP]
    assert r[campaign.SS_CAP] == {start: math.inf}

    # Option 16: paid-tier meals unsubsidized from July 2027.
    assert "This option would take effect in July 2027." in prose(33)
    r = campaign.build_reform("16")
    assert len(r) == 6
    assert all(v == {f"2027-07-01.{campaign.FAR_END}": 0} for v in r.values())
    assert all(path.endswith(".PAID") for path in r)

    with pytest.raises(ValueError, match="unknown world"):
        campaign.build_reform("41")


def test_the_jobs_cover_every_world_and_year(campaign):
    pytest.importorskip("numpy")  # the TPC family module the repro jobs use
    jobs = campaign.jobs()
    assert len(jobs) == 152
    keys = {j["key"] for j in jobs}
    assert len(keys) == 152
    for world in campaign.WORLDS:
        assert {f"{world}@{y}" for y in campaign.YEARS} <= keys
    assert {"repro_tpc_baseline@2026", "repro_tpc_ctc1@2026"} <= keys
    # every computed alternative names a world that runs
    for _, _, world, status in campaign.ALTERNATIVES.values():
        assert (world is None) == (status == "pe_gap")
        assert world is None or world in (*campaign.WORLDS, campaign.EARNINGS_TAX)


def test_the_fiscal_year_rule(campaign):
    ty = {y: 100.0 for y in campaign.YEARS}
    fy = campaign.fiscal_years(ty)
    assert fy[2027] == 75.0
    assert all(fy[y] == 100.0 for y in campaign.YEARS[1:])
    assert campaign.window_total(fy, "2027-2036") == 975.0
    assert campaign.window_total(fy, "2027-2031") == 475.0


def test_claims_staged_in_their_own_lane():
    scores = cbo.stage()
    assert len(scores) == 240
    assert {s.source for s in scores} == {"cbo"}
    assert {s.reform.reform["policy"] for s in scores} == set(
        cbo.BUDGET_OPTION_REFORMS.values()
    )
    assert all(s.reform.baseline is None for s in scores)
    deficit = [s for s in scores if s.metric == Metric.PRIMARY_DEFICIT_CHANGE]
    outlays = [s for s in scores if s.metric == Metric.BENEFIT_COST_CHANGE]
    assert (len(deficit), len(outlays)) == (228, 12)
    assert {s.conditions["budget_option"] for s in outlays} == {"16"}
    assert all(s.time_basis == TimeBasis.FISCAL_YEAR for s in scores)
    assert all(
        s.calibration_relationship == CalibrationRelationship.HELD_OUT for s in scores
    )
    windows = [s for s in scores if s.period_start is not None]
    assert {(s.period_start, s.period_end) for s in windows} == {
        (2027, 2031),
        (2027, 2036),
    }
    assert {s.conditions["window_kind"] for s in windows} == {"total"}
    assert all("window_kind" not in s.conditions for s in scores if s not in windows)
    assert all(s.value < 0 for s in scores)
    top = [
        s
        for s in deficit
        if s.reform.reform["policy"] == "cbo_options_2026_48_compensation_2pct"
        and s.period_start == 2027
        and s.period_end == 2036
    ]
    assert [s.value for s in top] == [-3_689_900_000_000]
    assert {s.source_model for s in scores} == {
        "jct_revenue_estimate",
        "cbo_jct_estimate",
        "cbo_cost_estimate",
    }
    for s in scores[:1] + scores[-1:] + outlays[:1]:
        row = {"metric": s.metric.value, "conditions": s.conditions}
        assert classify(row)[0] == SAME
    # each claim is named by its option and CBO's alternative label
    names = {(s.conditions["budget_option"], s.publication["name"]) for s in scores}
    assert len(names) == len(cbo.BUDGET_OPTION_REFORMS) == 20
    for option, name in names:
        label = name.removeprefix(f"CBO option {option}: ")
        assert label != name and label in cbo.BUDGET_OPTION_REFORMS
    # and the label in each claim's name is the one for that claim's policy
    for s in scores:
        label = s.publication["name"].removeprefix(
            f"CBO option {s.conditions['budget_option']}: "
        )
        assert cbo.BUDGET_OPTION_REFORMS[label] == s.reform.reform["policy"]


def test_the_lane_is_registered_and_routed():
    assert LANE_FEED["cbo-budget-options"]["country"] == "US"
    option = json.dumps(
        {"framework": "policy_ref", "reform": {"policy": "cbo_options_2026_45_x"}}
    )
    other = json.dumps({"framework": "policy_ref", "reform": {"policy": "tfp_cap"}})
    baseline = json.dumps({"framework": "baseline"})
    assert _harvest_lane("cbo", option) == "cbo-budget-options"
    # the December 2024 edition's option in the reform-validation registry
    earlier = json.dumps(
        {
            "framework": "policy_ref",
            "reform": {"policy": "federal.cbo_rates_plus_1pt"},
            "baseline": {"policy": "pre_obbba_current_law"},
        }
    )
    assert _harvest_lane("cbo", earlier) == "cbo-budget-options"
    assert _harvest_lane("cbo", other) == "cbo-cost-estimates"
    assert _harvest_lane("cbo", baseline) == "cbo-baseline"
    assert all(
        p.startswith("cbo_options_2026_") for p in cbo.BUDGET_OPTION_REFORMS.values()
    )


def test_the_cbo_normalizer():
    label = "Eliminate head-of-household filing status"
    cond, policy = _normalize(
        "cbo",
        {
            "conditions": {
                "geography": "US",
                "budget_option": "39",
                "alternative": label,
            }
        },
    )
    assert cond == {"geography": "US", "budget_option": "39"}
    assert policy == "cbo_options_2026_39_eliminate_hoh"
    with pytest.raises(ValueError, match="unknown budget-option alternative"):
        _normalize("cbo", {"conditions": {"alternative": "Abolish the income tax"}})
    # the harvest's outlay rows translate as before
    cond, policy = _normalize("cbo", {"conditions": {"component": "outlays"}})
    assert policy is None and cond["variant"] == "outlay_portion_of_refundable_credits"


def test_every_counterpart_resolves_to_one_claim(campaign):
    if not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    index = {}
    for s in cbo.stage():
        key = (
            s.metric.value,
            s.period,
            json.dumps(s.conditions, sort_keys=True),
            s.reform.reform["policy"],
        )
        index.setdefault(key, []).append(s)
    rows = _rows(STAGED)
    assert len(rows) == 240
    status = {a[1]: a[3] for a in campaign.ALTERNATIVES.values()}
    key_of = {a[1]: k for k, a in campaign.ALTERNATIVES.items()}
    seen = set()
    for row in rows:
        match = row["external_claim_match"]
        label = match["conditions"]["alternative"]
        window = match["conditions"].get("window_kind") == "total"
        gap = not window and (key_of[label], str(match["period"])) in (
            campaign.GAP_CELLS
        )
        cond, policy = _normalize("cbo", match)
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
        assert row["status"] == ("pe_gap" if gap else status[label])
        assert row["run_id"] == "campaign-20261210-cbo-budget-options"
        assert (row["engine_version"], row["data_bundle"]) == (
            "2.2.1",
            "populace-us-2024-spm-20260915",
        )
        assert row["annotations"] and all(row["annotations"])
        if row["status"] == "pe_gap":
            assert row["pe_value"] is None
            assert any(a.startswith("Not computed") for a in row["annotations"])
        else:
            assert isinstance(row["pe_value"], float)
    assert len(seen) == 240


# CBO's label -> the world whose jobs compute it, written out here rather
# than read from the campaign module, so a swapped alternative there fails.
WORLD_OF = {
    "Eliminate Subsidies for Certain Meals in the National School Lunch, "
    "School Breakfast, and Child and Adult Care Food Programs": "16",
    "Raise tax rates on ordinary income in all tax brackets by 2 percentage "
    "points": "37a",
    "Raise tax rates on ordinary income in the four highest tax brackets by 2 "
    "percentage points": "37b",
    "Raise tax rates on ordinary income in the two highest tax brackets by 2 "
    "percentage points": "37c",
    "Impose a surtax of 2 percentage points on AGI above $20,000 for single "
    "filers and $40,000 for joint filers": "38a",
    "Impose a surtax of 2 percentage points on AGI above $100,000 for single "
    "filers and $200,000 for joint filers": "38b",
    "Impose a surtax of 2 percentage points on AGI above $300,000 for single "
    "filers and $600,000 for joint filers": "38c",
    "Eliminate head-of-household filing status": "39a",
    "Eliminate itemized deductions": "40a",
    "Eliminate the AOTC and the Lifetime Learning Credit": "42a",
    "Phase out the deduction for student loan interest payments and eliminate "
    "the AOTC and the Lifetime Learning Credit": "42b",
    "Increase the Tax Rates on Long-Term Capital Gains and Qualified Dividends": "45",
    "Impose a payroll tax of 2 percent on all earnings": "new 2 percent tax",
    "Do not provide additional benefits on earnings above the taxable maximum": "49a",
    "Provide benefits on all taxed earnings": "49a",
}
PAYROLL_TAXES = (
    "employee_social_security_tax",
    "employee_medicare_tax",
    "employer_social_security_tax",
    "employer_medicare_tax",
    "self_employment_tax",
    "additional_medicare_tax",
)


def test_every_pe_value_recomputes_from_the_jobs():
    """Each staged value, recomputed from the logged job totals with the
    mapping above: the sign, the fiscal year and both window totals."""
    if not RUN_LOG.exists() or not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    jobs = {j["key"]: j["values"] for j in json.loads(RUN_LOG.read_text())["jobs"]}

    def d(world, y, k):
        return jobs[f"{world}@{y}"][k] - jobs[f"baseline@{y}"][k]

    def revenue(world, y):
        if world == "new 2 percent tax":
            base = jobs[f"baseline@{y}"]
            return 0.02 * (
                base["payroll_tax_gross_wages"] + base["taxable_self_employment_income"]
            )
        out = d(world, y, "income_tax")
        if world == "49a":
            out += sum(d(world, y, k) for k in PAYROLL_TAXES)
        return out

    def fiscal(world, y):
        if world == "16":  # outlays; FY t is the school year ending in t
            return d("16", y, "meals_gross_reimbursement")
        prior = revenue(world, y - 1) if y > 2027 else 0.0
        return -(0.25 * prior + 0.75 * revenue(world, y))

    checked = 0
    for row in _rows(STAGED):
        m = row["external_claim_match"]
        world = WORLD_OF.get(m["conditions"]["alternative"])
        end = m["period"]
        window = m["conditions"].get("window_kind") == "total"
        if world is None or (world == "16" and not window and end == 2027):
            assert row["pe_value"] is None
            continue
        years = range(2027, end + 1) if window else [end]
        want = sum(fiscal(world, y) for y in years)
        assert abs(row["pe_value"] - round(want)) <= 1, (world, end, window)
        assert row["pe_value"] < 0, (world, end, window)
        checked += 1
    assert checked == 179


def test_annotation_bases_cite_json_entries_that_exist():
    """Every '<path>.json <key.path>[, and ...]' citation in a basis: the
    file must exist in the repo and every key must resolve in it, each
    checked on its own, so a wrong file name fails as well as a wrong key."""
    if not RUN_LOG.exists():
        pytest.skip("run log not written yet")
    spec = json.loads((SRC / "annotations.json").read_text())
    files, checked = set(), 0
    for a in spec["annotations"]:
        for m in re.finditer(r"(\S+\.json)(?: ([^;()]+))?", a["basis"]):
            path = REPO / m.group(1)
            assert path.is_file(), (a["id"], m.group(1))
            files.add(m.group(1))
            data = json.loads(path.read_text())
            for ref in re.split(r",? and |, ", (m.group(2) or "").strip()):
                if not ref:
                    continue
                node = data
                for part in ref.split("."):
                    assert isinstance(node, dict) and part in node, (a["id"], ref)
                    node = node[part]
                checked += 1
    assert str(RUN_LOG.relative_to(REPO)) in files
    assert checked >= 18


def _unsanitize(x):
    """The run log's JSON-strict jobs back to job results ('inf' -> inf)."""
    if x in ("inf", "-inf"):
        return float(x)
    if isinstance(x, dict):
        return {k: _unsanitize(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_unsanitize(v) for v in x]
    return x


def test_assembly_replays_the_logged_jobs(campaign):
    """The live module, reassembling the logged job results, writes exactly
    the staged rows and the run log: a swapped world in ALTERNATIVES, a
    changed fiscal-year rule or a stale note fails here, not only in the
    feed checks above."""
    if not RUN_LOG.exists() or not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    meta = json.loads(RUN_LOG.read_text())
    results = {j["key"]: _unsanitize(j) for j in meta["jobs"]}
    rows, again = campaign.assemble(results)
    assert rows == _rows(STAGED)
    again = json.loads(json.dumps(campaign._sanitize(again), allow_nan=False))
    assert again == {k: v for k, v in meta.items() if k != "modal"}


def test_the_mismatch_row_carries_the_first_alternatives_value(campaign):
    if not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    by = {}
    for row in _rows(STAGED):
        m = row["external_claim_match"]
        by[
            (
                m["conditions"]["alternative"],
                m["period"],
                "window_kind" in m["conditions"],
            )
        ] = row
    first, second = campaign.ALTERNATIVES["49a"][1], campaign.ALTERNATIVES["49b"][1]
    for (label, period, window), row in by.items():
        if label == second:
            assert row["pe_value"] == by[(first, period, window)]["pe_value"]


def test_window_totals_add_up_the_years(campaign):
    if not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    years, totals = {}, {}
    for row in _rows(STAGED):
        if row["pe_value"] is None:
            continue
        m = row["external_claim_match"]
        label = m["conditions"]["alternative"]
        if m["conditions"].get("window_kind") == "total":
            totals[(label, m["period"])] = row["pe_value"]
        else:
            years.setdefault(label, {})[m["period"]] = row["pe_value"]
    key_of = {a[1]: k for k, a in campaign.ALTERNATIVES.items()}
    for (label, end), total in totals.items():
        # a gap year (option 16's FY2027) is PE year 2027, before the paid
        # rates change, so its change is zero (checked by the run)
        missing = [y for y in range(2027, end + 1) if y not in years[label]]
        assert all((key_of[label], str(y)) in campaign.GAP_CELLS for y in missing)
        values = [years[label].get(y, 0.0) for y in range(2027, end + 1)]
        # each year is rounded to the dollar; the total rounds their sum
        assert abs(sum(values) - total) <= len(values)


def test_the_run_log_records_its_checks():
    if not RUN_LOG.exists():
        pytest.skip("run log not written yet")
    meta = json.loads(RUN_LOG.read_text())
    assert meta["run_id"] == "campaign-20261210-cbo-budget-options"
    assert meta["provenance"]["bundle_id"] == "us-6.2.1"
    assert abs(meta["reproduction_check"]["rel_diff"]) <= 1e-3
    assert meta["current_law_check"] and meta["applied_check"]
    assert meta["modal"]["tag"]
    assert meta["diagnostics"]["ss_cap_2027"]["cbo_text"] == 192_300
    # option 16's FY2027 is a gap: null in the fiscal-year series, while PE
    # year 2027 (unchanged January rates) keeps its zero
    assert meta["pe_fiscal_year"]["16"]["2027"] is None
    assert meta["meals_outlay_change_pe_year"]["2027"] == 0.0
    # 150 CBO jobs x (13 labor-supply + 1 capital-gains elasticity)
    assert meta["applied_check"]["static_readbacks"] == 150 * 14


def test_every_annotation_has_a_basis_and_a_home(campaign):
    spec = json.loads((SRC / "annotations.json").read_text())
    ids = [a["id"] for a in spec["annotations"]]
    assert len(ids) == len(set(ids))
    statuses = {"constructed", "concept_mismatch", "pe_gap"}
    for a in spec["annotations"]:
        assert a["basis"]
        assert a["alternatives"] == "all" or set(a["alternatives"]) <= set(
            campaign.ALTERNATIVES
        )
        assert set(a.get("statuses", [])) <= statuses
        assert a.get("cells", "all") in ("all", "window", "year")
        fields = {f for _, f, _, _ in string.Formatter().parse(a["text"]) if f}
        assert fields <= set(campaign.ANNOTATION_FIELDS), a["id"]
    # every alternative gets at least one annotation, every gap a reason
    for key, (_, _, _, status) in campaign.ALTERNATIVES.items():
        mine = [
            a
            for a in spec["annotations"]
            if (a["alternatives"] == "all" or key in a["alternatives"])
            and status in a.get("statuses", [status])
        ]
        assert mine, key
        if status == "pe_gap":
            assert any(a["text"].startswith("Not computed") for a in mine), key
