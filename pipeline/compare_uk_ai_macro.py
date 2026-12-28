"""Join published UK AI macro claims with OG-UK counterparts (#55).

Reads sources/uk-ai-macro/ and writes results/uk/ai_macro/COMPARISON.{json,md}.
Every claim appears, computed or not. ``--check`` writes nothing and exits 1
if the committed files are stale.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "sources" / "uk-ai-macro"
OUT = ROOT / "results" / "uk" / "ai_macro"
STATUSES = {"comparable", "constructed", "concept_mismatch", "pe_gap", "not_computed"}


def build():
    claims = json.loads((SOURCE / "raw" / "claims.json").read_text())
    study = json.loads((SOURCE / "raw" / "study_values.json").read_text())
    mapping = json.loads((SOURCE / "mapping.json").read_text())
    ids = [c["id"] for c in claims]
    if len(set(ids)) != len(ids) or set(ids) != set(mapping):
        raise ValueError("claims and mapping must hold the same unique ids")
    rows = []
    for claim in claims:
        m = mapping[claim["id"]]
        if m["status"] not in STATUSES:
            raise ValueError(f"{claim['id']}: unknown status {m['status']!r}")
        if (m["value"] is None) != (m["status"] in {"pe_gap", "not_computed"}):
            raise ValueError(f"{claim['id']}: status and value disagree")
        pe = None if m["value"] is None else study["values"][m["value"]]
        rows.append(
            {
                **claim,
                "pe_value": pe,
                "delta": None if pe is None else round(pe - claim["value"], 4),
                "status": m["status"],
                "imposed": m.get("imposed", False),
                "note": m["note"],
                "basis": m["basis"],
            }
        )
    provenance = {k: v for k, v in study.items() if k != "values"}
    return {"pe_provenance": provenance, "rows": rows}


def number(value):
    if value is None:
        return "—"
    return f"{0.0 if round(value, 2) == 0 else value:.2f}"


def markdown(data):
    p = data["pe_provenance"]
    lines = [
        "# Published UK AI macro claims and OG-UK counterparts",
        "",
        f"Counterparts: `{p['file']}` in {p['repository']} at `{p['commit'][:8]}`. {p['model']}.",
        "",
        (
            f"The IMF rows use `{p['policy_file']}` at `{p['policy_commit'][:8]}`: same model and closure, "
            "the IMF's own year-5 TFP inputs, reached in 2031."
        ),
        "",
        "| Publisher | Claim | Where | Period | Published | OG-UK | Status | Note |",
        "|---|---|---|---|---:|---:|---|---|",
    ]
    for r in data["rows"]:
        status = r["status"] + (" (imposed)" if r["imposed"] else "")
        lines.append(
            f"| {r['publisher']} | {r['id']} ({r['unit']}) | {r['geography']}; {r['locator']} | "
            f"{r['period']} | {number(r['value'])} | {number(r['pe_value'])} | {status} | {r['note']} |"
        )
    return "\n".join(lines) + "\n"


def main(argv=None):
    data = build()
    files = {
        OUT / "COMPARISON.json": json.dumps(data, indent=1, ensure_ascii=False) + "\n",
        OUT / "COMPARISON.md": markdown(data),
    }
    if "--check" in (sys.argv[1:] if argv is None else argv):
        stale = [
            f.name for f, t in files.items() if not f.exists() or f.read_text() != t
        ]
        print("stale: " + ", ".join(stale) if stale else "up to date")
        return 1 if stale else 0
    OUT.mkdir(parents=True, exist_ok=True)
    for f, text in files.items():
        f.write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
