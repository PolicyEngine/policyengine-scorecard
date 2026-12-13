"""Score the reform-validation registry's state reforms on the ACS local-area release.

App v3 runs a state report on the ACS local-area release: policyengine.py
6.20.x routes ``state`` regions to
populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z and keeps the
state's households (``state_fips``). The scorecard scores the registry's
"State reform" rows on the same release, so a state bill's PE value is
the one a state report would show, beside the national release's history.

The national-scope file needs about 100 GB of memory to load, so the run
reads the per-state slices child-poverty-impact-dashboard built from it
(scripts/build_populace_state_slices.py, Modal Volume
``cpid-populace-slices``, ``/766b7c7/<ST>.h5``): each holds one state's
households and every person and unit in them, with the release's
calibrated weights unchanged. The run mounts them read-only and first
checks that the 51 slices partition the release: 1,586,908 household rows
and a household weight of 122,537,091.89, as the release's
build_manifest.json and gate_summary.json record. It records each slice's
SHA-256.

Each state's rows are then scored with Microcosm's own
``reform_validation_payload``, the code behind every other raw/ artifact,
at the Microcosm commit that produced the national release's artifact
(581b569) and the release's engine pins (policyengine-us 2.2.1,
policyengine-core 3.32.5), with the state's slice as the dataset. A
state reform's measure is the state's own income tax, which is defined
only for its residents, so its total on the state's slice is its total
on the national-scope file. As in pipeline/produce_reform_validation.py,
a stored legacy ``would_claim_wic`` column is mapped onto
``takes_up_wic_if_eligible`` for every month.

Run from the repo root (Modal profile ``policyengine``):

    modal run --detach pipeline/produce_acs_local_state_reforms.py [--no-wait]

It writes sources/populace-reform-validation/raw/<release_id>.json, which
holds only the State reform rows, with a ``_backfill_note``. The artifact is
also kept on the ``scorecard-acs-local`` Volume, so a dropped client loses
nothing:

    modal volume get scorecard-acs-local /<release_id>.json \
      sources/populace-reform-validation/raw/ --force
"""

import json
from pathlib import Path

import modal

RELEASE_ID = "populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z"
PE_US, PE_CORE = "2.2.1", "3.32.5"  # the release manifest's built_with pins
# policyengine-us 2.2.1 accepts spm-calculator 1.0.0 to 1.0.0.post1; Microcosm
# at PRODUCER_REF has audited the generated-variable metadata of 1.0.0 only.
SPM_CALCULATOR = "1.0.0"
PRODUCER_REF = "581b569"  # produced raw/populace-us-2024-spm-20260915.json
BASELINE_PERIOD = 2024
CATEGORY = "State reform"
# The release's household rows and weight (build_manifest.json
# dataset.households; gate_summary.json spine_composition _all).
RELEASE_HOUSEHOLDS = 1_586_908
RELEASE_HOUSEHOLD_WEIGHT = 122_537_091.8856833
SLICE_VOLUME = "cpid-populace-slices"
SLICE_DIR = "/slices/766b7c7"
STATES = (
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN "
    "MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA "
    "WV WI WY"
).split()

RAW = (
    Path(__file__).resolve().parent.parent
    / "sources"
    / "populace-reform-validation"
    / "raw"
)

image = (
    modal.Image.debian_slim(python_version="3.13")
    .apt_install("git", "ca-certificates")
    .run_commands(
        "git clone https://github.com/PolicyEngine/microcosm /opt/microcosm",
        f"git -C /opt/microcosm checkout {PRODUCER_REF}",
        f"printf 'policyengine-us=={PE_US}\\npolicyengine-core=={PE_CORE}\\n"
        f"spm-calculator=={SPM_CALCULATOR}\\n' > /opt/engine-constraints.txt",
        # Every shard: they depend on each other and none is on PyPI.
        "pip install --quiet -c /opt/engine-constraints.txt"
        f" policyengine-us=={PE_US} policyengine-core=={PE_CORE}"
        f" spm-calculator=={SPM_CALCULATOR} /opt/microcosm/packages/*/",
    )
)
app = modal.App("scorecard-acs-local-state-reforms")
slices = modal.Volume.from_name(SLICE_VOLUME)
output = modal.Volume.from_name("scorecard-acs-local", create_if_missing=True)


def _check_slices() -> dict:
    """Each slice's households, weight and SHA-256; raise unless they partition the release."""
    import hashlib

    import pandas as pd

    fips = {}
    report = {}
    for state in STATES:
        print(f"checking slice {state}", flush=True)
        path = Path(SLICE_DIR, f"{state}.h5")
        household = pd.read_hdf(
            path,
            "household",
            columns=["household_id", "household_weight", "state_fips"],
        )
        codes = set(household["state_fips"].astype(int))
        if len(codes) != 1:
            raise ValueError(f"{state}: slice holds state_fips {sorted(codes)}")
        fips[state] = codes.pop()
        digest = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 24), b""):
                digest.update(block)
        weights = household["household_weight"].astype(float)
        report[state] = {
            "households": len(household),
            "household_weight": float(weights.sum()),
            "effective_sample_size": float(weights.sum() ** 2 / (weights**2).sum()),
            "sha256": digest.hexdigest(),
        }
    if len(set(fips.values())) != len(STATES):
        raise ValueError("two slices hold the same state")
    households = sum(r["households"] for r in report.values())
    weight = sum(r["household_weight"] for r in report.values())
    if households != RELEASE_HOUSEHOLDS:
        raise ValueError(
            f"slices hold {households} households, not {RELEASE_HOUSEHOLDS}"
        )
    if abs(weight - RELEASE_HOUSEHOLD_WEIGHT) > 1e-6 * RELEASE_HOUSEHOLD_WEIGHT:
        raise ValueError(f"slices weigh {weight}, not {RELEASE_HOUSEHOLD_WEIGHT}")
    return report


def _simulate_factory(dataset_path: Path):
    """simulate(reform) on one slice, mapping the legacy WIC claim gate."""
    import numpy as np
    from policyengine_us import Microsimulation
    from policyengine_us.data import USSingleYearDataset
    from microcosm.build.us_runtime.reform_validation import US_RELEASE_SPM_SELECTION

    legacy, live = "would_claim_wic", "takes_up_wic_if_eligible"

    def simulate(reform):
        dataset = USSingleYearDataset(file_path=str(dataset_path))
        kwargs = {"dataset": dataset, "spm": US_RELEASE_SPM_SELECTION}
        if reform is not None:
            kwargs["reform"] = reform
        sim = Microsimulation(**kwargs)
        person = dataset.person
        if (
            legacy in person.columns
            and live not in person.columns
            and live in sim.tax_benefit_system.variables
        ):
            year = int(dataset.time_period)
            ids = np.asarray(sim.calculate("person_id", year).values)
            if not np.array_equal(ids, person["person_id"].to_numpy()):
                raise ValueError(f"cannot map {legacy!r}: person order differs")
            values = person[legacy].to_numpy()
            if values.dtype != bool:
                if not np.isin(values, [0, 1]).all():
                    raise ValueError(f"{legacy!r} holds non-boolean values")
                values = values.astype(bool)
            for month in range(1, 13):
                sim.set_input(live, f"{year}-{month:02d}", values)
        return sim

    return simulate


@app.function(
    image=image,
    memory=32768,
    cpu=4.0,
    timeout=4 * 3600,
    volumes={"/slices": slices.read_only(), "/out": output},
)
def score(expected_ids: list[str]) -> dict:
    import subprocess
    from importlib.metadata import version

    from microcosm.build.us_runtime.reform_validation import (
        reform_validation_payload,
        state_reform_specs,
    )

    engines = (version("policyengine-us"), version("policyengine-core"))
    if engines != (PE_US, PE_CORE):
        raise RuntimeError(
            f"installed engines {engines} != the release's {PE_US}/{PE_CORE}"
        )
    if version("spm-calculator") != SPM_CALCULATOR:
        raise RuntimeError(
            f"spm-calculator {version('spm-calculator')} != {SPM_CALCULATOR}"
        )
    producer = subprocess.run(
        ["git", "-C", "/opt/microcosm", "rev-parse", "--short", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    slice_report = _check_slices()
    print(
        f"51 slices partition the release: {RELEASE_HOUSEHOLDS} households", flush=True
    )

    specs = [
        s for s in state_reform_specs(period=BASELINE_PERIOD) if s.category == CATEGORY
    ]
    if sorted(s.id for s in specs) != sorted(expected_ids):
        raise ValueError(
            f"registry at {producer} has {sorted(s.id for s in specs)}, "
            f"the national artifact {sorted(expected_ids)}"
        )
    by_state: dict[str, list] = {}
    for spec in specs:
        by_state.setdefault(spec.id.split(".")[1].upper(), []).append(spec)

    rows = []
    payload_meta = None
    for state, state_specs in sorted(by_state.items()):
        print(f"{state}: {[s.id for s in state_specs]}", flush=True)
        payload = reform_validation_payload(
            state_specs,
            period=BASELINE_PERIOD,
            simulate=_simulate_factory(Path(SLICE_DIR, f"{state}.h5")),
            release_id=RELEASE_ID,
        )
        for row in payload["reforms"]:
            block = row.get("microcosm") or row.get("populace") or {}
            if block.get("budget_effect") is None:
                raise ValueError(f"{row['id']}: no budget effect on {state}'s slice")
            print(f"  {row['id']}: {block['budget_effect']:,.0f}", flush=True)
        rows.extend(payload["reforms"])
        payload_meta = {k: v for k, v in payload.items() if k != "reforms"}

    order = {spec_id: i for i, spec_id in enumerate(expected_ids)}
    rows.sort(key=lambda row: order[row["id"]])
    states = sorted(by_state)
    artifact = {
        **payload_meta,
        "release_id": RELEASE_ID,
        "reforms": rows,
        "_backfill_note": (
            f"State reform rows only, scored on the ACS local-area release {RELEASE_ID} "
            "(the release policyengine.py 6.20.x runs state regions on), by "
            "policyengine-scorecard pipeline/produce_acs_local_state_reforms.py: "
            f"PolicyEngine/microcosm@{producer} reform_validation_payload, "
            f"policyengine-us {engines[0]} and policyengine-core {engines[1]} "
            "(the release manifest's built_with pins), each state's rows on that "
            "state's slice of populace_us_2024_acs_local.h5 (Hub revision "
            "28f355b8931d14fd9705ebe818554f578f1719d6, sha256 3ce781c4...838d6c), "
            "read from the cpid-populace-slices Modal Volume (/766b7c7, built by "
            "child-poverty-impact-dashboard scripts/build_populace_state_slices.py "
            "under policyengine-us 2.2.1, weights unchanged). The 51 slices were "
            f"checked to partition the release ({RELEASE_HOUSEHOLDS} household rows, "
            f"household weight {RELEASE_HOUSEHOLD_WEIGHT:,.2f}). A state reform's "
            "measure is defined only for its state's residents, so its total on the "
            "slice is its total on the national-scope file. Legacy would_claim_wic "
            "mapped onto takes_up_wic_if_eligible as in produce_reform_validation.py."
        ),
        # Every slice the run checked, not only the scored states, so the
        # artifact itself shows the partition the note states.
        "_slice_check": {
            "slices": len(slice_report),
            "households": sum(r["households"] for r in slice_report.values()),
            "household_weight": sum(
                r["household_weight"] for r in slice_report.values()
            ),
            "scored_states": states,
        },
        "_slices": slice_report,
    }
    Path("/out", f"{RELEASE_ID}.json").write_text(json.dumps(artifact, indent=1) + "\n")
    output.commit()
    return artifact


@app.local_entrypoint()
def main(wait: bool = True):
    """Spawn the run; with --no-wait, return at once and leave it running.

    A spawned call outlives its client in a detached app (a client that
    holds the call open can propagate a cancellation to it); its artifact
    lands on the Volume either way.
    """
    national = json.loads((RAW / "populace-us-2024-spm-20260915.json").read_text())
    expected = [r["id"] for r in national["reforms"] if r["category"] == CATEGORY]
    call = score.spawn(expected)
    print(f"spawned {call.object_id}", flush=True)
    if not wait:
        return
    artifact = call.get()
    out = RAW / f"{RELEASE_ID}.json"
    out.write_text(json.dumps(artifact, indent=1) + "\n")
    print(f"wrote {out} ({len(artifact['reforms'])} rows)")
