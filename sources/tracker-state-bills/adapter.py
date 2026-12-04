"""Adapter: the 73 state bills PolicyEngine's state legislative tracker scored
in 2026 -> tidy claim rows (lane tracker-state-bills).

Inputs:
    raw/tracker-state-bills-20261204.json  read-only snapshot of the tracker's
        research, reform_impacts and validation_metadata rows for every state
        bill (45 published, 28 in review), SHA-256 pinned in source.json
    curation.json  this lane's reading of every figure the tracker stores:
        the estimates staged as claims (fiscal notes, executive and
        legislative figures, think-tank analyses) and every other figure with
        the reason it is not staged
Output: data/externals/tracker-state-bills.json, one row per claim: each
staged estimate, plus a fiscal-note row without a value for every bill whose
fiscal note the tracker does not store, so all 73 bills appear.

QC (any failure raises "QC failed"):
  1. 73 bills, 45 published and 28 in review; curation covers exactly them
  2. every verbatim occurs in the field it names (a numeric field equals it)
     and every staged URL occurs in that field (or is the stored
     fiscal_note_url)
  3. completeness: every dollar amount in millions or billions in a key
     finding, and every validation_metadata estimate field, is accounted for
     by a staged estimate or a reason
  4. signs: a verbatim printed with "-$" stages a negative value; a figure
     the stored text lost stages without a value (suppressed)
  5. periods: each period basis has its fields, and the tax years PolicyEngine
     sums (pe_years) follow from it (a fiscal year's tax year is the one whose
     returns are filed in it; a year the source leaves unstated is the
     tracker's analysis year)
  6. the row count is the curation's: 54 estimates + 58 fiscal-note rows

Run (standard library only):
    python3 sources/tracker-state-bills/adapter.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw" / "tracker-state-bills-20261204.json"
CURATION = HERE / "curation.json"
OUT = HERE.parent.parent / "data" / "externals" / "tracker-state-bills.json"

BILLS, PUBLISHED, IN_REVIEW = 73, 45, 28
EXPECTED_ROWS = 54 + 58
TIERS = ("fiscal_note", "executive", "legislature", "think_tank")
REASONS = frozenset(
    {
        "back_of_envelope",
        "policyengine_own",
        "analog",
        "context",
        "component",
        "derived",
        "superseded",
        "unattributed",
        "no_revenue_figure",
        "policy_parameter",
    }
)
UNSTATED = (
    "annual_year_unstated",
    "steady_state_year_unstated",
    "annualized_year_unstated",
)
SINGLE_YEAR = ("tax_year", "full_implementation", "first_year", "one_time")
MONEY = re.compile(
    r"\$\s?\d[\d.,]*(?:\s?-\s?\$?\d[\d.,]*)?\s?(?:M|B|million|billion)\b"
)
VM_ESTIMATES = (
    "fiscal_note_estimate",
    "envelope_estimate",
    "target_range_low",
    "target_range_high",
)
FY = re.compile(r"^(\d{4})-(\d{2})$")


def _fail(msg: str):
    raise ValueError(f"QC failed: {msg}")


def load() -> tuple[dict, dict]:
    raw = json.loads(RAW.read_text())
    tables = {
        name: {row["id"]: row for row in raw[name]}
        for name in ("research", "reform_impacts", "validation_metadata")
    }
    return tables, json.loads(CURATION.read_text())["bills"]


def field_value(tables: dict, bill: str, pointer: str):
    """The stored value a curation pointer names."""
    table, _, path = pointer.partition(".")
    node = tables[table][bill]
    for part in re.findall(r"[a-z_]+|\[\d+\]", path):
        node = node[int(part[1:-1])] if part.startswith("[") else node[part]
    return node


def headline_year(impact: dict, curated: dict) -> int:
    try:
        notes = json.loads(impact.get("model_notes") or "{}")
    except json.JSONDecodeError:
        notes = {}
    year = notes.get("analysis_year") if isinstance(notes, dict) else None
    return int(year if year is not None else curated["headline_year"])


def _fy_end(label: str) -> int:
    m = FY.match(label)
    if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)):
        _fail(f"fiscal-year label {label!r}")
    return int(m.group(1)) + 1


def claim_period(period: dict, headline: int) -> dict:
    """period, time_basis and window fields for a claim, and the tax years
    PolicyEngine should sum for it."""
    basis = period["basis"]
    if basis in ("state_fiscal_year", "state_fiscal_year_partial"):
        end = _fy_end(period["fy"])
        # a fiscal year's returns are the prior tax year's; a partial first
        # fiscal year holds the start of the tax year beginning inside it
        years = [end] if basis.endswith("partial") else [end - 1]
        return {
            "period": end,
            "time_basis": "fiscal_year",
            "fy": period["fy"],
            "pe_years": years,
        }
    if basis == "biennium":
        # "2025-27": fiscal years ending 2026 and 2027
        start, end = period["start"], period["end"]
        m = FY.match(period["fy_label"])
        if not (
            m
            and start < end
            and int(m.group(1)) + 1 == start
            and int(m.group(1)) // 100 * 100 + int(m.group(2)) == end
        ):
            _fail(f"biennium {period}")
        return {
            "period": end,
            "time_basis": "fiscal_year",
            "period_start": start,
            "period_end": end,
            "window_kind": "total",
            "fy": period["fy_label"],
            "pe_years": list(range(start - 1, end)),
        }
    if basis == "window_total":
        start, end = period["start"], period["end"]
        if not start < end:
            _fail(f"window {period}")
        return {
            "period": end,
            "time_basis": "annual",
            "period_start": start,
            "period_end": end,
            "window_kind": "total",
            "pe_years": list(range(start, end + 1)),
        }
    if basis in SINGLE_YEAR:
        return {
            "period": period["year"],
            "time_basis": "annual",
            "pe_years": [period["year"]],
        }
    if basis in UNSTATED:
        return {"period": headline, "time_basis": "annual", "pe_years": [headline]}
    _fail(f"period basis {basis!r}")


def _check_completeness(tables: dict, bill: str, curated: dict) -> None:
    items = curated["estimates"] + curated["accounted"]
    absent = curated.get("fiscal_note_absent") or {}
    covered = [(i["field"], i["verbatim"]) for i in items]
    if absent.get("field"):
        covered.append((absent["field"], absent["verbatim"]))
    for i, text in enumerate(tables["research"][bill]["key_findings"] or []):
        pointer = f"research.key_findings[{i}]"
        spans = [v for f, v in covered if f == pointer]
        for m in MONEY.finditer(text):
            if not any(
                text.find(v) <= m.start() and text.find(v) + len(v) >= m.end()
                for v in spans
            ):
                _fail(f"{bill}: {m.group(0)!r} in {pointer} is not accounted for")
    vm = tables["validation_metadata"].get(bill)
    if vm is None:
        return
    pointers = {f for f, _ in covered}
    wanted = [f"validation_metadata.{k}" for k in VM_ESTIMATES if vm.get(k) is not None]
    wanted += [
        f"validation_metadata.external_analyses[{i}].estimate"
        for i, _ in enumerate(vm.get("external_analyses") or [])
    ]
    for pointer in wanted:
        if pointer not in pointers and not any(
            f.startswith(pointer.rsplit(".", 1)[0]) for f in pointers
        ):
            _fail(f"{bill}: {pointer} is not accounted for")


def _check_item(tables: dict, bill: str, item: dict) -> None:
    stored = field_value(tables, bill, item["field"])
    if isinstance(stored, str):
        if item["verbatim"] not in stored:
            _fail(f"{bill}: {item['verbatim']!r} not in {item['field']}")
    elif str(stored) != item["verbatim"] and json.dumps(stored) != item["verbatim"]:
        _fail(f"{bill}: {item['field']} is {stored!r}, not {item['verbatim']!r}")


def parse() -> list[dict]:
    tables, curation = load()
    research = tables["research"]
    statuses = [r["status"] for r in research.values()]
    if (len(research), statuses.count("published"), statuses.count("in_review")) != (
        BILLS,
        PUBLISHED,
        IN_REVIEW,
    ):
        _fail("the snapshot is not the 73 bills (45 published, 28 in review)")
    if set(curation) != set(research):
        _fail("curation does not cover exactly the snapshot's bills")
    rows = []
    for bill in sorted(curation):
        curated = curation[bill]
        r = research[bill]
        state = r["state"]
        headline = headline_year(tables["reform_impacts"][bill], curated)
        _check_completeness(tables, bill, curated)
        for item in curated["accounted"]:
            _check_item(tables, bill, item)
            if item["reason"] not in REASONS:
                _fail(f"{bill}: reason {item['reason']!r}")
        common = {
            "source": "tracker-state-bills",
            "country": "US",
            "bill": bill,
            "state": state,
            "title": r["title"],
            "tracker_status": r["status"],
            "tracker_url": r["url"],
            "metric": "revenue_change",
            "geography": state,
            "unit_concept": "usd",
            "headline_year": headline,
        }
        for e in curated["estimates"]:
            _check_item(tables, bill, e)
            stored = field_value(tables, bill, e["field"])
            if e["url"] is not None:
                vm = tables["validation_metadata"].get(bill) or {}
                if e["url"] != vm.get("fiscal_note_url") and e["url"] not in stored:
                    _fail(f"{bill} {e['id']}: url not in {e['field']}")
            if e["tier"] not in TIERS:
                _fail(f"{bill} {e['id']}: tier {e['tier']!r}")
            if e["value"] is None:
                status = "suppressed"
            else:
                status = "ok"
                if "-$" in e["verbatim"] and e["value"] >= 0:
                    _fail(f"{bill} {e['id']}: printed negative, staged {e['value']}")
            period = claim_period(e["period"], headline)
            if period["pe_years"] != e["pe_years"]:
                _fail(
                    f"{bill} {e['id']}: pe_years {e['pe_years']} != {period['pe_years']}"
                )
            rows.append(
                {
                    **common,
                    "estimate": e["id"],
                    "tier": e["tier"],
                    "claim_source": e["source"],
                    "publisher": e["publisher"],
                    "url": e["url"],
                    "program": e.get("measure")
                    and "md_local_income_tax"
                    or f"{state.lower()}_income_tax",
                    "pe_measure": e.get("measure") or f"{state.lower()}_income_tax",
                    "period_basis": e["period"]["basis"],
                    **period,
                    "statistic": e.get("statistic"),
                    "value": e["value"],
                    "value_verbatim": e["verbatim"],
                    "status": status,
                    "pe_status": e["status"],
                    "notes": e.get("notes", []),
                    "source_column": f"{e['field']}: {e['verbatim']}",
                }
            )
        absent = curated.get("fiscal_note_absent")
        if absent is not None:
            if absent["field"]:
                _check_item(tables, bill, absent)
            verbatim = absent["verbatim"] or "(no fiscal-note estimate stored)"
            rows.append(
                {
                    **common,
                    "estimate": "fiscal_note_absent",
                    "tier": "fiscal_note",
                    "claim_source": f"{state.lower()}_fiscal_note",
                    "publisher": None,
                    "url": None,
                    "program": f"{state.lower()}_income_tax",
                    "pe_measure": f"{state.lower()}_income_tax",
                    "period_basis": "no_estimate",
                    "period": headline,
                    "time_basis": "annual",
                    "pe_years": [headline],
                    "statistic": None,
                    "value": None,
                    "value_verbatim": verbatim,
                    "status": "suppressed",
                    "pe_status": "constructed",
                    "notes": [],
                    "source_column": f"{absent['field'] or 'research.key_findings'}: {verbatim}",
                }
            )
    if len(rows) != EXPECTED_ROWS:
        _fail(f"{len(rows)} rows, want {EXPECTED_ROWS}")
    return rows


def run() -> list[dict]:
    rows = parse()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    return rows


if __name__ == "__main__":
    out = run()
    print(f"wrote {len(out)} rows to {OUT}")
