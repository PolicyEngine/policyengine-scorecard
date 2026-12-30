"""Adapter: the state bills PolicyEngine's state legislative tracker approved
from the 2027 sessions on -> tidy claim rows (lane tracker-state-bills-2027).

Inputs:
    raw/tracker-state-bills-2027-<UTC time>.json  read-only snapshots of the
        tracker's research, reform_impacts and validation_metadata columns
        this lane uses, written by scorecard_db/sync_tracker_state_bills.py
        (the daily pull, .github/workflows/tracker-state-bills-pr.yml). Each
        holds the bills new to the lane or whose stored figures changed;
        SHA-256 pinned in source.json.
Output: data/externals/tracker-state-bills-2027.json, one row per claim, each
carrying the tracker's published estimates for its bill (pe_results, oldest
first) for the ingest to attach.

Claims, from each bill's latest record:
  - every validation_metadata.comparisons row (the tracker's contract,
    section 3), with its tier, kind and source; a row of kind "scorecard" is
    this repository's own claim for another bill (readiness_lookup's nearest
    scored bill, with its own pe_estimate), so it is not staged, nor is a row
    without a dollar estimate;
  - a fiscal-note claim without a value (suppressed) when no staged row is
    the state's fiscal note, as lane tracker-state-bills does.

Sources: a fiscal note (kind fiscal_note, or an official estimate from a
fiscal office or one the lane cannot place elsewhere) is <st>_fiscal_note; an
official estimate from a governor or budget office is <st>_executive; one from
legislators (a sponsor, caucus or chamber) is <st>_legislature, as is any
other row that names them; a think tank takes the slug earlier lanes stage it
under, else one made from its name.

Periods: a single fiscal year ("FY2028", "FY2027-28") is keyed on its end
year and compared with the tax year filed in it (fiscal 2027-28 from tax year
2027); a tax year ("2027", "TY2027") is itself; a row with no window, or one
the adapter cannot read, takes the tracker's analysis year. A multi-year row
keeps its window ("FY2027-2031" is period_start 2027, period_end 2031) and is
never compared (the contract: ratio and band null).

QC (any failure raises "QC failed"): every snapshot's SHA-256 is pinned and
every pin has its file; ids are plain research ids and states two-letter
codes; every record is approved and scored; claim ids stay unique.

Run (standard library only):
    python3 sources/tracker-state-bills-2027/adapter.py
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
SOURCE = HERE / "source.json"
OUT = HERE.parent.parent / "data" / "externals" / "tracker-state-bills-2027.json"
PREFIX = "tracker-state-bills-2027-"

BILL_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
STATE = re.compile(r"^[A-Z]{2}$")

# Official estimates: whose they are, read from the source's name.
FISCAL_OFFICE = re.compile(
    r"fiscal (?:note|impact|office|agency|analys|bureau|division|services"
    r"|research|affairs)|legislative (?:fiscal|budget|services|council|research"
    r"|analyst|reference)|\bLFO\b|\bLBO\b|\bLSA\b|\bLFA\b",
    re.I,
)
EXECUTIVE = re.compile(
    r"governor|office of (?:management|planning) and budget|\bOPB\b|\bOFM\b"
    r"|executive budget",
    re.I,
)
LEGISLATORS = re.compile(
    r"sponsor|caucus|senator|representative|\bsenate\b|\bhouse\b|\bassembly\b"
    r"|legislator|majority|minority",
    re.I,
)
# Think tanks: the slugs earlier lanes stage them under (app/src/sourceLabels.ts).
THINK_TANKS = (
    (re.compile(r"georgia budget (?:and|&) policy institute|\bGBPI\b", re.I), "gbpi"),
    (re.compile(r"idaho center for fiscal policy", re.I), "idaho_center_fiscal_policy"),
    (
        re.compile(
            r"massachusetts budget (?:and|&) policy center|\bmassbudget\b", re.I
        ),
        "mass_budget_policy_center",
    ),
    (re.compile(r"missouri budget project", re.I), "mo_budget_project"),
    (re.compile(r"\bNC budget (?:and|&) tax center", re.I), "nc_budget_tax_center"),
    (re.compile(r"\bUNC tax center", re.I), "unc_tax_center"),
    (re.compile(r"oklahoma policy institute", re.I), "ok_policy_institute"),
    (re.compile(r"economic progress institute", re.I), "economic_progress_institute"),
    (re.compile(r"tax foundation", re.I), "tax_foundation"),
    (
        re.compile(r"\bITEP\b|institute on taxation (?:and|&) economic policy", re.I),
        "itep",
    ),
    (
        re.compile(r"\bCBPP\b|center on budget (?:and|&) policy priorities", re.I),
        "cbpp",
    ),
    (re.compile(r"tax policy center|\bTPC\b", re.I), "tpc"),
    (re.compile(r"urban institute", re.I), "urban"),
    (
        re.compile(r"\bCRFB\b|committee for a responsible federal budget", re.I),
        "crfb",
    ),
)
# Sources whose relationship relationships.us_source_relationship assigns by
# a rule of their own; a slug made from a name never takes one of them.
RESERVED = frozenset({"census_stc", "jct", "irs_eitc_participation", "urban_sotsn"})

FY_ONE = re.compile(r"^FY\s?(\d{4})$", re.I)
SPAN = re.compile(
    r"^(?P<fy>FY\s?)?(?P<a>\d{4})\s*(?:[-–—]|to|through|thru)\s*(?:FY\s?)?"
    r"(?P<b>\d{4}|\d{2})$",
    re.I,
)
TAX_YEAR = re.compile(r"^(?:TY\s?|tax year\s+)?(\d{4})$", re.I)


def _fail(msg: str):
    raise ValueError(f"QC failed: {msg}")


def _number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def load(raw: Path = RAW, source: Path = SOURCE) -> list[tuple[str, dict]]:
    """(file name, snapshot) for every pinned snapshot, oldest first."""
    pins = json.loads(source.read_text()).get("raw_sha256") or {}
    files = sorted(raw.glob(f"{PREFIX}*.json")) if raw.is_dir() else []
    if sorted(p.name for p in files) != sorted(pins):
        _fail(f"snapshots {[p.name for p in files]} are not the pinned {sorted(pins)}")
    out = []
    for path in files:
        if hashlib.sha256(path.read_bytes()).hexdigest() != pins[path.name]:
            _fail(f"{path.name} does not match its pinned SHA-256")
        out.append((path.name, json.loads(path.read_text())))
    return out


def histories(snapshots: list[tuple[str, dict]]) -> dict[str, list[tuple[str, dict]]]:
    """Each bill's (snapshot, record) in time order."""
    out: dict[str, list] = {}
    for name, snap in snapshots:
        for entry in snap["bills"]:
            rec = {k: v for k, v in entry.items() if k != "change"}
            rid = rec["id"]
            if not BILL_ID.match(rid):
                _fail(f"{name}: id {rid!r}")
            if not STATE.match(rec["research"].get("state") or ""):
                _fail(f"{name}: {rid} state {rec['research'].get('state')!r}")
            if rec["research"].get("status") != "published" or not rec["research"].get(
                "approved_at"
            ):
                _fail(f"{name}: {rid} is not approved")
            ri = rec["reform_impacts"]
            if not _number(ri["budgetary_impact"]["stateRevenueImpact"]) or not (
                isinstance(ri["model_notes"].get("analysis_year"), int)
            ):
                _fail(f"{name}: {rid} is not scored")
            out.setdefault(rid, []).append((name, rec))
    return out


def slugify(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "_", name.lower().replace("&", " and "))
    return text.strip("_")[:64].rstrip("_") or "unnamed_source"


def claim_source(state: str, row: dict) -> str:
    st = state.lower()
    name = row.get("source") or ""
    if row.get("kind") == "fiscal_note":
        return f"{st}_fiscal_note"
    if row.get("tier") == "official":
        if FISCAL_OFFICE.search(name):
            return f"{st}_fiscal_note"
        if EXECUTIVE.search(name):
            return f"{st}_executive"
        if LEGISLATORS.search(name):
            return f"{st}_legislature"
        return f"{st}_fiscal_note"
    for pattern, slug in THINK_TANKS:
        if pattern.search(name):
            return slug
    if LEGISLATORS.search(name):
        return f"{st}_legislature"
    slug = slugify(name)
    return f"{st}_{slug}" if slug in RESERVED else slug


def claim_period(window, multi_year: bool, analysis_year: int) -> dict:
    """period, time_basis, period_basis and window fields for a claim, and
    the tax year PolicyEngine's single-year estimate must be for (None for
    a multi-year row, which is not compared)."""
    text = " ".join(str(window or "").split())
    span = SPAN.match(text)
    if multi_year:
        if span:
            a, b = int(span["a"]), span["b"]
            b = int(b) if len(b) == 4 else a // 100 * 100 + int(b)
            if a < b:
                fiscal = bool(span["fy"])
                return {
                    "period": b,
                    "time_basis": "fiscal_year" if fiscal else "annual",
                    "period_basis": "fiscal_years_total" if fiscal else "window_total",
                    "period_start": a,
                    "period_end": b,
                    "window_kind": "total",
                    "fy": None,
                    "tax_year": None,
                }
        return {
            "period": analysis_year,
            "time_basis": "annual",
            "period_basis": "multi_year_unstated",
            "period_start": None,
            "period_end": None,
            "window_kind": "total",
            "fy": None,
            "tax_year": None,
        }
    single = {"period_start": None, "period_end": None, "window_kind": None}
    m = FY_ONE.match(text)
    end = int(m[1]) if m else None
    if span and end is None:
        a, b = int(span["a"]), span["b"]
        b = int(b) if len(b) == 4 else a // 100 * 100 + int(b)
        if b == a + 1:
            end = b
    if end is not None:
        return {
            **single,
            "period": end,
            "time_basis": "fiscal_year",
            "period_basis": "state_fiscal_year",
            "fy": f"{end - 1}-{end % 100:02d}",
            "tax_year": end - 1,
        }
    m = TAX_YEAR.match(text)
    if m:
        return {
            **single,
            "period": int(m[1]),
            "time_basis": "annual",
            "period_basis": "tax_year",
            "fy": None,
            "tax_year": int(m[1]),
        }
    return {
        **single,
        "period": analysis_year,
        "time_basis": "annual",
        "period_basis": "year_unstated" if not text else "window_unread",
        "fy": None,
        "tax_year": analysis_year,
    }


def pe_results(history: list[tuple[str, dict]]) -> list[dict]:
    """The tracker's published estimates for a bill, oldest first: one per
    scoring run (computed_at), the latest snapshot's reading of each."""
    by_time: dict[str, dict] = {}
    for name, rec in history:
        ri = rec["reform_impacts"]
        by_time[str(ri.get("computed_at") or "")] = {
            "value": float(ri["budgetary_impact"]["stateRevenueImpact"]),
            "analysis_year": ri["model_notes"]["analysis_year"],
            "scored_via": ri["model_notes"].get("scored_via"),
            "computed_at": ri.get("computed_at") or "",
            "engine_version": ri.get("policyengine_us_version") or "unrecorded",
            "dataset_name": ri.get("dataset_name"),
            "dataset_version": ri.get("dataset_version"),
            "app_report_url": rec["research"].get("app_report_url"),
            "snapshot": name,
        }
    return [by_time[k] for k in sorted(by_time)]


def parse(snapshots: list[tuple[str, dict]] | None = None) -> list[dict]:
    snapshots = load() if snapshots is None else snapshots
    rows = []
    for bill, history in sorted(histories(snapshots).items()):
        name, rec = history[-1]
        research = rec["research"]
        state = research["state"]
        year = rec["reform_impacts"]["model_notes"]["analysis_year"]
        common = {
            "bill": bill,
            "state": state,
            "title": research.get("title") or bill,
            "tracker_url": research.get("url"),
            "session_year": research.get("session_year"),
            "approved_at": research.get("approved_at"),
            "review_pr_url": research.get("review_pr_url"),
            "app_report_url": research.get("app_report_url"),
            "analysis_year": year,
            "program": f"{state.lower()}_income_tax",
            "pe_results": pe_results(history),
        }
        staged, seen = [], {}
        for i, cmp in enumerate(rec["validation_metadata"]["comparisons"]):
            if cmp.get("kind") == "scorecard":
                continue
            if (cmp.get("unit") or "usd") != "usd" or not _number(cmp.get("estimate")):
                continue
            source = claim_source(state, cmp)
            period = claim_period(cmp.get("window"), bool(cmp.get("multi_year")), year)
            line = " ".join(str(cmp.get("source") or "").split()) or "unnamed source"
            key = (source, line, period["period"], period["period_basis"])
            seen[key] = seen.get(key, 0) + 1
            staged.append(
                {
                    **common,
                    "estimate": "comparison",
                    "claim_source": source,
                    "source_name": line,
                    "tier": cmp.get("tier"),
                    "kind": cmp.get("kind"),
                    "url": cmp.get("url"),
                    "note": cmp.get("note") or "",
                    "value": float(cmp["estimate"]),
                    "status": "ok",
                    "multi_year": bool(cmp.get("multi_year")),
                    "window": cmp.get("window"),
                    **period,
                    "source_row_id": str(seen[key]) if seen[key] > 1 else None,
                    "tracker_pe_estimate": cmp.get("pe_estimate"),
                    "tracker_ratio": cmp.get("ratio"),
                    "tracker_band": cmp.get("band"),
                    "source_column": (
                        f"raw/{name}: {bill} validation_metadata.comparisons[{i}]"
                    ),
                }
            )
        rows += staged
        fiscal = f"{state.lower()}_fiscal_note"
        if not any(r["claim_source"] == fiscal for r in staged):
            rows.append(
                {
                    **common,
                    "estimate": "fiscal_note_absent",
                    "claim_source": fiscal,
                    "source_name": "Fiscal note",
                    "tier": "official",
                    "kind": "fiscal_note",
                    "url": None,
                    "note": "",
                    "value": None,
                    "status": "suppressed",
                    "multi_year": False,
                    "window": None,
                    **claim_period(None, False, year),
                    "period_basis": "no_estimate",
                    "source_row_id": None,
                    "tracker_pe_estimate": None,
                    "tracker_ratio": None,
                    "tracker_band": None,
                    "source_column": (
                        f"raw/{name}: {bill} validation_metadata.comparisons "
                        "(no fiscal-note row)"
                    ),
                }
            )
    return rows


def run() -> list[dict]:
    rows = parse()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    return rows


if __name__ == "__main__":
    out = run()
    print(f"wrote {len(out)} rows to {OUT}")
