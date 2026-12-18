"""Adapter: CBO, "Options for Reducing the Deficit: 2027 to 2036"
(publication 62259, December 2026) -> tidy rows (lane cbo-budget-options).

Input (raw/):
    62259-budget-options.pdf
        the report as published (107 pages), pinned by sha256 in source.json
    pages_layout.txt
        ``pdftotext -layout`` (poppler 26.11.0) of the thirteen PDF pages the
        rows and annotations cite, each under a ``=== PDF page N (printed
        page M) ===`` header; pinned by sha256. tests/test_cbo_budget_options.py
        re-extracts the pages from the PDF and compares, where pdftotext is
        installed, and re-reads every claimed number from the PDF with pypdf.
Output: data/externals/cbo-budget-options-2026.json

Rows: the budget tables of nine options, every alternative, every printed
cell: fiscal years 2027-2036 and the printed 2027-2031 and 2027-2036
totals. 20 alternatives x 12 cells = 240 rows.

    Option 16 (mandatory spending; 1 alternative)  "Change in mandatory outlays"
    Option 37 (revenues; 3)  Option 38 (3)  Option 39 (2)  Option 40 (4)
    Option 42 (2)  Option 45 (1)  Option 48 (2)  Option 49 (2)
        all "Decrease (-) in the deficit"

Values are billions of dollars exactly as printed, with the sign the table
prints: the report's notes page says "negative numbers for outlays and
positive numbers for revenues reduce the deficit", so a negative value in a
"Decrease (-) in the deficit" row is a deficit reduction and a negative
value in a "Change in mandatory outlays" row is lower spending. ``row``
carries the table's row label verbatim, ``alternative`` the alternative's
label verbatim (the option title where the table has a single row), and
``period`` the fiscal year or the printed window.

QC (any failure raises):
  1. the PDF and the extract match their source.json digests
  2. each page carries the option's header ("Option N—Revenues" or
     "Option N—Mandatory Spending"), its title, and the column header
     "Total / 2027– 2027– / Billions of dollars 2027 ... 2036 2031 2036"
  3. the table's label text, joined in reading order, is exactly the
     expected labels (the row label, then each alternative's label, with
     option 49's footnote marker "a"), and it has one numeric row of twelve
     cells per alternative
  4. every cell is printed to one decimal; the ten years add to the printed
     2027-2036 total within 0.55 and the first five to the 2027-2031 total
     within 0.30 (each cell rounds to the nearest 0.1: the report's notes
     page, "may not add up to totals because of rounding")
  5. the "Data source" and effective-date lines under each table, and the
     table notes the rows carry, are printed as expected

Run (stdlib only):
    python3 sources/cbo-budget-options-2026/adapter.py
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
OUT = HERE.parent.parent / "data" / "externals" / "cbo-budget-options-2026.json"
PDF = RAW / "62259-budget-options.pdf"
PAGES = RAW / "pages_layout.txt"

DEFICIT_ROW = "Decrease (-) in the deficit"
OUTLAY_ROW = "Change in mandatory outlays"
JCT = "Data source: Staff of the Joint Committee on Taxation."
YEARS = tuple(range(2027, 2037))
WINDOWS = ("2027-2031", "2027-2036")
EXPECTED_ROWS = 240

# Table order within each option, labels verbatim from the rendered pages.
# "marker" is a footnote marker printed after the label.
OPTIONS = (
    {
        "option": 16,
        "pdf_page": 33,
        "category": "Mandatory Spending",
        "title": "Eliminate Subsidies for Certain Meals in the National School "
        "Lunch, School Breakfast, and Child and Adult Care Food Programs",
        "row": OUTLAY_ROW,
        "alternatives": (None,),
        "data_source": "Data source: Congressional Budget Office.",
        "effective": "July 2027",
        "notes": (),
    },
    {
        "option": 37,
        "pdf_page": 55,
        "category": "Revenues",
        "title": "Increase Individual Income Tax Rates on Ordinary Income",
        "row": DEFICIT_ROW,
        "alternatives": (
            "Raise tax rates on ordinary income in all tax brackets by 2 "
            "percentage points",
            "Raise tax rates on ordinary income in the four highest tax "
            "brackets by 2 percentage points",
            "Raise tax rates on ordinary income in the two highest tax "
            "brackets by 2 percentage points",
        ),
        "data_source": JCT,
        "effective": "January 2027",
        "notes": (),
    },
    {
        "option": 38,
        "pdf_page": 56,
        "category": "Revenues",
        "title": "Impose a Surtax on Individuals’ Adjusted Gross Income",
        "row": DEFICIT_ROW,
        "alternatives": (
            "Impose a surtax of 2 percentage points on AGI above $20,000 for "
            "single filers and $40,000 for joint filers",
            "Impose a surtax of 2 percentage points on AGI above $100,000 for "
            "single filers and $200,000 for joint filers",
            "Impose a surtax of 2 percentage points on AGI above $300,000 for "
            "single filers and $600,000 for joint filers",
        ),
        "data_source": JCT,
        "effective": "January 2027",
        "notes": (),
    },
    {
        "option": 39,
        "pdf_page": 57,
        "category": "Revenues",
        "title": "Eliminate or Modify Head-of-Household Filing Status",
        "row": DEFICIT_ROW,
        "alternatives": (
            "Eliminate head-of-household filing status",
            "Limit head-of-household filing status to unmarried people with "
            "a qualifying child under age 17",
        ),
        "data_source": JCT,
        "effective": "January 2027",
        "notes": (),
    },
    {
        "option": 40,
        "pdf_page": 58,
        "category": "Revenues",
        "title": "Eliminate or Limit Itemized Deductions",
        "row": DEFICIT_ROW,
        "alternatives": (
            "Eliminate itemized deductions",
            "Eliminate itemized deductions and close the PTE SALT workaround",
            "Limit the tax benefit of itemized deductions to 22 percent of "
            "their total value",
            "Limit the tax benefit of itemized deductions to 22 percent of "
            "their total value and close the PTE SALT workaround",
        ),
        "data_source": JCT,
        "effective": "January 2027",
        "notes": (
            "PTE = pass-through business entity; SALT = state and local taxes.",
        ),
    },
    {
        "option": 42,
        "pdf_page": 61,
        "category": "Revenues",
        "title": "Eliminate Certain Tax Preferences for Education Expenses",
        "row": DEFICIT_ROW,
        "alternatives": (
            "Eliminate the AOTC and the Lifetime Learning Credit",
            "Phase out the deduction for student loan interest payments and "
            "eliminate the AOTC and the Lifetime Learning Credit",
        ),
        "data_source": JCT,
        "effective": "January 2027",
        "notes": ("AOTC = American Opportunity Tax Credit.",),
    },
    {
        "option": 45,
        "pdf_page": 65,
        "category": "Revenues",
        "title": "Increase the Tax Rates on Long-Term Capital Gains and "
        "Qualified Dividends",
        "row": DEFICIT_ROW,
        "alternatives": (None,),
        "data_source": JCT,
        "effective": "January 2027",
        "notes": (),
    },
    {
        "option": 48,
        "pdf_page": 68,
        "category": "Revenues",
        "title": "Impose a New Payroll Tax",
        "row": DEFICIT_ROW,
        "alternatives": (
            "Impose a payroll tax of 2 percent on all earnings",
            "Impose a payroll tax of 2 percent on all compensation",
        ),
        "data_source": JCT,
        "effective": "January 2027",
        "notes": (),
    },
    {
        "option": 49,
        "pdf_page": 69,
        "category": "Revenues",
        "title": "Subject All Earnings to the Social Security Payroll Tax",
        "row": DEFICIT_ROW,
        "alternatives": (
            "Do not provide additional benefits on earnings above the taxable "
            "maximum",
            ("Provide benefits on all taxed earnings", "a"),
        ),
        "data_source": "Data sources: Congressional Budget Office; staff of the "
        "Joint Committee on Taxation.",
        "effective": "January 2027",
        "notes": (
            "An offset to reflect reduced income and payroll taxes has been "
            "applied to the estimates in this table.",
            "This option would increase receipts from Social Security payroll "
            "taxes (which would be off-budget). That increase would be offset "
            "in part by a reduction in individual income tax revenues (which "
            "would be on-budget).",
        ),
        "footnotes": {
            "a": "Estimates include increased outlays for additional payments "
            "of Social Security benefits; that spending is classified as "
            "off-budget.",
        },
    },
)

_CELL = r"-?\d{1,3}(?:,\d{3})*\.\d"
_NUMERIC = re.compile(rf"^(.*?)\s*((?:{_CELL}\s+){{11}}{_CELL})\s*$")
_HEADER = re.compile(r"^\s*Option (\d+)\s*—\s*(Revenues|Mandatory Spending)\b")
_PAGE = re.compile(r"^=== PDF page (\d+) \((?:printed page (\d+)|front matter)\) ===$")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _norm(text: str) -> str:
    return " ".join(text.split())


def check_digests() -> None:
    recorded = json.loads((HERE / "source.json").read_text())["raw_sha256"]
    for name, digest in recorded.items():
        got = _sha256(RAW / name)
        if got != digest:
            raise ValueError(f"{name}: sha256 {got} != recorded {digest}")


def pages(text: str | None = None) -> dict[int, dict]:
    """{pdf page: {"printed": int | None, "body": str}} from the extract."""
    text = PAGES.read_text(encoding="utf-8") if text is None else text
    out = {}
    for chunk in text.split("=== PDF page ")[1:]:
        header, body = chunk.split("===\n", 1)
        m = _PAGE.match(f"=== PDF page {header}===")
        if not m:
            raise ValueError(f"bad page header {header!r}")
        out[int(m.group(1))] = {
            "printed": int(m.group(2)) if m.group(2) else None,
            "body": body,
        }
    return out


def _label(alt) -> tuple[str, str]:
    """(label, footnote marker)."""
    if isinstance(alt, tuple):
        return alt
    return alt, ""


def parse_table(spec: dict, body: str) -> list[list[str]]:
    """The option's numeric rows (twelve printed cells each), after QC 2, 3
    and 5 on the page."""
    lines = body.splitlines()
    option = spec["option"]
    head = [i for i, line in enumerate(lines) if _HEADER.match(line)]
    if len(head) != 1:
        raise ValueError(f"option {option}: {len(head)} option headers")
    m = _HEADER.match(lines[head[0]])
    if (int(m.group(1)), m.group(2)) != (option, spec["category"]):
        raise ValueError(f"option {option}: header {lines[head[0]].strip()!r}")
    cols = [i for i, line in enumerate(lines) if "Billions of dollars" in line]
    if len(cols) != 1 or cols[0] < head[0]:
        raise ValueError(f"option {option}: column header not found once")
    c = cols[0]
    if _norm(" ".join(lines[head[0] + 1 : c])).find(_norm(spec["title"])) < 0:
        raise ValueError(f"option {option}: title not printed")
    years = lines[c].split("Billions of dollars", 1)[1].split()
    if years != [*map(str, YEARS), "2031", "2036"]:
        raise ValueError(f"option {option}: column years {years}")
    above = [line.strip() for line in lines[head[0] + 1 : c] if line.strip()]
    if above[-2:] != ["Total", "2027– 2027–"] and _norm(" ".join(above[-2:])) != (
        "Total 2027– 2027–"
    ):
        raise ValueError(f"option {option}: total header {above[-2:]}")

    fragments, numeric, end = [], [], None
    for i in range(c + 1, len(lines)):
        line = lines[i].strip()
        if line.startswith("Data source"):
            end = i
            break
        if not line:
            continue
        hit = _NUMERIC.match(line)
        if hit:
            if hit.group(1):
                fragments.append(hit.group(1))
            numeric.append(hit.group(2).split())
        else:
            fragments.append(line)
    if end is None:
        raise ValueError(f"option {option}: no data-source line")

    single = spec["alternatives"] == (None,)
    expected = [spec["row"]]
    if not single:
        expected += ["".join(_label(a)) for a in spec["alternatives"]]
    if _norm(" ".join(fragments)) != _norm(" ".join(expected)):
        raise ValueError(
            f"option {option}: labels {' '.join(fragments)!r} != "
            f"{' '.join(expected)!r}"
        )
    if len(numeric) != len(spec["alternatives"]):
        raise ValueError(f"option {option}: {len(numeric)} numeric rows")

    if lines[end].strip() != spec["data_source"]:
        raise ValueError(f"option {option}: {lines[end].strip()!r}")
    effective = next(line.strip() for line in lines[end + 1 :] if line.strip())
    if effective != f"This option would take effect in {spec['effective']}.":
        raise ValueError(f"option {option}: {effective!r}")
    flat = _norm(body)
    for note in (*spec["notes"], *spec.get("footnotes", {}).values()):
        if _norm(note) not in flat:
            raise ValueError(f"option {option}: note not printed: {note!r}")
    return numeric


def _value(cell: str) -> float:
    return float(cell.replace(",", ""))


def tidy(spec: dict, page: dict, numeric: list[list[str]]) -> list[dict]:
    rows = []
    for k, (alt, cells) in enumerate(zip(spec["alternatives"], numeric), 1):
        label, marker = _label(alt) if alt else (spec["title"], "")
        values = [_value(c) for c in cells]
        ten, five = sum(values[:10]), sum(values[:5])
        if abs(ten - values[11]) > 0.55 or abs(five - values[10]) > 0.30:
            raise ValueError(
                f"option {spec['option']} alternative {k}: years add to "
                f"{five:.1f} / {ten:.1f}, printed {cells[10]} / {cells[11]}"
            )
        periods = [*map(str, YEARS), *WINDOWS]
        for period, cell, value in zip(periods, cells, values):
            row = {
                "option": spec["option"],
                "option_title": spec["title"],
                "category": spec["category"],
                "alternative_index": k,
                "alternative": label,
                "single_row": alt is None,
                "row": spec["row"],
                "period": period,
                "value": value,
                "value_verbatim": cell,
                "unit": "usd_billion",
                "data_source": spec["data_source"],
                "effective": spec["effective"],
                "pdf_page": spec["pdf_page"],
                "printed_page": page["printed"],
            }
            notes = list(spec["notes"])
            if marker:
                row["footnote_marker"] = marker
                notes.append(f"{marker}. {spec['footnotes'][marker]}")
            if notes:
                row["table_notes"] = notes
            rows.append(row)
    return rows


def parse(text: str | None = None) -> list[dict]:
    by_page = pages(text)
    rows = []
    for spec in OPTIONS:
        page = by_page[spec["pdf_page"]]
        if page["printed"] != spec["pdf_page"] - 6:
            raise ValueError(f"option {spec['option']}: printed page mismatch")
        rows += tidy(spec, page, parse_table(spec, page["body"]))
    if len(rows) != EXPECTED_ROWS:
        raise ValueError(f"{len(rows)} rows, want {EXPECTED_ROWS}")
    return rows


def run() -> list[dict]:
    check_digests()
    rows = parse()
    OUT.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    return rows


if __name__ == "__main__":
    print(f"wrote {len(run())} rows to {OUT}")
