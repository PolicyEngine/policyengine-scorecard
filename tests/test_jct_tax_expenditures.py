"""JCT's tax expenditures, FY2026-2030 (JCX-56-26; jct-reform-scores lane):
every claim re-extracts from the vendored PDF, the committed extract is the
adapter's output, the PolicyEngine worlds encode the documented
neutralizations, and every staged counterpart resolves to exactly one
claim."""

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scorecard_db import ingest_jct
from scorecard_db.ingest_campaign import STAGED_US_20261210, _normalize
from scorecard_db.models import CalibrationRelationship, Metric
from scorecard_db.relationships import JCT_TE_CALIBRATED_CY2024

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "sources" / "jct-tax-expenditures-2026"
EXTRACT = REPO / "data" / "externals" / "jct-tax-expenditures-2026.json"
STAGED = STAGED_US_20261210 / "jct_tax_expenditures.jsonl"
RUN_LOG = (
    REPO / "pipeline" / "campaign_us" / "runs" / "jct_tax_expenditures__us-6.2.1.json"
)
needs_poppler = pytest.mark.skipif(
    shutil.which("pdftotext") is None, reason="needs poppler"
)

# Individuals FY2026 and the printed 2026-30 total of every line, typed from
# 150 dpi renders of printed pages 25-33 (independent of the parser).
PRINTED = {
    "salt": ("59.1", "280.8"),
    "mortgage": ("52.9", "252.6"),
    "charitable_education": ("9.8", "60.2"),
    "charitable_health": ("17.6", "104.8"),
    "charitable_other": ("46.2", "271.5"),
    "medical": ("15.7", "93.1"),
    "qbid": ("79.2", "416.3"),
    "sehi": ("11.5", "65.3"),
    "hsa": ("13.9", "78.1"),
    "student_loan": ("2.5", "13.1"),
    "keogh": ("15.9", "95.2"),
    "trad_ira": ("18.7", "104.2"),
    "cdcc": ("6.5", "35.1"),
    "tips": ("8.5", "29.0"),
    "overtime": ("27.2", "89.7"),
    "vehicle": ("3.8", "16.7"),
    "seniors": ("22.3", "73.3"),
    "ctc": ("128.3", "652.2"),
    "eitc": ("67.2", "337.9"),
    "ptc": ("105.4", "420.9"),
    "ss": ("46.7", "286.4"),
    "addl_std": ("7.7", "45.1"),
    "tuition": ("13.1", "64.4"),
    "savers": ("1.4", "1.7"),
    "reduced_rates": ("252.2", "1,263.3"),
}
# microcosm's US_JCT_TAX_EXPENDITURE_REFORMS (us_runtime/fiscal_targets.py):
# the variable each of its eleven lines neutralizes.
MICROCOSM = {
    "salt": "salt_deduction",
    "medical": "medical_expense_deduction",
    "charitable": "charitable_deduction",
    "mortgage": "deductible_mortgage_interest",
    "qbid": "qualified_business_income_deduction",
    "sehi": "self_employed_health_insurance_ald",
    "hsa": "health_savings_account_ald",
    "student_loan": "student_loan_interest_ald",
    "keogh": "self_employed_pension_contribution_ald",
    "trad_ira": "traditional_ira_contributions",
    "cdcc": "cdcc",
}


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def adapter():
    return _load("jct_tax_expenditures_adapter", SRC / "adapter.py")


@pytest.fixture(scope="module")
def campaign():
    sys.path.insert(0, str(REPO / "pipeline" / "campaign_us"))
    return _load(
        "jct_tax_expenditures_campaign",
        REPO / "pipeline" / "campaign_us" / "jct_tax_expenditures.py",
    )


@pytest.fixture(scope="module")
def extract():
    return json.loads(EXTRACT.read_text())


def _rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def _fresh_page(page: int) -> str:
    return subprocess.run(
        [
            "pdftotext",
            "-layout",
            "-f",
            str(page),
            "-l",
            str(page),
            str(SRC / "raw" / "x-56-26.pdf"),
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def test_raw_files_match_their_recorded_hashes():
    recorded = json.loads((SRC / "source.json").read_text())["raw_sha256"]
    assert set(recorded) == {"x-56-26.pdf", "pages_layout.txt"}
    for name, digest in recorded.items():
        assert hashlib.sha256((SRC / "raw" / name).read_bytes()).hexdigest() == digest


@needs_poppler
def test_page_extract_is_a_faithful_extract_of_the_pdf():
    spec = json.loads((SRC / "source.json").read_text())
    chunks = (SRC / "raw" / "pages_layout.txt").read_text().split("=== PDF page ")[1:]
    pages = [int(c.split(" ", 1)[0]) for c in chunks]
    assert pages == spec["pages_extracted"]["pdf_pages"]
    for chunk in chunks:
        header, body = chunk.split("===\n", 1)
        page = int(header.split()[0])
        assert header.strip().endswith(f"(printed page {page - 2})")
        assert body == _fresh_page(page), f"PDF page {page}"


@needs_poppler
def test_every_claim_reextracts_from_the_pdf(adapter, extract):
    """Each line's row, parsed afresh from pdftotext on its page of the
    vendored PDF, gives every staged cell of that line."""
    by_line = {}
    for r in extract:
        by_line.setdefault(r["line_key"], []).append(r)
    for key, (page, _, parent, printed) in adapter.LINES.items():
        lines = [
            adapter._PAGE_NUMBER.sub("", line.strip())
            for line in _fresh_page(page).splitlines()
        ]
        cells = adapter.find_row(lines, printed, parent)
        staged = {
            ("total" if "fy_span" in r["conditions"] else r["period"]): r
            for r in by_line[key]
        }
        for year, cell in zip(adapter.YEARS, cells[5:10]):
            if cell == "---":
                assert year not in staged, (key, year)
                continue
            assert staged[year]["value_verbatim"] == cell, (key, year)
            assert staged[year]["value"] == adapter._usd(adapter.number(cell))
        assert staged["total"]["value_verbatim"] == cells[10], key


def test_committed_extract_is_the_adapters_output(adapter, extract):
    assert adapter.tidy(adapter.parse()) == extract
    assert len(extract) == adapter.EXPECTED_ROWS == 149
    lines = [r for r in extract if r["row_kind"] == "line"]
    assert len(lines) == 143
    first = {
        r["line_key"]: r["value_verbatim"]
        for r in lines
        if r["period"] == 2026 and "fy_span" not in r["conditions"]
    }
    totals = {
        r["line_key"]: r["value_verbatim"]
        for r in lines
        if "fy_span" in r["conditions"]
    }
    assert {k: (first[k], totals[k]) for k in PRINTED} == PRINTED
    assert set(first) == set(PRINTED)


def test_the_charitable_sums_add_the_three_lines(extract):
    sums = {
        (r["period"], "fy_span" in r["conditions"]): r
        for r in extract
        if r["row_kind"] == "sum_of_lines"
    }
    assert len(sums) == 6
    assert sums[(2026, False)]["value"] == 73_600_000_000.0  # 9.8 + 17.6 + 46.2
    assert sums[(2026, False)]["value_verbatim"] == "9.8 + 17.6 + 46.2"
    # 53.9 + 97.2 + 255.6: Individuals only, unlike the printed totals
    assert sums[(2030, True)]["value"] == 406_700_000_000.0
    assert {r["conditions"]["taxpayer"] for r in sums.values()} == {"individuals"}


def test_the_adapter_fails_loudly_on_a_changed_cell(adapter, monkeypatch, tmp_path):
    text = adapter.PAGES.read_text()
    for old, new, match in (
        # SALT FY2026 no longer adds up to the printed total
        ("59.1    60.6", "59.9    60.6", "cells add to"),
        # tips FY2029 at half of FY2028, total kept consistent
        (
            "9.3   2.4    ---              29.0",
            "9.3   4.4    ---              31.0",
            "FY2029/FY2028",
        ),
        # a line moved under another label
        ("Deduction for tips.....", "Deduction for tip.......", "0 rows found"),
    ):
        assert text.count(old) == 1, old
        bad = tmp_path / "pages_layout.txt"
        bad.write_text(text.replace(old, new))
        monkeypatch.setattr(adapter, "PAGES", bad)
        with pytest.raises(ValueError, match=match):
            adapter.parse()


def test_claims_staged_beside_the_harvest():
    scores = ingest_jct.tax_expenditure_scores()
    assert len(scores) == ingest_jct.TE_CLAIMS == 149
    assert {s.metric for s in scores} == {Metric.TAX_EXPENDITURE}
    assert all(s.value > 0 for s in scores)
    assert {s.conditions["bill_version"] for s in scores} == {"JCX-56-26"}
    windows = [s for s in scores if s.period_start is not None]
    assert len(windows) == 26
    assert {(s.period_start, s.period_end) for s in windows} == {(2026, 2030)}
    assert {s.conditions["window_kind"] for s in windows} == {"total"}
    assert {s.calibration_relationship for s in scores} == {
        CalibrationRelationship.HELD_OUT
    }
    for s in scores:
        line = s.reform.reform["line"]
        assert s.reform.reform["policy"] == "jct_tax_expenditure_repeal"
        assert ("CY2024" in s.publication["calibration_basis"]) == (
            line in JCT_TE_CALIBRATED_CY2024
        )
    corporate = [
        s for s in scores if s.conditions["taxpayer"] == "corporations_and_individuals"
    ]
    assert len(corporate) == 3 and all(s.period_start for s in corporate)
    # one claim per line and fiscal year; the harvest's uniqueness gate passes
    assert len({s.claim_id() for s in ingest_jct.stage_scores()}) == 6771 + 149


def test_the_jct_normalizer_keeps_tax_expenditure_conditions():
    cond = {
        "geography": "US",
        "line": "Deduction for tips",
        "bill_version": "JCX-56-26",
        "row_kind": "line",
        "taxpayer": "individuals",
    }
    got, policy = _normalize(
        "jct", {"metric": "tax_expenditure", "conditions": dict(cond)}
    )
    assert (got, policy) == (cond, None)
    got, _ = _normalize(
        "jct",
        {
            "metric": "revenue_change",
            "conditions": {"provision": "x", "baseline": "present_law"},
        },
    )
    assert got == {"geography": "US", "provision": "x", "row_kind": "provision"}


def test_the_worlds_encode_the_documented_neutralizations(campaign, extract):
    period = "2025-01-01.2100-12-31"
    assert campaign.reform("salt") == {"gov.abolitions.salt_deduction": {period: True}}
    assert campaign.reform("hsa") == {}
    for world, variable in MICROCOSM.items():
        spec = campaign.WORLDS[world]
        assert variable in (*spec.get("abolish", ()), *spec.get("zero", ()))
    assert campaign.WORLDS["charitable"]["abolish"] == (
        "charitable_deduction",
        "charitable_deduction_for_non_itemizers",
    )
    ss = campaign.reform("ss")
    assert len(ss) == 13
    assert ss["gov.irs.social_security.taxability.rate.additional.benefit_cap"] == {
        period: 1.0
    }
    jobs = campaign.jobs()
    assert len(jobs) == 144 == 24 * len(campaign.TAX_YEARS)
    hsa = next(j for j in jobs if j["key"] == "hsa@2027")
    assert "reform" not in hsa
    assert hsa["inputs"] == {
        "health_savings_account_ald": {"value": 0.0, "years": [2027]}
    }
    assert all("reform" not in j for j in jobs if j["key"].startswith("baseline@"))
    keys = {r["line_key"] for r in extract}
    assert set(campaign.LINE_WORLD) | set(campaign.NO_WORLD) == keys
    assert set(campaign.STATUS) == keys
    assert set(campaign.LINE_WORLD.values()) == set(campaign.WORLDS)
    assert set(campaign.CALIBRATED) <= JCT_TE_CALIBRATED_CY2024


def test_the_fiscal_year_rule(campaign):
    ty = {2025: 4.0, 2026: 8.0, 2027: 8.0, 2028: 12.0, 2029: 0.0, 2030: 0.0}
    assert campaign.fiscal_years(ty) == {
        2026: 7.0,
        2027: 8.0,
        2028: 11.0,
        2029: 3.0,
        2030: 0.0,
    }


def test_every_counterpart_resolves_to_one_claim(campaign):
    if not STAGED.exists():
        pytest.skip("counterparts not staged yet")
    index = {}
    for s in ingest_jct.tax_expenditure_scores():
        key = (s.metric.value, s.period, json.dumps(s.conditions, sort_keys=True))
        index.setdefault(key, []).append(s)
    rows = _rows(STAGED)
    assert len(rows) == 149
    seen = set()
    for row in rows:
        match = row["external_claim_match"]
        cond, policy = _normalize("jct", match)
        assert policy is None
        key = (match["metric"], match["period"], json.dumps(cond, sort_keys=True))
        assert len(index.get(key, [])) == 1, key
        claim = index[key][0]
        assert claim.claim_id() not in seen
        seen.add(claim.claim_id())
        line = claim.reform.reform["line"]
        assert row["run_id"] == "campaign-20261210-jct-tax-expenditures"
        assert (row["engine_version"], row["data_bundle"]) == (
            "2.2.1",
            "populace-us-2024-spm-20260915",
        )
        assert row["annotations"] and all(row["annotations"])
        if line in campaign.NO_WORLD:
            assert row["pe_value"] is None and row["status"] == "pe_gap"
            continue
        assert isinstance(row["pe_value"], float)
        reaches_2027 = claim.period_start is not None or claim.period >= 2027
        if line == "savers" and reaches_2027:
            assert row["status"] == "pe_gap"
        else:
            assert row["status"] == campaign.STATUS[line]
        assert any(a.startswith("Fiscal years:") for a in row["annotations"])
        if line in campaign.CALIBRATED:
            assert any(a.startswith("Not a clean holdout") for a in row["annotations"])


def test_window_totals_add_the_fiscal_years(campaign):
    if not (STAGED.exists() and RUN_LOG.exists()):
        pytest.skip("counterparts not staged yet")
    log = json.loads(RUN_LOG.read_text())
    for world, fy in log["fiscal_year_te"].items():
        ty = {int(y): v for y, v in log["tax_year_te"][world].items()}
        assert {int(y): v for y, v in fy.items()} == pytest.approx(
            campaign.fiscal_years(ty)
        )
        assert log["totals_2026_2030"][world] == pytest.approx(sum(fy.values()))
    totals = {
        r["external_claim_match"]["conditions"]["line"]: r["pe_value"]
        for r in _rows(STAGED)
        if r["external_claim_match"]["conditions"].get("window_kind") == "total"
        and r["pe_value"] is not None
    }
    assert len(totals) == 23
    by_label = {
        r["conditions"]["line"]: campaign.LINE_WORLD[r["line_key"]]
        for r in json.loads(EXTRACT.read_text())
        if r["line_key"] in campaign.LINE_WORLD
    }
    for label, value in totals.items():
        assert value == round(log["totals_2026_2030"][by_label[label]])


def test_every_annotation_has_a_basis_and_a_home(campaign, extract):
    spec = json.loads((SRC / "annotations.json").read_text())
    ids = [a["id"] for a in spec["annotations"]]
    assert len(ids) == len(set(ids))
    keys = {r["line_key"] for r in extract}
    allowed = (
        "GitHub issue",
        "GitHub pull request",
        "engine metadata",
        "measured",
        "sources/",
    )
    for a in spec["annotations"]:
        assert a["lines"] == "all" or set(a["lines"]) <= keys, a["id"]
        assert a.get("rows", "all") in ("all", "computed", "annual", "total")
        assert any(k in a["basis"] for k in allowed), a["id"]
