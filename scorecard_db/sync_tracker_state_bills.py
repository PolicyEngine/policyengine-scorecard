"""Pull the state bills the state legislative tracker has approved and scored
into lane tracker-state-bills-2027.

Approved: ``research.status = 'published'`` and ``research.approved_at`` set,
both written by the tracker's publish-bill.yml when the bill's review PR
merges. Scored: a ``reform_impacts`` row with ``computed = true``, a numeric
``budgetary_impact.stateRevenueImpact`` and the year it is for
(``model_notes.analysis_year``). Bills in the 2026 snapshot
(sources/tracker-state-bills/raw/) stay in lane tracker-state-bills.

Two commands, both standard library only. The module imports nothing from
this repository, so the workflow runs it as ``python3 -I path/to/this.py``:

    fetch  read the tracker's database read-only through Supabase's REST API
           and write each approved, scored state bill's record: the columns
           this lane uses and nothing else. The address and read key come
           from TRACKER_SUPABASE_URL and TRACKER_SUPABASE_ANON_KEY in the
           environment; neither is ever printed or written, and an error
           names only the table and the HTTP status.
    stage  compare those records with the lane's committed snapshots. When a
           bill is new, or its stored figures changed, write one dated
           snapshot of those bills to sources/tracker-state-bills-2027/raw/,
           pin its SHA-256 in source.json, and write the run's plan (JSON)
           and summary (Markdown, the pull request's body). With nothing new
           it writes no file under the repository: the plan says "none".

    python3 -I scorecard_db/sync_tracker_state_bills.py fetch --out bills.json
    python3 -I scorecard_db/sync_tracker_state_bills.py stage --repo . \\
        --fetched bills.json --plan plan.json --summary summary.md

Running stage again on its own output finds nothing new, so a rerun proposes
nothing (the workflow's idempotency).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

LANE = "tracker-state-bills-2027"
LANE_DIR = Path("sources") / LANE
RAW_DIR = LANE_DIR / "raw"
SNAPSHOT_PREFIX = f"{LANE}-"
SNAPSHOT_2026_DIR = Path("sources") / "tracker-state-bills" / "raw"

URL_ENV = "TRACKER_SUPABASE_URL"
KEY_ENV = "TRACKER_SUPABASE_ANON_KEY"
USER_AGENT = "policyengine-scorecard tracker-state-bills-2027 sync"
PAGE = 1000
ID_CHUNK = 100

RESEARCH_COLUMNS = (
    "id",
    "state",
    "type",
    "status",
    "title",
    "url",
    "description",
    "session_name",
    "session_year",
    "bill_text_url",
    "app_report_id",
    "app_report_url",
    "review_pr_url",
    "approved_at",
)
IMPACT_COLUMNS = (
    "id",
    "computed",
    "computed_at",
    "policyengine_us_version",
    "dataset_name",
    "dataset_version",
    "budgetary_impact",
    "model_notes",
)
VALIDATION_COLUMNS = ("id", "comparisons")
# The comparison row of the tracker's docs/APP_V3_BILL_CONTRACT.md, section 3.
COMPARISON_KEYS = (
    "source",
    "tier",
    "kind",
    "estimate",
    "unit",
    "window",
    "multi_year",
    "pe_estimate",
    "ratio",
    "band",
    "url",
    "note",
)
MODEL_NOTES_KEYS = ("analysis_year", "scored_via")

BILL_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
STATE = re.compile(r"^[A-Z]{2}$")
TAKEN_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
# The App v3 report link the tracker stores; anything else is not linked.
REPORT_URL = re.compile(r"^https://policyengine\.org/us/report/[A-Za-z0-9-]+$")


class SyncError(Exception):
    """A failure whose message is safe to print: it never holds the
    tracker's address or key."""


# ============== Fetch ==============


def key_headers(key: str) -> dict[str, str]:
    """Supabase takes a new key (``sb_publishable_...``) in ``apikey`` only;
    an old key is a JWT and also goes in ``Authorization`` (the tracker's
    readiness_lookup.supabase_key_headers)."""
    headers = {"apikey": key}
    if not key.startswith("sb_"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _base_url(raw: str) -> str:
    parts = urllib.parse.urlsplit(raw.strip())
    if parts.scheme != "https" or not parts.netloc or parts.query or parts.fragment:
        raise SyncError(f"{URL_ENV} is not an https address")
    return f"https://{parts.netloc}{parts.path.rstrip('/')}"


def _get(base: str, key: str, table: str, params: dict, opener) -> list:
    query = urllib.parse.urlencode(params, safe="(),.*")
    request = urllib.request.Request(
        f"{base}/rest/v1/{table}?{query}",
        headers={
            **key_headers(key),
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with opener(request, timeout=60) as response:
            rows = json.load(response)
    except urllib.error.HTTPError as err:
        raise SyncError(f"reading {table} failed: HTTP {err.code}") from None
    except Exception as err:  # noqa: BLE001 - the message is rebuilt below
        raise SyncError(f"reading {table} failed: {type(err).__name__}") from None
    if not isinstance(rows, list):
        raise SyncError(f"reading {table} returned {type(rows).__name__}, not rows")
    return rows


def _paged(base, key, table, params, opener) -> list:
    rows, offset = [], 0
    while True:
        page = _get(
            base, key, table, {**params, "limit": PAGE, "offset": offset}, opener
        )
        rows += page
        if len(page) < PAGE:
            return rows
        offset += PAGE


def _by_id(base, key, table, columns, ids, opener) -> dict:
    out = {}
    for i in range(0, len(ids), ID_CHUNK):
        chunk = ids[i : i + ID_CHUNK]
        params = {
            "select": ",".join(columns),
            "id": f"in.({','.join(chunk)})",
            "order": "id.asc",
        }
        for row in _paged(base, key, table, params, opener):
            out[row["id"]] = row
    return out


def _number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _model_notes(raw) -> dict:
    """model_notes is TEXT holding JSON (older rows hold a JSON string)."""
    notes = raw
    for _ in range(2):
        if isinstance(notes, str):
            try:
                notes = json.loads(notes)
            except json.JSONDecodeError:
                return {}
    return notes if isinstance(notes, dict) else {}


def record(research: dict, impact: dict | None, validation: dict | None):
    """The lane's record of one bill, or (None, reason) when it is not
    scored. Only the columns the lane uses, under their own table and
    column names."""
    if not impact or impact.get("computed") is not True:
        return None, "no computed reform_impacts row"
    revenue = (impact.get("budgetary_impact") or {}).get("stateRevenueImpact")
    if not _number(revenue):
        return None, "no stateRevenueImpact"
    notes = _model_notes(impact.get("model_notes"))
    year = notes.get("analysis_year")
    if not (isinstance(year, int) and not isinstance(year, bool)):
        return None, "no model_notes.analysis_year"
    comparisons = (validation or {}).get("comparisons") or []
    if not isinstance(comparisons, list):
        comparisons = []
    return {
        "id": research["id"],
        "research": {k: research.get(k) for k in RESEARCH_COLUMNS},
        "reform_impacts": {
            "computed_at": impact.get("computed_at"),
            "policyengine_us_version": impact.get("policyengine_us_version"),
            "dataset_name": impact.get("dataset_name"),
            "dataset_version": impact.get("dataset_version"),
            "budgetary_impact": {"stateRevenueImpact": revenue},
            "model_notes": {k: notes.get(k) for k in MODEL_NOTES_KEYS},
        },
        "validation_metadata": {
            "comparisons": [
                {k: row.get(k) for k in COMPARISON_KEYS}
                for row in comparisons
                if isinstance(row, dict)
            ]
        },
    }, None


def fetch(env=None, opener=None, now=None) -> dict:
    """Every approved, scored state bill the tracker holds, as records."""
    env = os.environ if env is None else env
    opener = opener or urllib.request.urlopen
    raw_url, key = env.get(URL_ENV, "").strip(), env.get(KEY_ENV, "").strip()
    if not raw_url or not key:
        raise SyncError(f"{URL_ENV} and {KEY_ENV} must both be set")
    base = _base_url(raw_url)
    research = _paged(
        base,
        key,
        "research",
        {
            "select": ",".join(RESEARCH_COLUMNS),
            "status": "eq.published",
            "approved_at": "not.is.null",
            "or": "(type.eq.bill,type.is.null)",
            "state": "not.in.(US,all)",
            "order": "id.asc",
        },
        opener,
    )
    skipped, kept = [], []
    for row in research:
        # The query asks for these; they are checked here as well, so a
        # change on the tracker's side cannot let an unapproved bill through.
        if not (
            row.get("status") == "published"
            and row.get("approved_at")
            and row.get("type") in ("bill", None)
            and row.get("state") not in ("US", "all")
        ):
            continue
        rid = row.get("id")
        if not isinstance(rid, str) or not BILL_ID.match(rid):
            skipped.append({"id": None, "reason": "id is not a plain research id"})
            continue
        if not isinstance(row.get("state"), str) or not STATE.match(row["state"]):
            skipped.append({"id": rid, "reason": "state is not a two-letter code"})
            continue
        kept.append(row)
    ids = [row["id"] for row in kept]
    impacts = _by_id(base, key, "reform_impacts", IMPACT_COLUMNS, ids, opener)
    validation = _by_id(
        base, key, "validation_metadata", VALIDATION_COLUMNS, ids, opener
    )
    bills = []
    for row in kept:
        rec, reason = record(row, impacts.get(row["id"]), validation.get(row["id"]))
        if rec is None:
            skipped.append({"id": row["id"], "reason": reason})
        else:
            bills.append(rec)
    taken = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    bills.sort(key=lambda b: b["id"])
    return {"taken_at": taken, "bills": bills, "skipped": skipped}


# ============== Stage ==============


def _dump(payload) -> str:
    return json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def snapshots(repo: Path) -> list[Path]:
    """The lane's committed snapshots, oldest first (names sort by time)."""
    raw = repo / RAW_DIR
    if not raw.is_dir():
        return []
    return sorted(raw.glob(f"{SNAPSHOT_PREFIX}*.json"))


def staged_records(repo: Path) -> dict[str, dict]:
    """Each staged bill's latest record, without its change marker."""
    out = {}
    for path in snapshots(repo):
        for entry in json.loads(path.read_text())["bills"]:
            out[entry["id"]] = {k: v for k, v in entry.items() if k != "change"}
    return out


def ids_2026(repo: Path) -> set[str]:
    out = set()
    for path in sorted((repo / SNAPSHOT_2026_DIR).glob("*.json")):
        out |= {row["id"] for row in json.loads(path.read_text())["research"]}
    if not out:
        raise SyncError(f"no 2026 snapshot under {SNAPSHOT_2026_DIR}")
    return out


def _check_fetched(fetched: dict) -> None:
    if not TAKEN_AT.match(str(fetched.get("taken_at", ""))):
        raise SyncError("the fetched records have no taken_at timestamp")
    seen = set()
    for rec in fetched.get("bills", []):
        rid = rec.get("id")
        if not isinstance(rid, str) or not BILL_ID.match(rid) or rid in seen:
            raise SyncError("the fetched records hold a bad or repeated id")
        seen.add(rid)
        if set(rec) != {"id", "research", "reform_impacts", "validation_metadata"}:
            raise SyncError(f"{rid}: the fetched record has unexpected fields")
        if rec["research"].get("id") != rid:
            raise SyncError(f"{rid}: research.id differs from the record's id")


def _money(value) -> str:
    if not _number(value):
        return "—"
    sign = "−" if value < 0 else ""
    v = abs(value)
    if v >= 1e9:
        return f"{sign}${v / 1e9:,.2f}B"
    if v >= 1e6:
        return f"{sign}${v / 1e6:,.1f}M"
    return f"{sign}${v:,.0f}"


def _text(value, limit: int = 120) -> str:
    """Tracker text, safe in a Markdown table: one line, no pipes, and no
    @-mention (GitHub would notify whoever it names)."""
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text.replace("|", "\\|").replace("@", "@​")


def _row_key(row: dict) -> tuple:
    return (row.get("source"), row.get("kind"), row.get("window"))


def _engine(rec: dict) -> str:
    ri = rec["reform_impacts"]
    return f"policyengine-us {ri.get('policyengine_us_version') or '?'}"


def _dataset(rec: dict) -> str:
    ri = rec["reform_impacts"]
    return " ".join(
        str(x) for x in (ri.get("dataset_name"), ri.get("dataset_version")) if x
    )


def _estimate(rec: dict) -> float:
    return rec["reform_impacts"]["budgetary_impact"]["stateRevenueImpact"]


def changes(old: dict, new: dict) -> list[str]:
    """What changed in a bill's stored figures, each as old → new."""
    out = []
    if _estimate(old) != _estimate(new):
        out.append(
            f"PolicyEngine estimate {_money(_estimate(old))} → {_money(_estimate(new))}"
        )
    for label, get in (
        ("year", lambda r: r["reform_impacts"]["model_notes"].get("analysis_year")),
        ("engine", _engine),
        ("dataset", _dataset),
        ("scored at", lambda r: r["reform_impacts"].get("computed_at")),
    ):
        if get(old) != get(new):
            out.append(f"{label} {_text(get(old), 60)} → {_text(get(new), 60)}")
    before = {_row_key(r): r for r in old["validation_metadata"]["comparisons"]}
    after = {_row_key(r): r for r in new["validation_metadata"]["comparisons"]}
    for key in sorted(set(before) | set(after), key=lambda k: tuple(map(str, k))):
        name = _text(f"{key[0]} ({key[2] or 'year unstated'})", 80)
        if key not in after:
            out.append(f"comparison {name} removed")
        elif key not in before:
            out.append(f"comparison {name} added: {_money(after[key]['estimate'])}")
        elif before[key] != after[key]:
            a, b = before[key].get("estimate"), after[key].get("estimate")
            detail = (
                f"{_money(a)} → {_money(b)}"
                if a != b
                else ", ".join(
                    k
                    for k in COMPARISON_KEYS
                    if before[key].get(k) != after[key].get(k)
                )
                + " changed"
            )
            out.append(f"comparison {name} {detail}")
    for column in RESEARCH_COLUMNS:
        if old["research"].get(column) != new["research"].get(column):
            out.append(f"{column} changed")
    return out


def title_for(new: int, updated: int) -> str:
    def bills(n):
        return f"{n} state {'bill' if n == 1 else 'bills'}"

    if new and updated:
        return (
            f"Add {bills(new)} the tracker approved to the scorecard, "
            f"and update {updated}"
        )
    if new:
        return f"Add {bills(new)} the tracker approved to the scorecard"
    return f"Update {bills(updated)} from the tracker in the scorecard"


def summary(snapshot_name: str, taken_at: str, entries: list, staged: dict) -> str:
    new = [e for e in entries if e["change"] == "new"]
    updated = [e for e in entries if e["change"] == "updated"]
    lines = [
        "The state legislative tracker approved and scored these state bills, "
        "or changed their stored figures, since the scorecard last read it. "
        f"This pull request stages them in lane `{LANE}` "
        f"(`{RAW_DIR / snapshot_name}`, read {taken_at}) and rebuilds the feeds.",
        "",
        "Each comparison row the tracker stored becomes a claim, except rows of "
        "kind `scorecard` (this repository's own claims for other bills); a "
        "multi-year row is staged but not compared. A bill with no fiscal-note "
        "row gets a fiscal-note claim without a value. PolicyEngine's value is "
        "the tracker's published estimate, with the engine and dataset it stored.",
    ]
    if new:
        lines += [
            "",
            f"New ({len(new)}):",
            "",
            "| Bill | Title | PolicyEngine estimate | Year | Comparison rows | Engine |",
            "|---|---|---:|---:|---:|---|",
        ]
        for e in new:
            year = e["reform_impacts"]["model_notes"].get("analysis_year")
            report = str(e["research"].get("app_report_url") or "")
            bill = (
                f"[`{e['id']}`]({report})"
                if REPORT_URL.match(report)
                else f"`{e['id']}`"
            )
            lines.append(
                f"| {bill} | {_text(e['research'].get('title'))} | "
                f"{_money(_estimate(e))} | {year} | "
                f"{len(e['validation_metadata']['comparisons'])} | {_text(_engine(e))} |"
            )
    if updated:
        lines += ["", f"Updated ({len(updated)}):", ""]
        for e in updated:
            record_now = {k: v for k, v in e.items() if k != "change"}
            what = "; ".join(changes(staged[e["id"]], record_now))
            lines.append(f"- `{e['id']}`: {what}")
    return "\n".join(lines) + "\n"


def stage(repo: Path, fetched: dict) -> tuple[dict, str | None]:
    """(plan, summary). Writes the snapshot and the source.json pin only
    when a bill is new or changed."""
    _check_fetched(fetched)
    skip = ids_2026(repo)
    staged = staged_records(repo)
    current = {r["id"]: r for r in fetched["bills"] if r["id"] not in skip}
    entries = []
    for rid in sorted(current):
        if rid not in staged:
            entries.append({"change": "new", **current[rid]})
        elif staged[rid] != current[rid]:
            entries.append({"change": "updated", **current[rid]})
    withdrawn = sorted(set(staged) - set(current))
    plan = {
        "action": "none",
        "approved_and_scored": len(fetched["bills"]),
        "in_2026_lane": len(set(r["id"] for r in fetched["bills"]) & skip),
        "new": [e["id"] for e in entries if e["change"] == "new"],
        "updated": [e["id"] for e in entries if e["change"] == "updated"],
        "withdrawn": withdrawn,
        "not_scored": [s["id"] for s in fetched.get("skipped", []) if s.get("id")],
    }
    if not entries:
        return plan, None
    stamp = fetched["taken_at"].replace("-", "").replace(":", "")
    name = f"{SNAPSHOT_PREFIX}{stamp}.json"
    path = repo / RAW_DIR / name
    if path.exists():
        raise SyncError(f"{RAW_DIR / name} already exists")
    snapshot = {
        "_snapshot": {
            "taken_at": fetched["taken_at"],
            "database": (
                "PolicyEngine state legislative tracker, read through its REST "
                "API with a read-only key; no credentials or database address "
                "are stored here"
            ),
            "selection": (
                "research rows with status 'published', approved_at set, type "
                "'bill' (or none) and a state code, whose reform_impacts row is "
                "computed with a stateRevenueImpact and model_notes.analysis_year, "
                "and which the 2026 snapshot (sources/tracker-state-bills/raw/) "
                "does not hold; only bills new to this lane or whose stored "
                "figures changed since its last snapshot"
            ),
            "columns": {
                "research": list(RESEARCH_COLUMNS),
                "reform_impacts": [
                    "computed_at",
                    "policyengine_us_version",
                    "dataset_name",
                    "dataset_version",
                    "budgetary_impact.stateRevenueImpact",
                    *[f"model_notes.{k}" for k in MODEL_NOTES_KEYS],
                ],
                "validation_metadata": [f"comparisons[].{k}" for k in COMPARISON_KEYS],
            },
            "counts": {"new": len(plan["new"]), "updated": len(plan["updated"])},
        },
        "bills": entries,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    text = _dump(snapshot)
    path.write_text(text)
    source = repo / LANE_DIR / "source.json"
    meta = json.loads(source.read_text())
    pins = dict(meta.get("raw_sha256") or {})
    pins[name] = hashlib.sha256(text.encode()).hexdigest()
    meta["raw_sha256"] = dict(sorted(pins.items()))
    meta["fetched"] = fetched["taken_at"][:10]
    source.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    plan.update(
        action="stage",
        snapshot=str(RAW_DIR / name),
        title=title_for(len(plan["new"]), len(plan["updated"])),
    )
    return plan, summary(name, fetched["taken_at"], entries, staged)


# ============== CLI ==============


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--out", required=True)
    s = sub.add_parser("stage")
    s.add_argument("--repo", required=True)
    s.add_argument("--fetched", required=True)
    s.add_argument("--plan", required=True)
    s.add_argument("--summary", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            fetched = fetch()
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(_dump(fetched))
            print(
                f"{len(fetched['bills'])} approved, scored state bills read; "
                f"{len(fetched['skipped'])} approved but not scored"
            )
            for s in fetched["skipped"]:
                print(f"  not taken: {s['id'] or '(bad id)'}: {s['reason']}")
            return 0
        fetched = json.loads(Path(args.fetched).read_text())
        plan, text = stage(Path(args.repo), fetched)
    except SyncError as err:
        print(f"::error::{err}", file=sys.stderr)
        return 1
    Path(args.plan).write_text(json.dumps(plan, indent=1) + "\n")
    if text is not None:
        Path(args.summary).write_text(text)
    for rid in plan["withdrawn"]:
        print(f"::warning::{rid} is staged in {LANE} but no longer approved and scored")
    print(
        f"{plan['action']}: {len(plan['new'])} new, {len(plan['updated'])} updated "
        f"of {plan['approved_and_scored']} approved, scored bills "
        f"({plan['in_2026_lane']} in the 2026 lane)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
