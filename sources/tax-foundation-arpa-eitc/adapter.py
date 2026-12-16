"""Adapter: Tax Foundation, "Restoring the 2021 Earned Income Tax Credit
Expansion Could Cost $80 to $140 Billion" (Andrew Lautz and Garrett Watson,
15 December 2026; page title "Restoring the ARPA's Expanded EITC Could Cost
$80-$140 Billion") -> staged claims in the Tax Foundation harvest row schema.

Input (raw/, fetched 2026-12-15 from taxfoundation.org with an honest user
agent; robots.txt, read the same day, disallows only search,
filter-pagination, /wp-json/ and ?rest_route paths):
    arpa-eitc-expansion-cost-analysis.html

Output: data/externals/tax-foundation-arpa-eitc.json, one row per published
cell, in the schema of sources/harvest-2026-08-02/tax_foundation/
claims_staged.jsonl, which scorecard_db/ingest_tax_foundation.py maps, with
the conventions of the December 2026 CTC-expansion adapter
(sources/tax-foundation-ctc-expansion/adapter.py): source model
``taxes_and_growth`` with the table vintage verbatim in
``publication.vintage``, revenue in billions as published (negative =
revenue loss), ``conditions.scoring``, a ``conditions.window`` on the
ten-year totals (period = window end year), and
``pct_change_after_tax_income`` on the market-income percentile labels.

    Table 1  conventional revenue effect: 2 options x (2027..2036 and the
             2027-2036 total) = 22 rows
    Table 3  2036 percent change in after-tax income, conventional: 2 options
             x 6 groups = 12 rows. 8 cells are printed as "Less than +0.05%";
             they are staged suppressed (value null, the bound verbatim),
             since no value is published.

Table 2 (long-run GDP, GNP, capital stock, wage rate and FTE jobs) is not
staged: it is general-equilibrium output and PolicyEngine has no
macroeconomic model (NOTES.md). Table 4 (the modelling assumptions) and the
indexing sentences are parsed by ``parse_spec`` so a test can check that the
PolicyEngine reforms encode them.

QC (any failure raises):
  1. each table's caption, column header and source note are exactly as
     expected; the vintage is read from the source notes and is the same in
     all four tables
  2. the two option labels are identical, in order, in Tables 1, 2 and 3
  3. every cell parses strictly: a number, a percent, or a signed 0.05% bound
  4. each Table 1 row's ten years add to its total within rounding (0.55:
     ten cells and the total, each rounded to 0.1)
  5. the prose agrees with the tables: each "$80.1 billion over 10 years" is
     the first option's total, "$80.1 billion from 2027 to 2036" and
     "$143.2 billion over 10 years" are the two totals, and the larger
     option's "41,000 full-time jobs" is Table 2's
  6. the title, page title, authors and publication date each occur exactly
     once

Run (standard library only):
    python3 sources/tax-foundation-arpa-eitc/adapter.py
"""

from __future__ import annotations

import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw" / "arpa-eitc-expansion-cost-analysis.html"
OUT = HERE.parent.parent / "data" / "externals" / "tax-foundation-arpa-eitc.json"
URL = "https://taxfoundation.org/blog/arpa-eitc-expansion-cost-analysis/"
RAW_PATH = "sources/tax-foundation-arpa-eitc/raw/arpa-eitc-expansion-cost-analysis.html"

TITLE = (
    "Restoring the 2021 Earned Income Tax Credit Expansion Could Cost $80 to "
    "$140 Billion"
)
PAGE_TITLE = "Restoring the ARPA's Expanded EITC Could Cost $80-$140 Billion"
AUTHOR = "Andrew Lautz, Garrett Watson"
PUBLISHED = "2026-12-15"

# The two options, verbatim and in the order of every table.
OPTIONS = (
    "ARPA childless EITC expansion, 2021 dollar amounts, indexed after 2027",
    "ARPA childless EITC expansion, amounts indexed from 2021",
)
YEARS = tuple(range(2027, 2037))
WINDOW_HEADER = "2027-2036"  # a hyphen on this page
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
    1: "Table 1. Conventional Revenue Effects of Various EITC Expansion Options, "
    "2027-2036 (Billions of Dollars)",
    2: "Table 2. Long-Run Economic Effects of EITC Expansion Options",
    3: "Table 3. Distributional Effects of EITC Expansion Options, 2036, "
    "Conventional (Percent Change in After-Tax Income)",
    4: "Table 4. Modeling Assumptions for ARPA EITC",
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
    4: ["", "ARPA EITC", "Indexed ARPA EITC", "Current Law (for Reference)"],
}
NOTES = {
    1: "Notes: Negative figures indicate revenue losses. Totals may not sum due "
    "to rounding.",
    2: "Note: Full-time equivalent jobs rounded to the nearest 1,000.",
    3: "",
    4: "",
}
EXPECTED_ROWS = len(OPTIONS) * (len(YEARS) + 1) + len(OPTIONS) * len(GROUPS)

_REVENUE = re.compile(r"^-?\d+(?:\.\d)?$")
_PERCENT = re.compile(r"^(-?\d+\.\d)%$")
# Only the positive bound is accepted: a negative one would need its sign
# carried through the notes and the comparison, which assume "+".
_BOUND = re.compile(r"^Less than \+0\.05%$")
_VINTAGE = re.compile(
    r"^(?:(?P<note>.*) )?Source: (?P<vintage>Tax Foundation General Equilibrium "
    r"Model, [A-Z][a-z]+ \d{4})\.$"
)

_RANKING_NOTE = (
    "Quintile ranking measure not stated on this page; staged on the "
    "market-income percentile axis that Tax Foundation's distribution tables "
    "state elsewhere (harvest-2026-08-02/tax_foundation/NOTES.md)."
)
_BOUND_NOTE = (
    "Tax Foundation prints a bound, not a value: 'Less than +0.05%' is a "
    "positive change below 0.05 percent."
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
    """{table number: {caption, rows, vintage}} for Tables 1-4."""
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
        for row in rows:
            if len(row) != len(header):
                raise ValueError(
                    f"QC failed: Table {number} row {row[:1]!r} has {len(row)} "
                    f"cells, header {len(header)}"
                )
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
    """QC 6: title, page title, authors and date each once, as expected."""
    title = _once(r"<h1>([^<]+)</h1>", page, "h1 title").group(1)
    if _collapse(title) != TITLE:
        raise ValueError(f"QC failed: title {title!r}")
    page_title = _once(r"<title>([^<]+)</title>", page, "title tag").group(1)
    if _collapse(page_title) != PAGE_TITLE:
        raise ValueError(f"QC failed: page title {page_title!r}")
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
    jobs = {}
    for cells in tables[2]["rows"]:
        for cell in cells[1:5]:
            if not re.match(r"^(?:Less than [+-]0\.05%|-?\d+\.\d%)$", cell):
                raise ValueError(f"QC failed: Table 2 cell {cell!r}")
        if not re.match(r"^-?\d{1,3}(?:,\d{3})*$", cells[5]):
            raise ValueError(f"QC failed: Table 2 jobs cell {cells[5]!r}")
        jobs[cells[0]] = int(cells[5].replace(",", ""))
    # QC 5: the prose quotes the tables.
    totals = {r["reform_hint"]: r["value"] for r in rows if "window" in r["conditions"]}
    # Quoted twice (key points and body): every quotation must agree.
    costs = re.findall(r"would cost \$(\d+\.\d) billion over 10 years\.", text)
    if len(costs) != 2 or any(-float(c) != totals[OPTIONS[0]] for c in costs):
        raise ValueError(f"QC failed: prose costs {costs} != {totals[OPTIONS[0]]}")
    both = _once(
        r"would reduce federal revenue by \$(\d+\.\d) billion from 2027 to 2036, "
        r"while a version that indexes the 2021 values for inflation up to 2027 "
        r"would reduce federal revenue by \$(\d+\.\d) billion over 10 years\.",
        text,
        "two-totals sentence",
    )
    for option, quoted in zip(OPTIONS, both.groups()):
        if -float(quoted) != totals[option]:
            raise ValueError(f"QC failed: prose {quoted} != table {totals[option]}")
    gdp = _once(
        r"The larger expansion option would reduce long-run GDP by less than 0\.05 "
        r"percent and reduce hours worked by the equivalent of (\d{1,3},\d{3}) "
        r"full-time jobs\.",
        text,
        "economic-effects sentence",
    )
    if -int(gdp.group(1).replace(",", "")) != jobs[OPTIONS[1]]:
        raise ValueError(f"QC failed: prose jobs {gdp.group(1)}")
    if len(rows) != EXPECTED_ROWS:
        raise ValueError(f"row contract broken: {len(rows)} != {EXPECTED_ROWS}")
    return rows


def _money(cell: str) -> int | None:
    if cell.startswith("N/A"):
        return None
    m = re.fullmatch(r"\$(\d{1,3}(?:,\d{3})*)", cell)
    if not m:
        raise ValueError(f"QC failed: Table 4 amount {cell!r}")
    return int(m.group(1).replace(",", ""))


def _rate(cell: str) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)%", cell)
    if not m:
        raise ValueError(f"QC failed: Table 4 rate {cell!r}")
    return round(float(m.group(1)) / 100, 6)


def _thresholds(cell: str) -> tuple[int, int]:
    """(single, joint)."""
    m = re.fullmatch(
        r"\$(\d{1,3}(?:,\d{3})*) \(single\)/\$(\d{1,3}(?:,\d{3})*) \(married "
        r"filing jointly\)",
        cell,
    )
    if not m:
        raise ValueError(f"QC failed: Table 4 thresholds {cell!r}")
    return int(m.group(1).replace(",", "")), int(m.group(2).replace(",", ""))


def _effective(cell: str) -> str | None:
    if cell == "N/A (already law)":
        return None
    if cell != "January 1, 2027":
        raise ValueError(f"QC failed: Table 4 effective date {cell!r}")
    return "2027-01-01"


def parse_spec(page: str) -> dict:
    """Table 4 and the indexing sentences, as numbers: per column
    (arpa, arpa_indexed, current_law) the maximum childless credit, the
    earnings at which it is reached and the phaseout thresholds (single,
    joint) in 2027 and 2036, the earnings threshold, the phase-in and
    phaseout rates and the effective date; the 2026 current-law values the
    prose states; and the indexing sentences."""
    rows = {r[0]: r[1:] for r in _tables(page)[4]["rows"]}
    columns = ("arpa", "arpa_indexed", "current_law")
    spec: dict = {c: {} for c in columns}
    fields = {
        "Max Childless Credit (2027)": ("max_2027", _money),
        "Max Childless Credit (2036)": ("max_2036", _money),
        "Earnings Threshold for Credit": ("earnings_threshold", _money),
        "Phase-In Rate": ("phase_in_rate", _rate),
        "Earnings at Which Maximum Credit is Reached (2027)": (
            "earned_income_amount_2027",
            _money,
        ),
        "Earnings at Which Maximum Credit is Reached (2036)": (
            "earned_income_amount_2036",
            _money,
        ),
        "Phaseout Thresholds (2027)": ("thresholds_2027", _thresholds),
        "Phaseout Thresholds (2036)": ("thresholds_2036", _thresholds),
        "Phaseout Rate": ("phase_out_rate", _rate),
        "Effective Date": ("effective", _effective),
    }
    if set(rows) != set(fields):
        raise ValueError(f"QC failed: Table 4 rows {sorted(rows)}")
    for label, (key, parse) in fields.items():
        for column, cell in zip(columns, rows[label]):
            spec[column][key] = parse(cell)
    text = _page_text(page)
    law = _once(
        r"The maximum childless EITC in 2026 is \$(\d{3}) \. It phases in at a "
        r"(\d+\.\d+) percent rate",
        text,
        "2026 current-law sentence",
    )
    thresholds = _once(
        r"starts to phase out after a single taxpayer surpasses "
        r"\$(\d{1,3},\d{3}) in earnings\. For married couples, the phaseout "
        r"threshold is \$(\d{1,3},\d{3})\. The childless EITC phases out at the "
        r"same (\d+\.\d+) percent rate\.",
        text,
        "2026 current-law thresholds sentence",
    )
    spec["current_law_2026"] = {
        "max": int(law.group(1)),
        "phase_in_rate": round(float(law.group(2)) / 100, 6),
        "thresholds": (
            int(thresholds.group(1).replace(",", "")),
            int(thresholds.group(2).replace(",", "")),
        ),
        "phase_out_rate": round(float(thresholds.group(3)) / 100, 6),
    }
    arpa = _once(
        r"The law increased the maximum childless credit from \$(\d{3}) to "
        r"\$(\d,\d{3}) for 2021 only\.",
        text,
        "ARPA 2021 sentence",
    )
    first = _once(
        r"Restore the ARPA childless EITC at the 2021 maximum, which is "
        r"\$(\d,\d{3})\.",
        text,
        "option 1 sentence",
    )
    second = _once(
        r"adjusted amount for 2027, which is \$(\d,\d{3})\.", text, "option 2"
    )
    rates = _once(
        r"Each option restores the ARPA phase-in and phaseout rates, rising from "
        r"(\d+\.\d+) percent to (\d+\.\d+) percent\.",
        text,
        "rates sentence",
    )
    spec["arpa_2021"] = {
        "max_before": int(arpa.group(1)),
        "max": int(arpa.group(2).replace(",", "")),
    }
    spec["prose_2027_max"] = (
        int(first.group(1).replace(",", "")),
        int(second.group(1).replace(",", "")),
    )
    spec["prose_rates"] = (
        round(float(rates.group(1)) / 100, 6),
        round(float(rates.group(2)) / 100, 6),
    )
    _once(
        r"Both options increase the size of the credit with inflation from 2028 "
        r"onward, as under current law\.",
        text,
        "indexing sentence",
    )
    _once(
        r"each option would take effect on January 1, 2027\.",
        text,
        "effective-date sentence",
    )
    irs = _once(
        r"As of early December 2026, we had not yet incorporated the IRS’ 2027 "
        r"inflation adjustments into our model\.",
        text,
        "IRS 2027 adjustments sentence",
    )
    spec["indexing"] = {"first_indexed_year": 2028, "irs_2027_sentence": irs.group(0)}
    return spec


def run() -> list[dict]:
    rows = parse_page(RAW.read_text(encoding="utf-8"))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    return rows


if __name__ == "__main__":
    out = run()
    print(f"wrote {len(out)} rows to {OUT}")
