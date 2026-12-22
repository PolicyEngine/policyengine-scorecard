"""Adapter: Tax Foundation, "Restoring the 2021 Child Tax Credit Expansion
Could Cost Hundreds of Billions" (Andrew Lautz, 4 December 2026) -> staged
claims in the Tax Foundation harvest row schema.

Input (raw/, fetched 2026-12-04 from taxfoundation.org with an honest user
agent; robots.txt disallows only search, filter and /wp-json/ paths):
    child-tax-credit-expansion-cost.html

Output: data/externals/tax-foundation-ctc-expansion.json, one row per
published cell, in the schema of
sources/harvest-2026-08-02/tax_foundation/claims_staged.jsonl, which
scorecard_db/ingest_tax_foundation.py maps. The claims therefore follow that
harvest's conventions (its NOTES.md): source model ``taxes_and_growth`` with
the table vintage verbatim in ``publication.vintage``, revenue in billions as
published (negative = revenue loss), ``conditions.scoring``, a
``conditions.window`` on the ten-year totals (period = window end year), and
``pct_change_after_tax_income`` on the market-income percentile labels.

    Table 1  conventional revenue effect: 6 options x (2027..2036 and the
             2027-2036 total) = 66 rows
    Table 3  2036 percent change in after-tax income: 6 options x 6 groups =
             36 rows. 21 cells are printed as signed bounds ("<+0.05%",
             "<-0.05%"); they are staged suppressed (value null, the bound
             verbatim), since no value is published.

Table 2 (long-run GDP, GNP, capital stock, wage rate and FTE jobs) and the
debt-to-GDP sentence are not staged: they are macroeconomic outputs and
PolicyEngine has no macroeconomic model (NOTES.md). Table 4 (the ARPA
modelling assumptions) and the indexing sentences are parsed by
``parse_spec`` so a test can check that the PolicyEngine reforms encode them.

QC (any failure raises):
  1. each table's caption, column header and source note are exactly as
     expected; the vintage is read from the source notes and is the same in
     all four tables
  2. the six option labels are identical, in order, in Tables 1, 2 and 3
  3. every cell parses strictly: a number, a percent, or a signed 0.05% bound
  4. each Table 1 row's ten years add to its total within rounding (0.55:
     ten cells and the total, each rounded to 0.1)
  5. the prose agrees with the tables: each "$553.2 billion over 10 years"
     is the first option's total, and "3.0 percent ... 4.2 percent" are the first
     two options' bottom quintile
  6. the title, author and publication date each occur exactly once

Run (standard library only):
    python3 sources/tax-foundation-ctc-expansion/adapter.py
"""

from __future__ import annotations

import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw" / "child-tax-credit-expansion-cost.html"
OUT = HERE.parent.parent / "data" / "externals" / "tax-foundation-ctc-expansion.json"
URL = "https://taxfoundation.org/blog/child-tax-credit-expansion-cost/"
RAW_PATH = (
    "sources/tax-foundation-ctc-expansion/raw/child-tax-credit-expansion-cost.html"
)

TITLE = "Restoring the 2021 Child Tax Credit Expansion Could Cost Hundreds of Billions"
AUTHOR = "Andrew Lautz"
PUBLISHED = "2026-12-04"

# The six options, verbatim and in the order of every table.
OPTIONS = (
    "ARPA CTC: $3,000 per child ($3,600 under age 6), fully refundable, not indexed",
    "ARPA CTC: $3,000 per child ($3,600 under age 6), fully refundable, indexed "
    "to inflation after 2027",
    "Make the current-law CTC fully refundable",
    "Begin CTC refundability at the first dollar of earnings",
    "Remove the cap on the refundable portion of the CTC",
    "Begin CTC refundability at the first dollar of earnings and remove the "
    "refundable cap (combined)",
)
YEARS = tuple(range(2027, 2037))
WINDOW_HEADER = "2027–2036"  # en dash, as printed
WINDOW = "2027-2036"
DISTRIBUTION_YEAR = 2036
# Table 3 column -> the harvest's market-income percentile label.
GROUPS = {
    "Bottom Quintile": "0%-20%",
    "Second Quintile": "20%-40%",
    "Middle Quintile": "40%-60%",
    "Fourth Quintile": "60%-80%",
    "Top Quintile": "80%-100%",
    "Total for All": "Total",
}
CAPTIONS = {
    1: "Table 1. Conventional Revenue Effects of Various Child Tax Credit (CTC) "
    "Expansion Options, 2027–2036 (Billions of Dollars)",
    2: "Table 2. Long-Run Economic Effects of Child Tax Credit (CTC) Expansion Options",
    3: "Table 3. Distributional Effects of Child Tax Credit (CTC) Expansion "
    "Options, 2036 (Percent Change in After-Tax Income)",
    4: "Table 4. Modeling Assumptions for American Rescue Plan Act (ARPA) Child "
    "Tax Credit (CTC)",
}
HEADERS = {
    1: ["Option", *map(str, YEARS), WINDOW_HEADER],
    2: [
        "Option",
        "GDP",
        "GNP",
        "Capital Stock",
        "Wage Rate",
        "Full-Time Equivalent Jobs",
    ],
    3: ["Option", *GROUPS],
    4: ["", "ARPA CTC", "Indexed ARPA CTC", "Current Law (for Reference)"],
}
NOTES = {
    1: "Notes: Negative figures indicate revenue losses. Totals may not sum due "
    "to rounding.",
    2: "Note: Full-time equivalent jobs rounded to the nearest 1,000.",
    3: "Note: All distributional effects for 2036 are on a conventional basis.",
    4: "",
}
EXPECTED_ROWS = 6 * (len(YEARS) + 1) + 6 * len(GROUPS)

_REVENUE = re.compile(r"^-?\d+(?:\.\d)?$")
_PERCENT = re.compile(r"^(-?\d+\.\d{2})%$")
_BOUND = re.compile(r"^<([+-])0\.05%$")
_VINTAGE = re.compile(
    r"^(?:(?P<note>.*) )?Source: (?P<vintage>Tax Foundation General Equilibrium "
    r"Model, [A-Z][a-z]{2}\. \d{4})\.$"
)

_RANKING_NOTE = (
    "Quintile ranking measure not stated on this page; staged on the "
    "market-income percentile axis that Tax Foundation's distribution tables "
    "state elsewhere (harvest-2026-08-02/tax_foundation/NOTES.md)."
)
_BOUND_NOTE = (
    "Tax Foundation prints a signed bound, not a value: '<+0.05%' is a "
    "positive change below 0.05 percent and '<-0.05%' a negative change "
    "smaller than 0.05 percent in magnitude."
)
_YEAR_NOTE = (
    "Year basis not stated on page (Table 1 heads its columns 2027 to 2036); "
    "every option takes effect January 1, 2027."
)


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


class _Tables(HTMLParser):
    """Collects every TablePress table's rows, caption and description."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: dict[str, dict] = {}
        self._table: str | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._capture: tuple[str, str, str] | None = None  # (table, field, tag)
        self._depth = 0
        self._buffer: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        ident = a.get("id") or ""
        if self._capture is not None:
            if tag == self._capture[2]:
                self._depth += 1
            if tag == "br":
                self._buffer.append(" ")
            return
        m = re.fullmatch(r"(tablepress-\d+)-(name|description)", ident)
        if m:
            self._capture = (m.group(1), m.group(2), tag)
            self._depth = 1
            self._buffer = []
            return
        if tag == "table" and re.fullmatch(r"tablepress-\d+", ident):
            self._table = ident
            self.tables.setdefault(ident, {})["rows"] = []
        elif self._table and tag == "tr":
            self._row = []
        elif self._row is not None and tag in ("td", "th"):
            self._cell = []
        elif self._cell is not None and tag == "br":
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if self._capture is not None:
            if tag == self._capture[2]:
                self._depth -= 1
                if self._depth == 0:
                    table, field, _ = self._capture
                    self.tables.setdefault(table, {})[field] = _collapse(
                        "".join(self._buffer)
                    )
                    self._capture = None
            return
        if tag in ("td", "th") and self._cell is not None:
            self._row.append(_collapse("".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.tables[self._table]["rows"].append(self._row)
            self._row = None
        elif tag == "table" and self._table:
            self._table = None

    def handle_data(self, data):
        if self._capture is not None:
            self._buffer.append(data)
        elif self._cell is not None:
            self._cell.append(data)


def _page_text(page: str) -> str:
    """The page's visible text, whitespace collapsed (for prose checks)."""
    page = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", page)
    return _collapse(re.sub(r"<[^>]+>", " ", page))


def _once(pattern: str, text: str, what: str) -> re.Match:
    found = list(re.finditer(pattern, text))
    if len(found) != 1:
        raise ValueError(f"QC failed: {what} found {len(found)} times")
    return found[0]


def _tables(page: str) -> dict[int, dict]:
    """{table number: {caption, header, rows, note, vintage}} for Tables 1-4."""
    parser = _Tables()
    parser.feed(page)
    out: dict[int, dict] = {}
    for table in parser.tables.values():
        caption = table.get("name", "")
        number = next((n for n, c in CAPTIONS.items() if caption == c), None)
        if number is None:
            raise ValueError(f"QC failed: unexpected table caption {caption!r}")
        if number in out:
            raise ValueError(f"QC failed: Table {number} appears twice")
        header, *rows = table["rows"]
        if header != HEADERS[number]:
            raise ValueError(f"QC failed: Table {number} header {header!r}")
        m = _VINTAGE.match(table.get("description", ""))
        if not m or (m.group("note") or "") != NOTES[number]:
            raise ValueError(
                f"QC failed: Table {number} note {table.get('description')!r}"
            )
        out[number] = {
            "caption": caption,
            "rows": rows,
            "vintage": m.group("vintage"),
        }
    if sorted(out) != [1, 2, 3, 4]:
        raise ValueError(f"QC failed: tables found {sorted(out)}")
    vintages = {t["vintage"] for t in out.values()}
    if len(vintages) != 1:
        raise ValueError(f"QC failed: vintages differ {sorted(vintages)}")
    for number in (1, 2, 3):
        labels = tuple(r[0] for r in out[number]["rows"])
        if labels != OPTIONS:
            raise ValueError(f"QC failed: Table {number} options {labels!r}")
    return out


def _revenue(cell: str) -> float:
    if not _REVENUE.match(cell):
        raise ValueError(f"QC failed: revenue cell {cell!r}")
    return float(cell)


def _distribution(cell: str) -> tuple[float | None, str]:
    """(value or None for a bound, status)."""
    m = _PERCENT.match(cell)
    if m:
        return float(m.group(1)), "ok"
    if _BOUND.match(cell):
        return None, "suppressed"
    raise ValueError(f"QC failed: distribution cell {cell!r}")


def _meta(page: str) -> None:
    """QC 6: title, author and date each once, as expected."""
    title = _once(r"<h1>([^<]+)</h1>", page, "h1 title").group(1)
    if _collapse(title) != TITLE:
        raise ValueError(f"QC failed: title {title!r}")
    author = _once(r'<meta name="author" content="([^"]+)"', page, "author meta")
    if author.group(1) != AUTHOR:
        raise ValueError(f"QC failed: author {author.group(1)!r}")
    date = _once(
        r'<meta property="article:published_time" content="(\d{4}-\d{2}-\d{2})T',
        page,
        "published_time meta",
    )
    if date.group(1) != PUBLISHED:
        raise ValueError(f"QC failed: published {date.group(1)!r}")


def _row(
    *,
    metric: str,
    value: float | None,
    verbatim: str,
    period: int,
    conditions: dict,
    option: str,
    column: str,
    table: dict,
    status: str,
    note: str,
) -> dict:
    revenue = metric == "revenue_change"
    return {
        "source": "tax_foundation",
        "source_model": "taxes_and_growth",
        "proposed_metric": metric,
        "proposed_unit": "usd_billion" if revenue else "percent",
        "value": value,
        "value_verbatim": verbatim,
        "period": period,
        "time_basis": "annual",
        "conditions": conditions,
        "reform_hint": option,
        "source_column": column,
        "publication": {
            "title": TITLE,
            "url": URL,
            "date_published": PUBLISHED,
            "author": AUTHOR,
            "vintage": table["vintage"],
            "table": table["caption"],
            "raw": RAW_PATH,
        },
        "calibration_relationship": "held_out",
        "value_kind": "usd" if revenue else "share",
        "status": status,
        "note": note,
    }


def parse_page(page: str) -> list[dict]:
    """Staged rows for Tables 1 and 3, after QC 1-6."""
    _meta(page)
    tables = _tables(page)
    text = _page_text(page)
    rows: list[dict] = []
    t1 = tables[1]
    for cells in t1["rows"]:
        option, *values = cells
        years = [_revenue(c) for c in values[:-1]]
        total = _revenue(values[-1])
        if abs(sum(years) - total) > 0.55:
            raise ValueError(f"QC failed: {option!r} years add to {sum(years)}")
        for year, cell, value in zip(YEARS, values, years):
            rows.append(
                _row(
                    metric="revenue_change",
                    value=value,
                    verbatim=cell,
                    period=year,
                    conditions={"scoring": "conventional"},
                    option=option,
                    column=f"Table 1, {option} / {year}",
                    table=t1,
                    status="ok",
                    note=_YEAR_NOTE,
                )
            )
        rows.append(
            _row(
                metric="revenue_change",
                value=total,
                verbatim=values[-1],
                period=YEARS[-1],
                conditions={"scoring": "conventional", "window": WINDOW},
                option=option,
                column=f"Table 1, {option} / {WINDOW_HEADER}",
                table=t1,
                status="ok",
                note="10-year window total; period set to window end year. "
                + _YEAR_NOTE,
            )
        )
    t3 = tables[3]
    for cells in t3["rows"]:
        option, *values = cells
        for column, cell in zip(GROUPS, values):
            value, status = _distribution(cell)
            rows.append(
                _row(
                    metric="pct_change_after_tax_income",
                    value=value,
                    verbatim=cell,
                    period=DISTRIBUTION_YEAR,
                    conditions={
                        "scoring": "conventional",
                        "income_group": GROUPS[column],
                        "income_measure": "market_income_percentile",
                    },
                    option=option,
                    column=f"Table 3, {option} / {column}",
                    table=t3,
                    status=status,
                    note=(_BOUND_NOTE + " " if value is None else "") + _RANKING_NOTE,
                )
            )
    # QC 3 for the unstaged Table 2: every cell still parses, so a changed
    # page fails here rather than passing silently.
    for cells in tables[2]["rows"]:
        for cell in cells[1:5]:
            if not re.match(r"^(?:<[+-]0\.05%|-?\d+\.\d{2}%)$", cell):
                raise ValueError(f"QC failed: Table 2 cell {cell!r}")
        if not re.match(r"^-?\d{1,3}(?:,\d{3})*$", cells[5]):
            raise ValueError(f"QC failed: Table 2 jobs cell {cells[5]!r}")
    # QC 5: the prose quotes the tables.
    # Quoted twice (key points and body): every quotation must agree.
    costs = re.findall(r"would cost \$(\d+\.\d) billion over 10 years\.", text)
    first_total = next(
        r["value"]
        for r in rows
        if r["reform_hint"] == OPTIONS[0] and "window" in r["conditions"]
    )
    if not costs or any(-float(c) != first_total for c in costs):
        raise ValueError(f"QC failed: prose costs {costs} != {first_total}")
    bottom = _once(
        r"would increase (\d\.\d) percent in 2036 under the non-indexed CTC, and "
        r"(\d\.\d) percent under the indexed CTC",
        text,
        "bottom-quintile sentence",
    )
    for option, quoted in zip(OPTIONS[:2], bottom.groups()):
        value = next(
            r["value"]
            for r in rows
            if r["reform_hint"] == option
            and r["conditions"].get("income_group") == "0%-20%"
        )
        if value != float(quoted):
            raise ValueError(f"QC failed: prose {quoted} != table {value}")
    if len(rows) != EXPECTED_ROWS:
        raise ValueError(f"row contract broken: {len(rows)} != {EXPECTED_ROWS}")
    return rows


def _money(cell: str) -> int | None:
    if cell.startswith(("N/A", "None")):
        return None
    m = re.fullmatch(r"\$(\d{1,3}(?:,\d{3})*)", cell)
    if not m:
        raise ValueError(f"QC failed: Table 4 amount {cell!r}")
    return int(m.group(1).replace(",", ""))


def _rate(cell: str) -> float | None:
    if cell.startswith("N/A"):
        return None
    m = re.fullmatch(r"(\d+)%", cell)
    if not m:
        raise ValueError(f"QC failed: Table 4 rate {cell!r}")
    return int(m.group(1)) / 100


def _thresholds(cell: str) -> list[tuple[int, int]]:
    """[(single, joint), ...] in the order printed (initial, then second)."""
    pairs = re.findall(
        r"\$(\d{1,3}(?:,\d{3})*) \(single\) / \$(\d{1,3}(?:,\d{3})*) \(married "
        r"filing jointly\)",
        cell,
    )
    if not pairs:
        raise ValueError(f"QC failed: Table 4 thresholds {cell!r}")
    return [(int(s.replace(",", "")), int(j.replace(",", ""))) for s, j in pairs]


def parse_spec(page: str) -> dict:
    """Table 4 and the indexing sentences, as numbers: per column
    (arpa, arpa_indexed, current_law) the base amount and under-6 bonus in
    2027 and 2036, the earnings threshold, phase-in rate, 2027 refundability
    cap, phase-out thresholds (2027 and 2036; ARPA columns list the initial
    and the current-law pair) and phase-out rate; and the indexed option's
    rounding rules."""
    rows = {r[0]: r[1:] for r in _tables(page)[4]["rows"]}
    columns = ("arpa", "arpa_indexed", "current_law")
    spec: dict = {c: {} for c in columns}
    fields = {
        "Base Amount per Child (2027)": ("base_2027", _money),
        "Base Amount per Child (2036)": ("base_2036", _money),
        "Bonus Amount per Child Under Six Years Old (2027)": ("bonus_2027", _money),
        "Bonus Amount per Child Under Six Years Old (2036)": ("bonus_2036", _money),
        "Earnings Threshold for Credit": ("earnings_threshold", _money),
        "Phase-In Rate": ("phase_in_rate", _rate),
        "Refundability Cap per Child (2027)": ("refundable_cap_2027", _money),
        "Phaseout Thresholds (2027)": ("thresholds_2027", _thresholds),
        "Phaseout Thresholds (2036)": ("thresholds_2036", _thresholds),
        "Phaseout Rate": ("phase_out_rate", _rate),
    }
    for label, (key, parse) in fields.items():
        if label not in rows:
            raise ValueError(f"QC failed: Table 4 has no row {label!r}")
        for column, cell in zip(columns, rows[label]):
            spec[column][key] = parse(cell)
    for column, cell in zip(columns, rows["Eligibility Requirements"]):
        spec[column]["itin_allowed"] = cell.startswith(
            "Individual Taxpayer Identification Number (ITIN) allowed for both "
            "child and parent(s)"
        )
    text = _page_text(page)
    amounts = _once(
        r"the per-child credit and bonus amounts are rounded to the nearest "
        r"\$(\d+)\. The phaseout thresholds are rounded to the nearest "
        r"\$(\d{1,3}(?:,\d{3})*)\.",
        text,
        "indexing rounding sentence",
    )
    _once(
        r"the head of household threshold is always 1\.5 times the single "
        r"threshold, and the married filing jointly threshold is always two times "
        r"the single threshold",
        text,
        "threshold multiples sentence",
    )
    spec["indexing"] = {
        "amount_rounding": int(amounts.group(1)),
        "threshold_rounding": int(amounts.group(2).replace(",", "")),
        "head_of_household_multiple": 1.5,
        "joint_multiple": 2,
        "first_indexed_year": 2028,
    }
    _once(
        r"once a taxpayer has \$1 of earnings rather than \$2,500 under current law",
        text,
        "first-dollar sentence",
    )
    cap = _once(
        r"the maximum refundable CTC and maximum CTC are the same: "
        r"\$(\d,\d{3}) per child in 2027",
        text,
        "refundable-cap sentence",
    )
    spec["cap_removed_refundable_max_2027"] = int(cap.group(1).replace(",", ""))
    return spec


def run() -> list[dict]:
    rows = parse_page(RAW.read_text(encoding="utf-8"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    return rows


if __name__ == "__main__":
    out = run()
    print(f"wrote {len(out)} rows to {OUT}")
