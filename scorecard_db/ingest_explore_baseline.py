"""Ingest the outside figures beside the app's Explore page and their
us-6.20.2 PE counterparts (lane explore-baseline, issue #275).

Explore (policyengine-app-v2 PR #1576, /us/explore) shows 2026 current-law
values by nation, State and congressional district. This lane stages the
outside figures for every Explore measure that had no scorecard claim, and
attaches the Explore values themselves as PE results. Inputs:

    data/externals/explore-baseline.json   the adapter's tidy rows (QC'd
        there): the app's admin_by_state.csv (USDA FNS, CMS, SSA, IRS SOI,
        HHS ACF, MACPAC, SSA Trustees) and ACS 2024 1-year tables B19083,
        B19013 and B22001 (nation, States, 436 districts)
    sources/explore-baseline/pe/us-6.20.2.json  the Explore values
        (pipeline/campaign_us/explore_baseline.py, from the app's 2026.json,
        with its receipt and sha256)
    sources/explore-baseline/measures.json  which Explore value each claim
        family compares with, and how it is formed (one home for the
        arithmetic: the app view reads the same file)
    sources/explore-baseline/annotations.json  concept deltas, each with a
        basis

Claims: one per adapter row. ``source`` is the publisher series
(usda_fns, cms_marketplace, cms_medicaid, macpac, ssa, ssa_trustees,
irs_soi_state, hhs_acf, census_acs), so a re-ingest owns exactly these
rows. ``statistic`` names the series line, so two lines of one table
(SOI's nonrefundable CTC/ODC and ACTC) never share a claim id.

Boundary note: the admin figures are administrative outturns, which the
2026-08-02 boundary ruling (issue #6) routes to Chronicle. They are claims
here by exception, as Census STC is (#176), so Explore can show an outside
figure beside each value; #275 asks Max to confirm.

Results: a claim gets the Explore value when its family has an attached
comparison in measures.json. Three SOI families have none (ACTC returns,
and both CTC amount lines): Explore reports ctc_value whole, so they stay
claims without a result, and the Explore view sums the two amount lines.
Every result is 2026 against the source's own year, and carries the
vintage annotation; none is ``comparable``.

calibration_relationship: relationships.explore_baseline_relationship,
read from both datasets' calibration_diagnostics.json.

    PYTHONPATH=. python -m scorecard_db.ingest_explore_baseline data/scorecard.db
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .db import LANE_SQL, RESULTS_SQL, SCORES_SQL, ScorecardDB
from .harvest import REPO, finish, require_fields
from .models import (
    BASELINE,
    STANDARD_CONDITIONS,
    ComparisonStatus,
    ExternalScore,
    PEResult,
)
from .relationships import explore_baseline_relationship

EXTERNALS = REPO / "data" / "externals" / "explore-baseline.json"
SOURCE_DIR = REPO / "sources" / "explore-baseline"
PE_BUNDLE = "us-6.20.2"
SOURCES = (
    "usda_fns",
    "cms_marketplace",
    "cms_medicaid",
    "macpac",
    "ssa",
    "ssa_trustees",
    "irs_soi_state",
    "hhs_acf",
    "census_acs",
)

LANE_ID = "explore-baseline"
LANE_UPDATED = "2026-11-30"
FEED_UPDATED = "2026-11-30"
LANE_FEED_META = {
    "source": "Explore baseline",
    "area": "Agency counts, ACS income and SNAP beside the app's Explore page",
    "mode": 1,
    "country": "US",
}

_KNOWN_FIELDS = frozenset(
    {
        "geography",
        "margin_of_error",
        "metric",
        "period",
        "period_label",
        "program",
        "publication",
        "publisher",
        "source",
        "source_column",
        "statistic",
        "status",
        "time_basis",
        "unit_concept",
        "url",
        "value",
        "variant",
    }
)
_VALUE_KIND = {
    "usd": "usd",
    "usd_per_person_per_month": "usd",
    "usd_per_household": "usd",
    "index_0_1": "index",
}
# Explore's income measures (precompute.py figures(): net and market
# household income, household weights).
_INCOME_VARIABLES = {
    "gini": "household_net_income",
    "median_household_net_income": "household_net_income",
    "median_household_market_income": "household_market_income",
}
_SOURCE_MODEL = {
    "census_acs": "acs_1year_survey",
    "ssa_trustees": "oasdi_trustees_report",
}


def level(geography: str) -> str:
    if geography == "US":
        return "nation"
    if len(geography) == 2:
        return "state"
    return "district"


def region_code(geography: str) -> str:
    """Claim geography -> Explore region key."""
    lvl = level(geography)
    if lvl == "nation":
        return "us"
    if lvl == "state":
        return f"state/{geography.lower()}"
    return f"congressional_district/{geography}"


def _load() -> list[dict]:
    if not EXTERNALS.exists():
        raise FileNotFoundError(
            f"{EXTERNALS} missing — run python sources/explore-baseline/adapter.py"
        )
    rows = json.loads(EXTERNALS.read_text())
    for row in rows:
        require_fields(row, _KNOWN_FIELDS, LANE_ID)
    return rows


def _conditions(row: dict) -> dict:
    cond = {
        "geography": row["geography"],
        "program": row["program"],
        "statistic": row["statistic"],
    }
    if row["variant"] is not None:
        cond["basis"] = row["variant"]
    if row["publisher"] != "census_acs":
        cond["benchmark_class"] = (
            "different_model"
            if row["variant"] == "projected"
            else "administrative_fact"
        )
    unknown = set(cond) - STANDARD_CONDITIONS
    if unknown:
        raise ValueError(f"{LANE_ID}: conditions outside the vocabulary: {unknown}")
    return cond


def _claim(row: dict) -> ExternalScore:
    publisher = row["publisher"]
    if publisher not in SOURCES:
        raise ValueError(f"{LANE_ID}: unknown publisher {publisher}")
    relationship, _ = explore_baseline_relationship(
        publisher,
        row["program"],
        row["metric"],
        row["statistic"],
        row["period"],
        row["geography"],
    )
    publication = {
        "title": row["publication"],
        "url": row["url"],
        "window": row["period_label"],
        "vintage": (
            "as staged in policyengine-app-v2 admin_by_state.csv (e6195e8)"
            if publisher != "census_acs"
            else "ACS 2024 1-year summary file (released September 2025)"
        ),
    }
    if row.get("margin_of_error") is not None:
        publication["margin_of_error_90"] = row["margin_of_error"]
    return ExternalScore(
        source=publisher,
        source_model=_SOURCE_MODEL.get(publisher, f"{publisher}_administrative"),
        metric=row["metric"],
        unit_concept=row["unit_concept"],
        period=row["period"],
        time_basis=row["time_basis"],
        value=float(row["value"]),
        conditions=_conditions(row),
        calibration_relationship=relationship,
        source_column=row["source_column"],
        publication=publication,
        value_kind=_VALUE_KIND.get(row["unit_concept"], "count"),
        status=row["status"],
    )


def stage() -> list[ExternalScore]:
    scores = [_claim(row) for row in _load()]
    return finish(scores, LANE_ID)


def measures() -> list[dict]:
    return json.loads((SOURCE_DIR / "measures.json").read_text())["measures"]


def _matches(select: dict, s: ExternalScore) -> bool:
    for key, want in select.items():
        if key == "source":
            have = s.source
        elif key == "metric":
            have = s.metric.value
        else:
            have = s.conditions.get(key)
        if have != want:
            return False
    return True


def model_value(model: dict, metrics: dict) -> float:
    """The Explore value a comparison uses: key, optionally per unit of
    another key, times a factor (1/12 for monthly figures)."""
    value = metrics[model["key"]]
    if "per" in model:
        value = value / metrics[model["per"]]
    return value * model.get("factor", 1.0)


def _annotations(s: ExternalScore, period_label: str) -> list[str]:
    spec = json.loads((SOURCE_DIR / "annotations.json").read_text())
    out = []
    for a in spec["annotations"]:
        if not a.get("basis"):
            raise ValueError(f"annotation {a['id']} has no basis")
        match = a["applies_to"]
        allowed = {"levels", "publishers", "programs", "statistics", "metrics"}
        if set(match) - allowed:
            raise ValueError(f"annotation {a['id']}: unknown matcher {match}")
        if (
            "levels" in match
            and level(s.conditions["geography"]) not in match["levels"]
        ):
            continue
        if "publishers" in match and s.source not in match["publishers"]:
            continue
        if "programs" in match and s.conditions["program"] not in match["programs"]:
            continue
        if (
            "statistics" in match
            and s.conditions["statistic"] not in match["statistics"]
        ):
            continue
        if "metrics" in match and s.metric.value not in match["metrics"]:
            continue
        out.append(a["text"].replace("{period_label}", period_label))
    return out


def results(scores: list[ExternalScore]) -> list[PEResult]:
    staged = json.loads((SOURCE_DIR / "pe" / f"{PE_BUNDLE}.json").read_text())
    prov = staged["provenance"]
    if prov["bundle_id"] != PE_BUNDLE:
        raise ValueError(f"staged PE file is {prov['bundle_id']}, want {PE_BUNDLE}")
    attached = [c for m in measures() for c in m["comparisons"] if c.get("attach")]
    out = []
    for s in scores:
        hits = [c for c in attached if _matches(c["select"], s)]
        if not hits:
            continue
        if len(hits) > 1:
            raise ValueError(f"{s.claim_id()}: {len(hits)} attached comparisons")
        comp = hits[0]
        region = staged["regions"][region_code(s.conditions["geography"])]
        model = comp["model"]
        construction = (
            f"explore:{model['key']}"
            + (f"/{model['per']}" if "per" in model else "")
            + (f"*{model['factor']:.6g}" if "factor" in model else "")
            + f"@{region['dataset']}:{prov['year']}"
        )
        variable = _INCOME_VARIABLES.get(model["key"]) or staged["variables"].get(
            model["key"].split("_", 1)[-1]
        )
        out.append(
            PEResult(
                claim_id=s.claim_id(),
                computed_value=float(model_value(model, region["metrics"])),
                status=ComparisonStatus(comp["status"]),
                engine_version=prov["engine_version"],
                data_bundle=prov["data_bundle"],
                pe_construction=construction,
                run_id=staged["run_id"],
                computed_at=f"{prov['computed_at']}T00:00:00",
                annotations=_annotations(s, s.publication["window"]),
                baseline_key=BASELINE.baseline_key(),
                policyengine_variables=[variable] if variable else [],
            )
        )
    return out


_EXPECTED = {"claims": 2672, "results": 2516}


def ingest(db_path: Path) -> dict:
    scores = stage()
    pe = results(scores)
    counts = {"claims": len(scores), "results": len(pe)}
    if counts != _EXPECTED:
        raise ValueError(f"claim accounting drifted: {counts} != {_EXPECTED}")
    db = ScorecardDB(db_path)

    from .baselines import register_baselines_txn
    from .ingest_harvest import sync_lane_feed

    marks = ",".join("?" * len(SOURCES))
    with db.conn:
        db.conn.execute(
            f"DELETE FROM pe_results WHERE claim_id IN "
            f"(SELECT claim_id FROM external_scores WHERE source IN ({marks}))",
            SOURCES,
        )
        db.conn.execute(
            f"DELETE FROM external_scores WHERE source IN ({marks})", SOURCES
        )
        db.conn.executemany(SCORES_SQL, [ScorecardDB.score_row(s) for s in scores])
        db.conn.executemany(RESULTS_SQL, [ScorecardDB.result_row(r) for r in pe])
        register_baselines_txn(db)
        levels = Counter(level(s.conditions["geography"]) for s in scores)
        detail = (
            f"{len(pe)} of {len(scores)} claims computed — the outside figures "
            "beside the app's Explore page (#275): FNS, CMS, SSA, IRS SOI, ACF "
            "and MACPAC counts and totals, ACS 2024 Gini, median household "
            f"income and SNAP households ({levels['nation']} national, "
            f"{levels['state']} State, {levels['district']} district claims), "
            "against Explore's 2026 values on us-6.20.2; admin outturns staged "
            "as claims by exception (#275, after #176)"
        )
        db.conn.execute(LANE_SQL, (LANE_ID, "computed", detail, LANE_UPDATED))
    sync_lane_feed(
        db,
        REPO / "data" / "lanes.json",
        FEED_UPDATED,
        lanes={LANE_ID: LANE_FEED_META},
    )
    db.close()
    return counts


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(out), indent=1))
