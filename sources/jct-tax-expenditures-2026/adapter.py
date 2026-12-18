"""Adapter: Joint Committee on Taxation, "Estimates of Federal Tax
Expenditures for Fiscal Years 2026-2030" (JCX-56-26, 8 December 2026),
Table 1 -> tidy claims (lane jct-reform-scores).

Input (raw/):
    x-56-26.pdf
        the report as published (45 pages), pinned by sha256 in source.json
    pages_layout.txt
        ``pdftotext -layout`` (poppler 26.11.0) of the eighteen PDF pages the
        claims and notes cite, each under a ``=== PDF page N (printed page
        M) ===`` header; pinned by sha256. tests/test_jct_tax_expenditures.py
        re-extracts every page from the PDF and compares, where pdftotext is
        installed.
Output: data/externals/jct-tax-expenditures-2026.json

Rows: 25 lines of Table 1 ("Tax Expenditure Estimates By Budget Function,
Fiscal Years 2026 - 2030", printed pages 25-33, billions of dollars): 22
individual income tax lines PolicyEngine prices one repeal at a time, and
the three charitable lines, which it prices only together, as one joint
repeal of its two charitable deductions
(pipeline/campaign_us/jct_tax_expenditures.py). For each line: the
Individuals cell of each fiscal year 2026-2030, and the printed "Total
2026-30", which adds the Corporations cells where a line has any (here only
the three charitable lines, so their totals carry taxpayer
"corporations_and_individuals"). A "---" cell is not staged: the report
does not define it, and the harvest convention
(sources/harvest-2026-08-02/jct/NOTES.md) never stages "---", "--" or
"[n]" markers. It counts as zero in the checksum. 118 annual cells and 25
totals: 143 published claims.

Plus 6 adapter-derived claims, row_kind "sum_of_lines": the three
charitable lines' Individuals cells added for each fiscal year, and their
fifteen Individuals cells added for 2026-2030 (the printed charitable
totals include corporations). They exist because PolicyEngine's two
charitable deductions (for itemizers and, from TY2026, non-itemizers) do
not split by donee, so it compares one joint repeal of both with this sum;
value_verbatim spells out the addition. 149 rows in all.

Values are the verbatim cell x 1e9, computed in decimal arithmetic so
59.1 becomes exactly 59,100,000,000. Periods are fiscal years, as printed.
Positive = revenue loss (a tax expenditure).

QC (any failure raises):
  1. the PDF and the extract match their source.json digests
  2. every line is found exactly once on its cited page; its label matches
     verbatim across its printed lines (parent heading included); its row
     carries 11 cells (5 Corporations, 5 Individuals, the total)
  3. each line sits under its budget-function heading
  4. Corporations + Individuals = the printed total within 0.2 for every
     line (Table 1 note: "Details may not add to totals due to rounding")
  5. the four OBBBA deductions read "---" in FY2030 and their FY2029 is a
     quarter of FY2028 (ratio 0.2 to 0.3), and the saver's credit reads
     "---" from FY2028: the fiscal-year timing the PE family's conversion
     relies on (FY_t = 0.25 x TY_t-1 + 0.75 x TY_t)
  6. footnote [2]'s outlay effects parse for the five lines staged here
     that carry the [2] marker, and each is below the line's own value
  7. each of those five printed outlay totals is within 0.2 of its five
     fiscal years added, and below the line's printed total

Run (stdlib only):
    python3 sources/jct-tax-expenditures-2026/adapter.py
"""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
REPO = HERE.parent.parent
OUT = REPO / "data" / "externals" / "jct-tax-expenditures-2026.json"
PDF = RAW / "x-56-26.pdf"
PAGES = RAW / "pages_layout.txt"

JCX = "JCX-56-26"
YEARS = (2026, 2027, 2028, 2029, 2030)
SPAN = "2026-2030"
PRINTED_OFFSET = 2  # printed page = PDF page - 2 (cover and contents)
TABLE_PAGES = tuple(range(27, 36))
FOOTNOTE_PAGE = 36
CHECKSUM_TOL = Decimal("0.2")
EXPECTED_ROWS = 149

PUBLICATION = {
    "title": "Estimates of Federal Tax Expenditures for Fiscal Years 2026-2030",
    "jcx": JCX,
    "date": "2026-12-08",
    "table": "Table 1.--Tax Expenditure Estimates By Budget Function, Fiscal "
    "Years 2026 - 2030 [1] (Billions of Dollars)",
    "law_through": "2026-09-30",
    "baseline": "February 2026 CBO revenue baseline",
    "url": "https://www.jct.gov/publications/2026/jcx-56-26/",
    "raw": "sources/jct-tax-expenditures-2026/raw/x-56-26.pdf",
}

# Table 1's budget-function headings that occur on PDF pages 27-35.
FUNCTIONS = (
    "Agriculture",
    "Commerce and Housing",
    "Transportation",
    "Community and Regional Development",
    "Education, Training, Employment, and Social Services",
    "Health",
    "Income Security",
    "Social Security and Railroad Retirement",
    "Veterans' Benefits and Services",
    "General Government",
    "Interest",
)

# key -> (PDF page, budget function, parent sub-heading or None, the label's
# printed lines). Keys are the PE family's world names.
LINES = {
    "reduced_rates": (
        27,
        "Commerce and Housing",
        None,
        ("Reduced rates of tax on dividends and long-term capital gains",),
    ),
    "tips": (27, "Commerce and Housing", None, ("Deduction for tips",)),
    "overtime": (27, "Commerce and Housing", None, ("Deduction for overtime pay",)),
    "mortgage": (
        27,
        "Commerce and Housing",
        None,
        ("Deduction for mortgage interest on owner-occupied", "residences"),
    ),
    "qbid": (
        28,
        "Commerce and Housing",
        None,
        ("Deduction for qualified business income",),
    ),
    "vehicle": (
        29,
        "Commerce and Housing",
        None,
        ("Deduction for interest on personal vehicle loans",),
    ),
    "tuition": (
        30,
        "Education, Training, Employment, and Social Services",
        None,
        ("Credits for tuition for post-secondary education [2]",),
    ),
    "charitable_education": (
        31,
        "Education, Training, Employment, and Social Services",
        None,
        ("Deduction for charitable contributions to educational", "institutions"),
    ),
    "student_loan": (
        31,
        "Education, Training, Employment, and Social Services",
        None,
        ("Deduction for interest on student loans",),
    ),
    "cdcc": (
        32,
        "Education, Training, Employment, and Social Services",
        None,
        (
            "Credit for child and dependent care and exclusion of",
            "employer-provided child care [2][11]",
        ),
    ),
    "ctc": (
        32,
        "Education, Training, Employment, and Social Services",
        None,
        ("Credit for children and other dependents [2]",),
    ),
    "charitable_other": (
        32,
        "Education, Training, Employment, and Social Services",
        None,
        (
            "Deduction for charitable contributions, other than for",
            "education and health [12]",
        ),
    ),
    "ptc": (
        32,
        "Health",
        None,
        ("Subsidies for insurance purchased through health benefit", "exchanges [2]"),
    ),
    "sehi": (
        33,
        "Health",
        None,
        (
            "Deduction for health insurance premiums and long-term",
            "care insurance premiums by the self-employed",
        ),
    ),
    "charitable_health": (
        33,
        "Health",
        None,
        ("Deduction for charitable contributions to health", "organizations"),
    ),
    "medical": (
        33,
        "Health",
        None,
        ("Deduction for medical expenses and long-term care", "expenses"),
    ),
    "hsa": (33, "Health", None, ("Health savings accounts [14]",)),
    "savers": (
        33,
        "Income Security",
        None,
        (
            "Credit for certain individuals for elective deferrals and IRA",
            "contributions",
        ),
    ),
    "eitc": (33, "Income Security", None, ("Earned income credit [2]",)),
    "addl_std": (
        33,
        "Income Security",
        None,
        ("Additional standard deduction for the blind and the elderly",),
    ),
    "seniors": (33, "Income Security", None, ("Enhanced deduction for seniors",)),
    "keogh": (
        34,
        "Income Security",
        "Net exclusion of pension contributions and earnings:",
        (
            "Plans covering partners and sole proprietors (sometimes",
            'referred to as "Keogh plans")',
        ),
    ),
    "trad_ira": (
        34,
        "Income Security",
        "Individual retirement arrangements:",
        ("Traditional IRAs",),
    ),
    "ss": (
        34,
        "Social Security and Railroad Retirement",
        None,
        ("Exclusion of untaxed Social Security and railroad retirement", "benefits"),
    ),
    "salt": (
        35,
        "General Government",
        None,
        ("Deduction of nonbusiness State and local government", "taxes"),
    ),
}
CHARITABLE = ("charitable_education", "charitable_health", "charitable_other")
OBBBA = ("tips", "overtime", "vehicle", "seniors")
# Footnote [2] outlay rows (printed page 34) for the lines staged here.
OUTLAYS = {
    "tuition": ("Credits for tuition for post-secondary education",),
    "cdcc": (
        "Credit for child and dependent care and exclusion of",
        "employer-provided child care",
    ),
    "ctc": ("Credit for children and other dependents",),
    "ptc": ("Subsidies for insurance purchased through health benefit", "exchanges"),
    "eitc": ("Earned income credit",),
}

_CELL = re.compile(r"\[\d+\]|---|-?\d{1,3}(?:,\d{3})*\.\d")
_LEADER = re.compile(r"\.{3,}")
_PAGE_NUMBER = re.compile(r"^\d{1,2}\s{2,}")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pages() -> dict[int, list[str]]:
    """PDF page -> its extract lines, each stripped, with a rotated printed
    page number that pdftotext glues to a row's start removed."""
    out = {}
    for chunk in PAGES.read_text().split("=== PDF page ")[1:]:
        header, body = chunk.split("===\n", 1)
        out[int(header.split()[0])] = [
            _PAGE_NUMBER.sub("", line.strip()) for line in body.splitlines()
        ]
    return out


def label(key: str) -> str:
    _, _, parent, printed = LINES[key]
    return " ".join(([parent] if parent else []) + list(printed))


def find_row(lines: list[str], printed: tuple, parent: str | None = None) -> list:
    """The 11 cells of the one row whose label is ``printed`` (its lines in
    order, the last ending in dot leaders) under ``parent`` if given."""
    hits = []
    for i, line in enumerate(lines):
        m = _LEADER.search(line)
        if not m or line[: m.start()].rstrip() != printed[-1]:
            continue
        first = i - (len(printed) - 1)
        if first < 0 or list(lines[first:i]) != list(printed[:-1]):
            continue
        if parent is not None and (first == 0 or lines[first - 1] != parent):
            continue
        hits.append(_CELL.findall(line[m.end() :]))
    if len(hits) != 1:
        raise ValueError(f"{printed!r}: {len(hits)} rows found, want 1")
    cells = hits[0]
    if len(cells) != 11:
        raise ValueError(f"{printed!r}: {len(cells)} cells, want 11: {cells}")
    return cells


def number(cell: str) -> Decimal | None:
    """A numeric cell's value in billions; None for "---"."""
    if cell == "---":
        return None
    if cell.startswith("["):
        raise ValueError(f"unexpected footnote cell {cell}")
    return Decimal(cell.replace(",", ""))


def functions_of(text: dict[int, list[str]]) -> dict[str, str]:
    """Each line's budget function: the last heading above its row."""
    found = {}
    current = None
    for page in TABLE_PAGES:
        lines = text[page]
        for i, line in enumerate(lines):
            if line in FUNCTIONS:
                current = line
                continue
            m = _LEADER.search(line)
            if not m:
                continue
            for key, (p, _, parent, printed) in LINES.items():
                if p != page or line[: m.start()].rstrip() != printed[-1]:
                    continue
                first = i - (len(printed) - 1)
                if list(lines[first:i]) != list(printed[:-1]):
                    continue
                if parent is not None and lines[first - 1] != parent:
                    continue
                found[key] = current
    return found


def parse() -> dict[str, dict]:
    """Every line's cells, QC'd (checks 2-7)."""
    text = pages()
    out = {}
    for key, (page, _, parent, printed) in LINES.items():
        cells = find_row(text[page], printed, parent)
        out[key] = {
            "corporations": [number(c) for c in cells[:5]],
            "individuals": [number(c) for c in cells[5:10]],
            "total": number(cells[10]),
            "verbatim": cells,
        }
    # 3. budget functions
    functions = functions_of(text)
    for key, (_, function, _, _) in LINES.items():
        if functions.get(key) != function:
            raise ValueError(f"{key}: under {functions.get(key)!r}, want {function!r}")
    # 4. checksum
    for key, row in out.items():
        added = sum(
            (v for v in row["corporations"] + row["individuals"] if v is not None),
            Decimal(0),
        )
        if abs(added - row["total"]) > CHECKSUM_TOL:
            raise ValueError(f"{key}: cells add to {added}, total {row['total']}")
        row["checksum_gap"] = added - row["total"]
    # 5. fiscal-year timing of the provisions that end
    for key in OBBBA:
        ind = out[key]["individuals"]
        if ind[4] is not None:
            raise ValueError(f"{key}: FY2030 = {ind[4]}, want ---")
        ratio = ind[3] / ind[2]
        if not Decimal("0.2") <= ratio <= Decimal("0.3"):
            raise ValueError(f"{key}: FY2029/FY2028 = {ratio}")
    if out["savers"]["individuals"][2:] != [None, None, None]:
        raise ValueError("savers: FY2028-2030 should read ---")
    # 6. footnote [2] outlays
    for key, printed in OUTLAYS.items():
        cells = find_row(text[FOOTNOTE_PAGE], printed)
        outlay = [number(c) for c in cells[5:10]]
        for o, v in zip(outlay, out[key]["individuals"]):
            if o is None or v is None or not 0 < o < v:
                raise ValueError(f"{key}: outlay {o} vs line {v}")
        # 7. the printed outlay total adds the five years and is below the
        # line's printed total
        total = number(cells[10])
        added = sum(outlay, Decimal(0))
        if total is None or abs(added - total) > CHECKSUM_TOL:
            raise ValueError(f"{key}: outlays add to {added}, total {total}")
        if not 0 < total < out[key]["total"]:
            raise ValueError(f"{key}: outlay total {total} vs line {out[key]['total']}")
        out[key]["outlays"] = outlay
        out[key]["outlays_verbatim"] = cells[5:]
    return out


def _usd(billions: Decimal) -> float:
    return float(int(billions * 10**9))


def tidy(parsed: dict[str, dict]) -> list[dict]:
    rows = []
    for key, (page, function, _, _) in LINES.items():
        row = parsed[key]
        corp_any = any(v is not None for v in row["corporations"])
        location = {
            "pdf_page": page,
            "printed_page": page - PRINTED_OFFSET,
            "budget_function": function,
        }
        note = "Table 1 cell in billions of USD; value = verbatim x 1e9."
        if "outlays" in row:
            note += (
                " Footnote [2]: the estimate includes outlay effects of "
                + ", ".join(
                    f"{o} (FY{y})" for y, o in zip(YEARS, row["outlays_verbatim"])
                )
                + f"; {row['outlays_verbatim'][5]} over 2026-30."
            )
        for year, value, verbatim in zip(
            YEARS, row["individuals"], row["verbatim"][5:10]
        ):
            if value is None:
                continue
            rows.append(
                _row(
                    key,
                    year,
                    value,
                    verbatim,
                    "line",
                    "individuals",
                    None,
                    f"Individuals {year}",
                    location,
                    note,
                    outlays=row.get("outlays_verbatim"),
                )
            )
        taxpayer = "corporations_and_individuals" if corp_any else "individuals"
        total_note = note
        if corp_any:
            total_note += (
                " The printed total adds the Corporations cells ("
                + ", ".join(row["verbatim"][:5])
                + ")."
            )
        rows.append(
            _row(
                key,
                YEARS[-1],
                row["total"],
                row["verbatim"][10],
                "line",
                taxpayer,
                SPAN,
                "Total 2026-30",
                location,
                total_note,
                outlays=row.get("outlays_verbatim"),
            )
        )
    # Derived: the three charitable lines' Individuals cells, added.
    labels = [label(k) for k in CHARITABLE]
    sum_label = "Sum of three Table 1 lines: " + "; ".join(labels)
    location = {
        "pdf_page": [LINES[k][0] for k in CHARITABLE],
        "printed_page": [LINES[k][0] - PRINTED_OFFSET for k in CHARITABLE],
        "budget_function": [LINES[k][1] for k in CHARITABLE],
    }
    note = (
        "Adapter-derived, not printed: the Individuals cells of the three "
        "charitable lines added (decimal arithmetic). PolicyEngine's two "
        "charitable deductions (itemizers and, from TY2026, non-itemizers) "
        "do not split by donee, so it compares one joint repeal of both with "
        "this sum."
    )
    for i, year in enumerate(YEARS):
        cells = [parsed[k]["individuals"][i] for k in CHARITABLE]
        verbatim = " + ".join(parsed[k]["verbatim"][5 + i] for k in CHARITABLE)
        rows.append(
            _row(
                "charitable_sum",
                year,
                sum(cells, Decimal(0)),
                verbatim,
                "sum_of_lines",
                "individuals",
                None,
                f"Individuals {year}",
                location,
                note,
                line=sum_label,
            )
        )
    cells = [v for k in CHARITABLE for v in parsed[k]["individuals"]]
    verbatim = " + ".join(c for k in CHARITABLE for c in parsed[k]["verbatim"][5:10])
    rows.append(
        _row(
            "charitable_sum",
            YEARS[-1],
            sum(cells, Decimal(0)),
            verbatim,
            "sum_of_lines",
            "individuals",
            SPAN,
            "Individuals 2026-2030",
            location,
            note,
            line=sum_label,
        )
    )
    if len(rows) != EXPECTED_ROWS:
        raise ValueError(f"{len(rows)} rows, want {EXPECTED_ROWS}")
    return rows


def _row(
    key,
    period,
    value,
    verbatim,
    row_kind,
    taxpayer,
    span,
    column,
    location,
    note,
    line=None,
    outlays=None,
) -> dict:
    line = line or label(key)
    conditions = {"line": line, "bill_version": JCX, "taxpayer": taxpayer}
    if span:
        conditions["fy_span"] = span
    return {
        "source": "jct",
        "source_model": "jct_tax_expenditure",
        "proposed_metric": "tax_expenditure",
        "unit_concept": "usd",
        "value_kind": "usd",
        "period": period,
        "time_basis": "fiscal_year",
        "value": _usd(value),
        "value_verbatim": verbatim,
        "source_column": f"Table 1, {line} / {column}",
        "row_kind": row_kind,
        "line_key": key,
        "conditions": conditions,
        "location": location,
        "publication": PUBLICATION,
        "calibration_relationship": "held_out",
        "outlays_verbatim": outlays,
        "note": note,
    }


def check_digests() -> None:
    spec = json.loads((HERE / "source.json").read_text())
    for name, digest in spec["raw_sha256"].items():
        got = sha256(RAW / name)
        if got != digest:
            raise ValueError(f"{name}: sha256 {got}, source.json {digest}")


def main() -> None:
    check_digests()
    rows = tidy(parse())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {len(rows)} rows to {OUT.relative_to(REPO)}")


if __name__ == "__main__":
    main()
