"""Family ``explore_baseline``: stage the PolicyEngine values the app's
Explore page shows (policyengine-app-v2 PR #1576, route /us/explore) as the
scorecard's us-6.20.2 counterparts (lane explore-baseline, issue #275).

No simulation runs here. The app's precompute
(analysis/explore-baseline/precompute.py) already ran us-6.20.2 through
policyengine.py's ``managed_microsimulation`` on the two pinned Microcosm
builds and wrote app/public/data/baseline/us/2026.json; that file IS the
PolicyEngine output this lane compares. Running the precompute again here
would only produce a second copy that could drift from what the page
shows. This script copies the figures the claims need, with the file's
receipt and hashes, so every result names the exact output it came from.

Which data each value comes from (precompute.py ``run_nation`` /
``run_state``): the nation from the national build
(populace-us-2024-spm-20260915); States and districts from the ACS-local
build (populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z), whose
sums over States differ from the national data (microcosm#1816).

Checks (any failure raises):
  - the receipt names bundle us-6.20.2 and policyengine-us 2.2.2, and the
    two dataset ids recorded in datasets.json
  - the file has the nation, 51 States and 436 districts, each with every
    staged metric as a finite number
  - the file's sha256 is the one passed on the command line, so a moved
    branch cannot change the staged values silently

Usage:

    python pipeline/campaign_us/explore_baseline.py \
        <policyengine-app-v2 checkout> <expected sha256 of 2026.json>
"""

from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "sources" / "explore-baseline" / "pe" / "us-6.20.2.json"
BUNDLE = "us-6.20.2"
MODEL = "policyengine-us 2.2.2"
FILE = "app/public/data/baseline/us/2026.json"
DATASETS = "analysis/explore-baseline/datasets.json"
RUN_ID = "explore-baseline-20261130"

# The Explore figures the claims compare (exploreMetrics.ts keys).
PROGRAMS = (
    "snap",
    "tanf",
    "school_meals",
    "medicaid",
    "ssi",
    "wic",
    "social_security",
    "aca_ptc",
    "eitc",
    "ctc",
)
METRICS = (
    "poverty",
    "child_poverty",
    "gini",
    "median_household_net_income",
    "median_household_market_income",
    "households",
    "spm_units",
    "tax_units",
    *(f"{kind}_{p}" for p in PROGRAMS for kind in ("recipients", "total")),
)
# The engine variable behind each program figure (precompute.py PROGRAMS).
VARIABLES = {
    "snap": "snap",
    "tanf": "tanf",
    "school_meals": "free_school_meals",
    "medicaid": "medicaid",
    "ssi": "ssi",
    "wic": "wic",
    "social_security": "social_security",
    "aca_ptc": "assigned_aca_ptc",
    "eitc": "eitc",
    "ctc": "ctc_value",
}


def stage(app: Path, expected_sha256: str) -> dict:
    path = app / FILE
    blob = path.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    if digest != expected_sha256:
        raise ValueError(f"{FILE} sha256 {digest} != expected {expected_sha256}")
    data = json.loads(blob)
    receipt = data["receipt"]
    if receipt["bundle"] != BUNDLE or receipt["model"] != MODEL:
        raise ValueError(f"receipt is {receipt['bundle']} / {receipt['model']}")
    datasets = json.loads((app / DATASETS).read_text())
    for key, release in receipt["datasets"].items():
        if release not in datasets[key]["path"]:
            raise ValueError(f"receipt dataset {key}={release} not in datasets.json")
    commit = subprocess.run(
        ["git", "-C", str(app), "log", "-1", "--format=%H", "--", FILE],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    regions = {}
    for code, region in data["regions"].items():
        metrics = region["metrics"]
        values = {}
        for key in METRICS:
            v = metrics.get(key)
            if not isinstance(v, (int, float)) or not math.isfinite(v):
                raise ValueError(f"{code}: {key} is {v!r}")
            values[key] = v
        regions[code] = {
            "sample_households": region.get("sample_households"),
            "dataset": (
                "populace_us_2024" if code == "us" else "populace_us_2024_acs_local"
            ),
            "metrics": values,
        }
    kinds = {}
    for code in regions:
        kind = code.split("/")[0]
        kinds[kind] = kinds.get(kind, 0) + 1
    if kinds != {"us": 1, "state": 51, "congressional_district": 436}:
        raise ValueError(f"region counts {kinds}")
    return {
        "provenance": {
            "bundle_id": BUNDLE,
            "engine_version": MODEL,
            "data_bundle": (
                f"{BUNDLE}: {receipt['datasets']['populace_us_2024']} (nation); "
                f"{receipt['datasets']['populace_us_2024_acs_local']} (States, districts)"
            ),
            "datasets": {
                key: {**datasets[key], "release": receipt["datasets"][key]}
                for key in receipt["datasets"]
            },
            "app_repository": "PolicyEngine/policyengine-app-v2",
            "app_pull_request": 1576,
            "app_commit": commit,
            "file": FILE,
            "file_sha256": digest,
            "producer": "analysis/explore-baseline/precompute.py (managed_microsimulation)",
            "year": data["year"],
            "computed_at": receipt["computed_at"],
        },
        "run_id": RUN_ID,
        "variables": VARIABLES,
        "regions": dict(sorted(regions.items())),
    }


if __name__ == "__main__":
    staged = stage(Path(sys.argv[1]), sys.argv[2])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(staged, indent=1, sort_keys=False) + "\n")
    print(f"wrote {len(staged['regions'])} regions to {OUT}")
