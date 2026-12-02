"""Export the Explore view's feed -> data/explore.json (lane explore-baseline,
issue #275).

One entry per Explore measure (sources/explore-baseline/measures.json, in
the page's order), each with its comparisons: for every geography, the
outside figure (a claim from the database, or the sum or product of two
claims for a ``derived`` comparison), the Explore value formed from the
staged us-6.20.2 file, the difference and ratio, the comparison status and
the claim's calibration relationship. Measures without an outside figure
are listed with the reason, so misses stay on the page.

The Explore value is formed by ingest_explore_baseline.model_value, the
same function the ingest uses; for attached comparisons the export checks
it against the PE result in the database, so the view and the claims can
never show two different numbers.

    PYTHONPATH=. python -m scorecard_db.export_explore data/scorecard.db
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
from pathlib import Path

from .harvest import REPO
from .ingest_explore_baseline import (
    PE_BUNDLE,
    SOURCE_DIR,
    level,
    measures,
    model_value,
    region_code,
)
from .models import BASELINE

OUT = REPO / "data" / "explore.json"
UPDATED = "2026-11-30"
STATUS_NOTE = {
    "comparable": "same concept",
    "constructed": "PolicyEngine approximates the concept",
    "concept_mismatch": "different concepts; read the note",
}


def _claims(conn: sqlite3.Connection, select: dict) -> list[dict]:
    """Baseline claims that match a selector, with their latest PE result."""
    where, args = ["reform_key = ?"], [BASELINE.key()]
    for key, want in select.items():
        if key == "source":
            where.append("source = ?")
            args.append(want)
        elif key == "metric":
            where.append("metric = ?")
            args.append(want)
        elif want is None:
            where.append(f"json_extract(conditions, '$.{key}') IS NULL")
        else:
            where.append(f"json_extract(conditions, '$.{key}') = ?")
            args.append(want)
    rows = conn.execute(
        "SELECT claim_id, geography, period, value, publication,"
        " calibration_relationship, pe_value, data_bundle"
        f" FROM comparisons WHERE {' AND '.join(where)}",
        args,
    ).fetchall()
    out = []
    for cid, geo, period, value, pub, rel, pe_value, bundle in rows:
        pub = json.loads(pub or "{}")
        out.append(
            {
                "claim_id": cid,
                "geography": geo,
                "period": period,
                "value": value,
                "window": pub.get("window") or str(period),
                "title": pub.get("title"),
                "url": pub.get("url"),
                "relationship": rel,
                "pe_value": pe_value,
                "pe_bundle": bundle,
            }
        )
    return out


def _round(v: float | None) -> float | None:
    if v is None or not math.isfinite(v):
        return None
    return float(f"{v:.10g}")


def _row(geo: str, outside: float, model: float, claims: list[dict]) -> dict:
    return {
        "geography": geo,
        "level": level(geo),
        "outside": _round(outside),
        "model": _round(model),
        "difference": _round(model - outside),
        "ratio": _round(model / outside) if outside else None,
        "period": claims[0]["window"],
        "claim_ids": [c["claim_id"] for c in claims],
        "in_sample": any(c["relationship"] == "consumed_as_target" for c in claims),
    }


def _sort_key(row: dict) -> tuple:
    return (
        {"nation": 0, "state": 1, "district": 2}[row["level"]],
        row["geography"],
        row["period"],
    )


def comparison_rows(conn, comp: dict, regions: dict) -> tuple[list[dict], dict]:
    if "derived" in comp:
        spec = comp["derived"]
        parts = [
            {(c["geography"], c["period"]): c for c in _claims(conn, sel)}
            for sel in spec["parts"]
        ]
        rows = []
        for key in sorted(set.intersection(*(set(p) for p in parts))):
            claims = [p[key] for p in parts]
            if spec["op"] == "sum":
                outside = sum(c["value"] for c in claims)
            elif spec["op"] == "product":
                outside = math.prod(c["value"] for c in claims) * spec.get("factor", 1)
            else:
                raise ValueError(f"unknown derived op {spec['op']}")
            region = regions[region_code(key[0])]
            rows.append(
                _row(
                    key[0],
                    outside,
                    model_value(comp["model"], region["metrics"]),
                    claims,
                )
            )
        first = next(iter(parts[0].values()))
        source = {"title": first["title"], "url": first["url"], "derived": spec["op"]}
        return sorted(rows, key=_sort_key), source
    claims = _claims(conn, comp["select"])
    if not claims:
        raise ValueError(f"comparison {comp['name']} selects no claims")
    rows = []
    for c in claims:
        region = regions.get(region_code(c["geography"]))
        if region is None:
            continue
        model = model_value(comp["model"], region["metrics"])
        if comp.get("attach") and (
            c["pe_value"] is None
            or not math.isclose(c["pe_value"], model, rel_tol=1e-9)
        ):
            raise ValueError(
                f"{c['claim_id']}: view value {model} != PE result {c['pe_value']}"
            )
        row = _row(c["geography"], c["value"], model, [c])
        if not comp.get("attach") and c["pe_value"] is not None:
            # another lane's own result for the claim (e.g. Census SPM on
            # the same national build at the claim's year)
            row["other_result"] = {
                "value": _round(c["pe_value"]),
                "bundle": c["pe_bundle"],
            }
        rows.append(row)
    source = {"title": claims[0]["title"], "url": claims[0]["url"]}
    return sorted(rows, key=_sort_key), source


def build(db_path: Path) -> dict:
    staged = json.loads((SOURCE_DIR / "pe" / f"{PE_BUNDLE}.json").read_text())
    regions = staged["regions"]
    registry = json.loads((SOURCE_DIR / "measures.json").read_text())
    conn = sqlite3.connect(db_path)
    out_measures = []
    for m in measures():
        comps = []
        for comp in m["comparisons"]:
            rows, source = comparison_rows(conn, comp, regions)
            comps.append(
                {
                    "name": comp["name"],
                    "kind": comp.get("kind"),
                    "status": comp["status"],
                    "status_note": STATUS_NOTE[comp["status"]],
                    "attached": bool(comp.get("attach")),
                    "source": source,
                    "rows": rows,
                }
            )
        entry = {
            "id": m["id"],
            "label": m["label"],
            "theme": m["theme"],
            "format": m["format"],
            "explore_value": regions["us"]["metrics"].get(m["id"]),
            "comparisons": comps,
            "gaps": m["gaps"],
        }
        for key in ("none_because", "related", "unattached_claims"):
            if key in m:
                entry[key] = m[key]
        out_measures.append(entry)
    conn.close()
    prov = staged["provenance"]
    return {
        "updated": UPDATED,
        "issue": registry["scorecard_issue"],
        "receipt": {
            "bundle": prov["bundle_id"],
            "model": prov["engine_version"],
            "data": prov["data_bundle"],
            "year": prov["year"],
            "app_pull_request": f"https://github.com/{prov['app_repository']}/pull/{prov['app_pull_request']}",
            "app_commit": prov["app_commit"],
            "file_sha256": prov["file_sha256"],
        },
        "measures": out_measures,
    }


def export(db_path: Path, out: Path = OUT) -> dict:
    feed = build(db_path)
    out.write_text(json.dumps(feed, separators=(",", ":"), sort_keys=False) + "\n")
    rows = sum(len(c["rows"]) for m in feed["measures"] for c in m["comparisons"])
    return {
        "measures": len(feed["measures"]),
        "rows": rows,
        "bytes": out.stat().st_size,
    }


if __name__ == "__main__":
    db = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(export(db), indent=1))
