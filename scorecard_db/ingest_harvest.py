"""Run all seven 2026-08-02 harvest adapters and sync the lane feed.

The CBO budget options of December 2026 (ingest_cbo_budget_options, lane
cbo-budget-options) run here too: a later CBO publication with claims in
the same source and the same lane machinery.

Each adapter sets its DB lane; this runner then mirrors those lanes into
data/lanes.json (the repo-committed mission-control feed the app reads,
which ingest_platform seeds the DB from on rebuild).

    PYTHONPATH=. python -m scorecard_db.ingest_harvest data/scorecard.db
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import stat
from collections import Counter
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import (
    ingest_budget_lab,
    ingest_cbo,
    ingest_cbo_budget_options,
    ingest_cpsp,
    ingest_jct,
    ingest_pwbm,
    ingest_tax_foundation,
    ingest_tpc,
)
from .baselines import register_baselines
from .db import ScorecardDB
from .harvest import REPO

ADAPTERS = {
    "jct": ingest_jct,
    "tpc": ingest_tpc,
    "budget_lab": ingest_budget_lab,
    "cpsp": ingest_cpsp,
    "cbo": ingest_cbo,
    "pwbm": ingest_pwbm,
    "tax_foundation": ingest_tax_foundation,
    "cbo_budget_options": ingest_cbo_budget_options,
}

# Lane feed metadata for the lanes each adapter writes (id -> feed entry
# fields beyond stage/note/updated, which mirror the DB lane). Every entry
# carries an explicit country: appended feed entries must never rely on the
# app's missing-country-means-US default (sync_lane_feed enforces this).
LANE_FEED = {
    "jct-reform-scores": {
        "source": "JCT",
        "area": "tax expenditures + revenue estimates",
        "mode": 2,
        "country": "US",
    },
    "tpc-distribution": {
        "source": "TPC",
        "area": "distribution tables",
        "mode": 2,
        "country": "US",
    },
    "cbo-baseline": {
        "source": "CBO",
        "area": "Feb-2026 baseline workbooks",
        "mode": 1,
        "country": "US",
    },
    "cbo-cost-estimates": {
        "source": "CBO",
        "area": "per-bill cost estimates",
        "mode": 2,
        "country": "US",
    },
    "pwbm-reform-scores": {
        "source": "PWBM",
        "area": "reform scores + distributions",
        "mode": 2,
        "country": "US",
    },
    "tax-foundation-scores": {
        "source": "Tax Foundation",
        "area": "revenue + tariff scores",
        "mode": 2,
        "country": "US",
    },
    "budget-lab-scores": {
        "source": "Budget Lab",
        "area": "budget + distribution scores",
        "mode": 2,
        "country": "US",
    },
    "cpsp-poverty": {
        "source": "Columbia CPSP",
        "area": "US poverty statistics",
        "mode": 1,
        "country": "US",
    },
    "cbo-budget-options": {
        "source": "CBO",
        "area": "budget options (Dec. 2026, one from Dec. 2024)",
        "mode": 2,
        "country": "US",
    },
}


def sync_lane_feed(
    db: ScorecardDB,
    feed_path: Path,
    updated: str,
    lanes: dict | None = None,
) -> int:
    """Merge DB lane rows into the committed feed. `lanes` maps lane id ->
    display meta; defaults to this module's harvest registry (other
    exporters pass their own — the merge only touches listed ids).

    The top-level freshness date is the newer of the existing stamp and
    the caller's date. Each lane's own stamp comes from its DB row.
    """
    feed_path = feed_path.resolve()
    lock_path = feed_path.with_name(f".{feed_path.name}.lock")
    # Keep the lock file so waiting and future callers lock the same inode.
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        feed = json.loads(feed_path.read_text())
        by_id = {lane["id"]: lane for lane in feed["lanes"]}
        n = 0
        for lane_id, meta in (LANE_FEED if lanes is None else lanes).items():
            row = db.conn.execute(
                "SELECT stage, detail, updated_at FROM lanes WHERE lane = ?",
                (lane_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"lane {lane_id} missing from DB after ingest")
            entry = by_id.get(lane_id)
            if entry is None:
                # A newly appended entry must state its country explicitly:
                # the app's countryOf() defaults a missing key to "US", so a
                # country-less append would silently file a UK lane under US.
                if "country" not in meta:
                    raise ValueError(
                        f"lane {lane_id}: feed meta has no 'country' — appended "
                        "lane entries must carry it explicitly (missing country "
                        "renders as US in the app)"
                    )
                entry = {"id": lane_id, **meta}
                feed["lanes"].append(entry)
                by_id[lane_id] = entry
            entry.update(
                stage=row["stage"],
                running=False,
                updated=row["updated_at"],
                note=row["detail"],
            )
            n += 1
        # Lane writers run independently and some source modules carry an older
        # pinned update date. Never let a later build/test step regress the feed's
        # top-level freshness marker (the BE 2026-08-21 lane used to be followed
        # by a UK 2026-08-19 sync). Non-date legacy placeholders such as "old" are
        # replaced by the incoming date.
        try:
            existing_date = date.fromisoformat(feed.get("updated", ""))
            incoming_date = date.fromisoformat(updated)
        except (TypeError, ValueError):
            feed["updated"] = updated
        else:
            feed["updated"] = max(existing_date, incoming_date).isoformat()
        temporary = NamedTemporaryFile(
            mode="w",
            dir=feed_path.parent,
            prefix=f".{feed_path.name}.",
            suffix=".tmp",
            delete=False,
        )
        try:
            with temporary:
                temporary.write(json.dumps(feed, indent=1) + "\n")
                os.fchmod(temporary.fileno(), stat.S_IMODE(feed_path.stat().st_mode))
            os.replace(temporary.name, feed_path)
        finally:
            Path(temporary.name).unlink(missing_ok=True)
    return n


# Harvest source -> mission-control lane. CBO splits by the claim's world
# (see advance_computed_lanes): baseline-framework claims are the outlook
# workbooks, the budget-option worlds (ingest_cbo_budget_options, and the
# reform-validation registry's option from the December 2024 edition) are
# their own lane, and other policy_ref claims are cost-estimate scores.
_SOURCE_LANES = {
    "jct": "jct-reform-scores",
    "tpc": "tpc-distribution",
    "cpsp": "cpsp-poverty",
    "pwbm": "pwbm-reform-scores",
    "tax_foundation": "tax-foundation-scores",
    "budget_lab": "budget-lab-scores",
}

BUDGET_OPTION_PREFIX = "cbo_options_2026_"
# Budget options from earlier editions, staged elsewhere: CBO's Options for
# Reducing the Deficit: 2025 to 2034 (December 2024), option "Increase
# Individual Income Tax Rates on Ordinary Income", alternative 1, in the
# reform-validation registry (scored against pre-OBBBA current law).
EARLIER_BUDGET_OPTIONS = frozenset({"federal.cbo_rates_plus_1pt"})
_COMPUTED_PREFIX = re.compile(r"^\d+ of \d+ claims computed — ")
_HARVEST_SOURCES_SQL = "('jct','tpc','cpsp','pwbm','tax_foundation','budget_lab','cbo')"


def _harvest_lane(source: str, reform_json: str) -> str:
    if source != "cbo":
        return _SOURCE_LANES[source]
    reform = json.loads(reform_json)
    if reform["framework"] == "baseline":
        return "cbo-baseline"
    policy = (reform.get("reform") or {}).get("policy") or ""
    if policy.startswith(BUDGET_OPTION_PREFIX) or policy in EARLIER_BUDGET_OPTIONS:
        return "cbo-budget-options"
    return "cbo-cost-estimates"


def advance_computed_lanes(db_path: Path, feed_path: Path | None = None) -> dict:
    """Advance harvest lanes ingested -> computed once PE values exist
    for their claims.

    The adapters run early in the build chain and only know staging;
    results attach later (reform_validation, campaign_us), so this runs
    after campaign_us and derives each lane's stage from the DB itself.
    A claim counts as computed when its latest result, ordered as the feed
    orders them (computed_at, then id), carries a PolicyEngine value: the
    rule the populations feed and the app use for "with a value". A
    valueless pe_gap or mismatch that is a claim's latest row does not
    count. Any lane with a counted claim moves to computed, its note gains
    a "N of M claims computed" prefix, and updated_at becomes the latest
    counted computed_at date so the feed shows when compute actually
    landed. Lanes already past computed are never regressed. Deterministic
    and idempotent (the prefix is replaced, not stacked)."""
    db = ScorecardDB(db_path)
    lane_of: dict[str, str] = {}
    claim_totals: Counter = Counter()
    for row in db.conn.execute(
        "SELECT claim_id, source, reform_json FROM external_scores"
        f" WHERE source IN {_HARVEST_SOURCES_SQL}"
    ):
        lane = _harvest_lane(row["source"], row["reform_json"])
        lane_of[row["claim_id"]] = lane
        claim_totals[lane] += 1

    computed: Counter = Counter()
    latest: dict[str, str] = {}
    for row in db.conn.execute(
        "SELECT s.claim_id, substr(r.computed_at, 1, 10) AS d"
        " FROM external_scores s JOIN pe_results r ON r.id = ("
        "SELECT id FROM pe_results WHERE claim_id = s.claim_id"
        " ORDER BY computed_at DESC, id DESC LIMIT 1)"
        f" WHERE s.source IN {_HARVEST_SOURCES_SQL}"
        " AND r.computed_value IS NOT NULL"
    ):
        lane = lane_of.get(row["claim_id"])
        if lane is None:
            continue  # a claim added after the first read
        computed[lane] += 1
        latest[lane] = max(latest.get(lane, ""), row["d"] or "")

    advanced = {}
    for lane, n in sorted(computed.items()):
        current = db.conn.execute(
            "SELECT stage, detail FROM lanes WHERE lane = ?", (lane,)
        ).fetchone()
        if current is None:
            raise ValueError(f"lane {lane} missing from DB before advance")
        if current["stage"] not in ("registered", "cataloged", "ingested"):
            continue  # never regress diagnosing/published lanes
        detail = (
            f"{n} of {claim_totals[lane]} claims computed — "
            + _COMPUTED_PREFIX.sub("", current["detail"])
        )
        db.set_lane(lane, "computed", detail, latest[lane])
        advanced[lane] = f"{n} computed, updated {latest[lane]}"

    if advanced:
        sync_lane_feed(
            db,
            feed_path or REPO / "data" / "lanes.json",
            max(latest[lane] for lane in advanced),
            lanes={lane: LANE_FEED[lane] for lane in advanced},
        )
    db.close()
    return {"lanes_advanced": advanced}


def ingest(db_path: Path) -> dict:
    stats = {}
    for name, adapter in ADAPTERS.items():
        stats[name] = adapter.ingest(db_path)
    db = ScorecardDB(db_path)
    stats["baselines_registered"] = register_baselines(db)
    stats["lanes_synced"] = sync_lane_feed(
        db, REPO / "data" / "lanes.json", "2026-08-02"
    )
    stats["coverage"] = db.coverage()
    stats["claims_by_source"] = {
        r["source"]: r["n"]
        for r in db.conn.execute(
            "SELECT source, COUNT(*) n FROM external_scores GROUP BY source"
        )
    }
    db.close()
    return stats


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(out), indent=1))
