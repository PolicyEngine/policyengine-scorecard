"""JCT's tax expenditures, FY2026-2030 (JCX-56-26; jct-reform-scores lane):
every claim re-extracts from the vendored PDF, the committed extract is the
adapter's output, the PolicyEngine worlds encode the documented
neutralizations, and every staged counterpart resolves to exactly one
claim."""

import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from scorecard_db import ingest_jct
from scorecard_db.ingest_campaign import STAGED_US_20261210, _normalize
from scorecard_db.models import CalibrationRelationship, Metric
from scorecard_db.relationships import (
    JCT_TE_CALIBRATED_CY2024,
    JCT_TE_CHARITABLE_PARTS,
)

REPO = Path(__file__).resolve().parent.parent
SRC = REPO / "sources" / "jct-tax-expenditures-2026"
EXTRACT = REPO / "data" / "externals" / "jct-tax-expenditures-2026.json"
STAGED = STAGED_US_20261210 / "jct_tax_expenditures.jsonl"
RUN_LOG = (
    REPO / "pipeline" / "campaign_us" / "runs" / "jct_tax_expenditures__us-6.2.1.json"
)
POPULATIONS = (
    REPO / "data" / "populations.json",
    REPO / "app" / "public" / "data" / "populations.json",
)
URL = "https://www.jct.gov/publications/2026/jcx-56-26/"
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
# The eleven lines whose CY2024 JCX-48-24 value us-6.2.1 calibrates to
# (populace-us-2024-spm-20260915), typed here independently of
# scorecard_db/relationships.py; charitable_sum is the individual aggregate.
TARGET_LINES = {
    "salt",
    "medical",
    "charitable_sum",
    "mortgage",
    "qbid",
    "sehi",
    "hsa",
    "student_loan",
    "keogh",
    "trad_ira",
    "cdcc",
}
CHARITABLE_PARTS = {"charitable_education", "charitable_health", "charitable_other"}
# Footnote [2]'s outlay effects (printed page 34): the Individuals cells for
# FY2026-2030 and the printed 2026-30 total of the five staged lines, typed
# from raw/pages_layout.txt independently of the adapter, with the start of
# the row that carries the numbers.
OUTLAYS_PRINTED = {
    "tuition": (
        "Credits for tuition for post-secondary education",
        ("4.6", "4.5", "4.5", "4.4", "4.4", "22.4"),
    ),
    "cdcc": (
        "employer-provided child care",
        ("0.9", "1.0", "1.0", "1.0", "1.0", "4.9"),
    ),
    "ctc": (
        "Credit for children and other dependents",
        ("46.6", "45.7", "46.0", "45.7", "45.9", "229.9"),
    ),
    "ptc": ("exchanges", ("88.5", "68.9", "65.6", "70.0", "76.5", "369.5")),
    "eitc": (
        "Earned income credit",
        ("56.5", "56.7", "56.8", "56.8", "56.8", "283.6"),
    ),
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


def _usd(cell: str) -> float:
    """A printed cell in billions as dollars, independent of the adapter."""
    return float(Decimal(cell.replace(",", "")) * 1_000_000_000)


def _results_from_log():
    """The job results the run log keeps, with the engine metadata put back
    in the baseline job as the measure recorded it."""
    log = json.loads(RUN_LOG.read_text())
    results = {j["key"]: copy.deepcopy(j) for j in log["jobs"]}
    for record in log["engine_metadata"].values():
        key = "meta|" + json.dumps(record, sort_keys=True, default=str)
        results["baseline@2025"]["values"][key] = 1.0
    return log, results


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
            assert staged[year]["value"] == _usd(cell), (key, year)
        assert staged["total"]["value_verbatim"] == cells[10], key
        assert staged["total"]["value"] == _usd(cells[10]), key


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
    # every line row is its printed cell times a billion
    for r in lines:
        assert r["value"] == _usd(r["value_verbatim"]), (r["line_key"], r["period"])
    value = {
        (r["line_key"], "fy_span" in r["conditions"]): r["value"]
        for r in lines
        if r["period"] == 2026 or "fy_span" in r["conditions"]
    }
    for k, (fy2026, total) in PRINTED.items():
        assert value[(k, False)] == _usd(fy2026), k
        assert value[(k, True)] == _usd(total), k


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
    # all six, re-added here from the three lines' printed Individuals cells
    parts = ("charitable_education", "charitable_health", "charitable_other")
    cells = {
        (r["line_key"], r["period"]): Decimal(r["value_verbatim"])
        for r in extract
        if r["line_key"] in parts and "fy_span" not in r["conditions"]
    }
    for year in range(2026, 2031):
        want = sum(cells[(k, year)] for k in parts) * 1_000_000_000
        assert sums[(year, False)]["value"] == float(want), year
    assert sums[(2030, True)]["value"] == float(sum(cells.values()) * 1_000_000_000)
    assert len(cells) == 15
    assert [sums[(y, False)]["value"] / 1e9 for y in range(2026, 2031)] == (
        pytest.approx([73.6, 77.8, 80.8, 85.3, 89.2])
    )


def test_footnote_outlays_match_the_printed_footnote(extract):
    """Every row of the five lines carries footnote [2]'s six printed
    strings in order (30 copies, typed above), every other row none, and
    each note quotes them by fiscal year."""
    footnote = (SRC / "raw" / "pages_layout.txt").read_text()
    footnote = footnote.split("=== PDF page 36 ")[1].split("=== PDF page ")[0]
    copies = 0
    for key, (start, printed) in OUTLAYS_PRINTED.items():
        # the typed strings are the last six cells of that footnote row
        [row] = [
            line
            for line in footnote.splitlines()
            if line.strip().startswith(start + "...")
        ]
        assert tuple(row.split()[-6:]) == printed, key
    for r in extract:
        if r["line_key"] not in OUTLAYS_PRINTED:
            assert r["outlays_verbatim"] is None, r["line_key"]
            continue
        printed = OUTLAYS_PRINTED[r["line_key"]][1]
        got = tuple(r["outlays_verbatim"] or ())
        assert got == printed, (r["line_key"], r["period"])
        quoted = ", ".join(f"{o} (FY{y})" for y, o in zip(range(2026, 2031), printed))
        assert f"outlay effects of {quoted}; {printed[5]} over 2026-30." in r["note"]
        copies += 1
    assert copies == 30


def test_footnote_outlays_add_to_their_printed_totals(extract):
    """Footnote [2]'s outlays: five fiscal years that add to the printed
    2026-30 outlay, each below its line's cell, the total below the line's."""
    seen = set()
    for r in extract:
        outlays = r["outlays_verbatim"]
        if not outlays:
            continue
        seen.add(r["line_key"])
        assert len(outlays) == 6
        years = [Decimal(c) for c in outlays[:5]]
        assert abs(sum(years) - Decimal(outlays[5])) <= Decimal("0.2"), r["line_key"]
        if "fy_span" in r["conditions"]:
            assert 0 < _usd(outlays[5]) < r["value"], r["line_key"]
        else:
            o = years[r["period"] - 2026]
            assert 0 < float(o * 1_000_000_000) < r["value"], r["line_key"]
    assert seen == {"tuition", "cdcc", "ctc", "ptc", "eitc"}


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
    assert {s.publication.get("url") for s in scores} == {URL}
    windows = [s for s in scores if s.period_start is not None]
    assert len(windows) == 26
    assert {(s.period_start, s.period_end) for s in windows} == {(2026, 2030)}
    assert {s.conditions["window_kind"] for s in windows} == {"total"}
    assert {s.calibration_relationship for s in scores} == {
        CalibrationRelationship.HELD_OUT
    }
    assert JCT_TE_CALIBRATED_CY2024 == TARGET_LINES
    assert JCT_TE_CHARITABLE_PARTS == CHARITABLE_PARTS
    kinds = {"target": 0, "part": 0, "other": 0}
    for s in scores:
        line = s.reform.reform["line"]
        basis = s.publication["calibration_basis"]
        assert s.reform.reform["policy"] == "jct_tax_expenditure_repeal"
        if line in TARGET_LINES:
            kinds["target"] += 1
            assert "calibrates to this line's CY2024" in basis, line
        elif line in CHARITABLE_PARTS:
            kinds["part"] += 1
            assert "one aggregate" in basis and "this line's" not in basis, line
        else:
            kinds["other"] += 1
            assert "JCT tax-expenditure series" in basis, line
            assert "CY2024" not in basis, line
    assert kinds == {"target": 66, "part": 18, "other": 65}
    corporate = [
        s for s in scores if s.conditions["taxpayer"] == "corporations_and_individuals"
    ]
    assert len(corporate) == 3 and all(s.period_start for s in corporate)
    # one claim per line and fiscal year; the harvest's uniqueness gate passes
    assert len({s.claim_id() for s in ingest_jct.stage_scores()}) == 6771 + 149


def test_every_exported_claim_links_to_the_report():
    """The population feed and its app copy carry the JCX-56-26 URL on all
    149 claims (an adapter that wrote another key once left them empty)."""
    for path in POPULATIONS:
        rows = [
            r
            for r in json.loads(path.read_text())["rows"]
            if r["source"] == "jct"
            and r["conditions"].get("bill_version") == "JCX-56-26"
        ]
        assert len(rows) == 149, path
        assert {r["url"] for r in rows} == {URL}, path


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
    assert set(campaign.CALIBRATED) == TARGET_LINES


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
            assert row["annotations"][0].startswith("Not a clean holdout"), line
        else:
            assert not any(a.startswith("Not a clean") for a in row["annotations"])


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


def test_pe_values_recompute_from_the_logged_jobs(extract):
    """Every staged PE value, annual and 2026-30, recomputed here from the
    logged job totals: income tax net of the premium tax credit with the
    provision removed minus current law, FY_t = 0.25 TY_(t-1) + 0.75 TY_t,
    rounded to the dollar, and positive (revenue forgone) on every line."""
    if not (STAGED.exists() and RUN_LOG.exists()):
        pytest.skip("counterparts not staged yet")
    log = json.loads(RUN_LOG.read_text())
    jobs = {j["key"]: j["values"] for j in log["jobs"]}
    world = {
        "charitable_sum": "charitable",
        **{
            k: k
            for k in (
                "salt mortgage medical qbid sehi hsa student_loan keogh trad_ira "
                "cdcc tips overtime vehicle seniors ctc eitc ptc ss addl_std "
                "tuition savers reduced_rates"
            ).split()
        },
    }

    def te(w, y):
        key = "income_tax_excluding_ptc"
        return jobs[f"{w}@{y}"][key] - jobs[f"baseline@{y}"][key]

    line_key = {
        (r["conditions"]["line"], r["row_kind"]): r["line_key"] for r in extract
    }
    nulls = values = 0
    for row in _rows(STAGED):
        m = row["external_claim_match"]
        key = line_key[(m["conditions"]["line"], m["conditions"]["row_kind"])]
        if key in CHARITABLE_PARTS:
            assert row["pe_value"] is None
            nulls += 1
            continue
        w = world[key]
        fy = {t: 0.25 * te(w, t - 1) + 0.75 * te(w, t) for t in range(2026, 2031)}
        if m["conditions"].get("window_kind") == "total":
            want = sum(fy.values())
        else:
            want = fy[m["period"]]
        assert row["pe_value"] == float(round(want)), (key, m["period"])
        assert row["pe_value"] > 0, (key, m["period"])
        values += 1
    assert (nulls, values) == (18, 131)


def test_assembly_reproduces_the_staged_rows_in_any_input_order(campaign):
    """The run log's jobs reassemble into the committed rows and, field for
    field, the committed run log (bar the Modal block the CLI adds). The same
    results in reverse order, or with the engine metadata in all six
    baseline jobs as the run recorded it, give the same rows and log."""
    if not (STAGED.exists() and RUN_LOG.exists()):
        pytest.skip("counterparts not staged yet")
    log, results = _results_from_log()
    rows, meta = campaign.assemble(results)
    assert rows == _rows(STAGED)
    assert json.loads(json.dumps(meta)) == {
        k: v for k, v in log.items() if k != "modal"
    }
    assert [j["key"] for j in meta["jobs"]] == [j["key"] for j in campaign.jobs()]
    again = campaign.assemble(dict(reversed(list(results.items()))))
    assert again == (rows, meta)
    every = copy.deepcopy(results)
    records = {
        k: 1.0 for k in results["baseline@2025"]["values"] if k.startswith("meta|")
    }
    for y in campaign.TAX_YEARS:
        every[f"baseline@{y}"]["values"].update(records)
    assert campaign.assemble(every) == (rows, meta)
    assert campaign.assemble(dict(reversed(list(every.items())))) == (rows, meta)


def test_assembly_stops_on_a_stale_or_changed_job(campaign):
    if not RUN_LOG.exists():
        pytest.skip("counterparts not staged yet")
    _, results = _results_from_log()
    period = "2025-01-01.2100-12-31"
    cases = []
    bad = copy.deepcopy(results)
    bad["salt@2026"]["reform"]["gov.abolitions.eitc"] = {period: True}
    cases.append((bad, "saved reform differs"))
    bad = copy.deepcopy(results)
    bad["hsa@2027"]["inputs_set"] = []
    cases.append((bad, "inputs"))
    bad = copy.deepcopy(results)
    del bad["eitc@2026"]["finished_at"]
    cases.append((bad, "no finish time"))
    bad = copy.deepcopy(results)
    del bad["ptc@2030"]
    cases.append((bad, "missing"))
    bad = copy.deepcopy(results)
    bad["baseline@2026"]["values"]["income_tax"] += 2.0  # two dollars off
    cases.append((bad, "logged"))
    bad = copy.deepcopy(results)
    bad["salt@2026"]["key"] = "salt@2025"  # a job saved under another's key
    cases.append((bad, "saved under key"))
    bad = copy.deepcopy(results)
    bad["salt@2026"]["bundle"]["bundle_id"] = "us-6.2.0"
    cases.append((bad, "bundle record"))
    # a second baseline job recording the SALT deduction under another label
    bad = copy.deepcopy(results)
    for k in results["baseline@2025"]["values"]:
        if k.startswith("meta|"):
            record = json.loads(k[len("meta|") :])
            if record["name"] == "salt_deduction":
                record["label"] = "State and local tax deduction (edited)"
            key = "meta|" + json.dumps(record, sort_keys=True, default=str)
            bad["baseline@2026"]["values"][key] = 1.0
    cases.append((bad, "conflicting engine metadata"))
    cases.append((dict(reversed(list(bad.items()))), "conflicting engine metadata"))
    for bad, match in cases:
        with pytest.raises(RuntimeError, match=match):
            campaign.assemble(bad)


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
        "policyengine-us 2.2.1 source",
    )
    for a in spec["annotations"]:
        assert a["lines"] == "all" or set(a["lines"]) <= keys, a["id"]
        assert a.get("rows", "all") in ("all", "computed", "annual", "total")
        assert any(k in a["basis"] for k in allowed), a["id"]
