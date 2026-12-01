"""PolicyEngine's side of Fiscal Lab's score-table lines on H.R. 4849 and
H.R. 1428, from PolicyEngine/fiscal-lab-comparison.

That repository runs policyengine-us on the two bills and matches each of
its lines to one or more of Fiscal Lab's score-table lines (``LINES`` in
scripts/compare.py). This script reads, at one pinned commit, the matching
from compare.py and PolicyEngine's yearly costs from
tables/policyengine_by_fiscal_year.csv, and writes pe_lines.json beside it:
per line, Fiscal Lab's line labels, the PolicyEngine variables, the
fiscal-year rule, whether the two rest on the same policy input, an
annotation, PolicyEngine's ten fiscal years as the CSV prints them and
their FY2027-2036 sum. Lines PolicyEngine does not model have no CSV rows
and are left out.

pe_lines.json holds no Fiscal Lab figure. compare.py's same-input notes are
copied as they are, except where they quote a Fiscal Lab figure: REWORDED
gives a pattern for each such phrase, with its figure as a number pattern so
this file holds none either, and the words that replace it. The build fails
if a pattern does not match exactly once, or if a note still quotes a
dollar figure other than the statutory literals, a percentage of Fiscal
Lab's or an average Fiscal Lab multiple afterwards.

Checks (any failure raises):
  1. the pinned blobs' sha256 equal TABLE_SHA256 and SCRIPT_SHA256
  2. every output file of both simulations and the baseline records the
     same model versions, data build and run commit, unmodified
  3. each CSV line has the ten fiscal years 2027-2036, once each, with the
     variables and fiscal-year rule compare.py gives it
  4. the CSV's lines are exactly compare.py's modeled lines

compare.py is read without running it: only its string constants and
LINES are evaluated, from literal and concatenation expressions, with no
builtins.

Usage (stdlib and git only):
    python sources/fiscal-lab-memo-scores/pe_lines.py build [--repo PATH]
    python sources/fiscal-lab-memo-scores/pe_lines.py check [--repo PATH]
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import io
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "pe_lines.json"
DEFAULT_REPO = Path.home() / "PolicyEngine" / "fiscal-lab-comparison"

REPOSITORY = "https://github.com/PolicyEngine/fiscal-lab-comparison"
# PR #1's head (branch run-full-years): the full-year results and tables.
COMMIT = "3894b8ca314ba57d49d8ab8bfff2f1c28147bb73"
TABLE = "tables/policyengine_by_fiscal_year.csv"
TABLE_SHA256 = "a1da7e0e5bb13e95472ed31b35e99c98c8233c9e7546ebb2c20afbdac03b2caa"
SCRIPT = "scripts/compare.py"
SCRIPT_SHA256 = "5b6d214fd48793192c0c9e429ad068df12a4e8d385629b06a25b0e72e2d092f7"

SIMULATIONS = {"hr4849_coverage": "H_R_4849", "hr1428_poverty_line": "H_R_1428"}
BILLS = {"hr4849_coverage": "H.R. 4849", "hr1428_poverty_line": "H.R. 1428"}
YEARS = list(range(2027, 2037))
FIRST_YEAR = {"hr4849_coverage": 2027, "hr1428_poverty_line": 2030}
RULES = {"coverage", "october", "school_year"}
VERDICTS = {"no": "no", "no, though the totals are close": "no", "partly": "partly"}
_CONSTANTS = {
    "MEDICAID_PRICE",
    "CHIP_TAKEUP",
    "PTC_BASELINE",
    "PTC_TAKEUP",
    "NO_IMMIGRANT_RECORDS",
    "FACTOR_1428_COVERAGE",
    "FACTOR_1428_OWN_LINE",
    "LINES",
}
# Phrases of compare.py's same-input notes that quote a Fiscal Lab figure,
# as patterns whose figure is a number pattern, and what replaces each.
# Everything else is copied as it is. "Well above" stands for a gap of at
# least WELL_ABOVE percent; a note with a smaller one fails the build, so a
# later pin cannot overstate the gap.
_NUMBER = r"\d+(?:\.\d+)?"
WELL_ABOVE = 20
REWORDED = {
    ("hr4849_coverage", "Premium tax credits"): [
        (
            rf"puts \${_NUMBER} billion on restoring immigrants' credits",
            "puts part of its figure on restoring immigrants' credits",
        ),
        (
            (
                r"If that sum is inside this line, PolicyEngine is about "
                rf"(?P<above>{_NUMBER}) percent above Fiscal Lab on the rest "
                r"\(inferred\)"
            ),
            (
                "If that part is inside this line, PolicyEngine is well above "
                "Fiscal Lab on the rest (inferred)"
            ),
        ),
    ],
    ("hr1428_poverty_line", "Medicare Savings Programs (federal Medicaid share)"): [
        (
            (
                r"Fiscal Lab's line for a Medicare couple averages about "
                rf"(?P<average>{_NUMBER}) times today's line"
                r"(?=; PolicyEngine applies 1\.97 to everyone\b)"
            ),
            (
                "Fiscal Lab's line for a Medicare couple averages less than "
                "1.97 times today's line"
            ),
        ),
    ],
}
# What no annotation may say once reworded: a figure in billions, a
# percentage above or below Fiscal Lab, or an average multiple of Fiscal
# Lab's. The only dollar literals allowed are the statutory amounts as
# used by PolicyEngine. The 1.97 the notes keep is Fiscal Lab's estimate of
# the new line's national average (the bill sets no multiple), which
# PolicyEngine applies and this source's notes already name.
_QUOTES_A_FIGURE = re.compile(
    r"\b(?:billion|trillion|bn)\b"
    r"|\$(?!(?:6,960|580)\b"
    r"(?![.,]\d|\s*(?:[kmbt]|mn|bn|tn|thousand|million)\b))"
    rf"|{_NUMBER} percent (?:above|below) Fiscal Lab"
    rf"|averag\w* about {_NUMBER}",
    re.IGNORECASE,
)


def git_show(repo: Path, path: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(repo), "show", f"{COMMIT}:{path}"],
        check=True,
        capture_output=True,
    ).stdout


def committed_at(repo: Path) -> str:
    """The commit's committer time in UTC, as an ISO 8601 stamp."""
    out = subprocess.run(
        ["git", "-C", str(repo), "show", "-s", "--format=%ct", COMMIT],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return datetime.fromtimestamp(int(out), tz=timezone.utc).isoformat()


def _pinned(repo: Path, path: str, sha: str) -> bytes:
    blob = git_show(repo, path)
    if hashlib.sha256(blob).hexdigest() != sha:
        raise ValueError(f"{path} at {COMMIT[:12]} is not the pinned blob")
    return blob


def read_lines(script: bytes) -> dict:
    """compare.py's LINES, evaluated from its syntax tree: only the string
    constants it is built from and LINES itself, with no builtins."""
    allowed = (
        ast.Constant,
        ast.Dict,
        ast.List,
        ast.Tuple,
        ast.Name,
        ast.Load,
        ast.BinOp,
        ast.Add,
    )
    ns: dict = {}
    for node in ast.parse(script.decode("utf-8")).body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name) and target.id in _CONSTANTS:
            for part in ast.walk(node.value):
                if not isinstance(part, allowed):
                    raise TypeError(
                        f"compare.py {target.id}: unsupported expression {type(part).__name__}"
                    )
            code = compile(ast.Expression(node.value), SCRIPT, "eval")
            ns[target.id] = eval(code, {"__builtins__": {}}, dict(ns))
    if set(ns) != _CONSTANTS:
        raise ValueError(f"compare.py lacks {sorted(_CONSTANTS - set(ns))}")
    return ns["LINES"]


def provenance(repo: Path) -> dict:
    """The one model, data build and run commit every output file records."""
    seen = set()
    for year in YEARS:
        for sim in ["baseline", *SIMULATIONS]:
            if sim in FIRST_YEAR and year < FIRST_YEAR[sim]:
                continue
            out = json.loads(git_show(repo, f"outputs/year_{year}/{sim}.json"))
            if out["year"] != year or out["simulation"] != sim:
                raise ValueError(f"outputs/year_{year}/{sim}.json is mislabelled")
            if out["repo"]["dirty"] is not False or out["defaults_only"] is not False:
                raise ValueError(f"outputs/year_{year}/{sim}.json: dirty or defaults")
            seen.add(
                (
                    out["versions"]["policyengine"],
                    out["versions"]["policyengine-us"],
                    out["versions"]["policyengine-core"],
                    out["bundle"]["build_id"],
                    out["repo"]["commit"],
                )
            )
    if len(seen) != 1:
        raise ValueError(f"outputs disagree on versions or data: {sorted(seen)}")
    pe, us, core, build, run = seen.pop()
    return {
        "commit": run,
        "policyengine": pe,
        "policyengine-us": us,
        "policyengine-core": core,
        "data_build": build,
    }


def annotation(sim: str, line: str, same_input: str) -> tuple[str, str]:
    """(verdict, annotation): compare.py's note, its Fiscal Lab figures
    reworded, as a sentence after the same-input verdict."""
    verdict, _, rest = same_input.partition(": ")
    if verdict not in VERDICTS or not rest:
        raise ValueError(f"{sim} {line}: same_input {same_input[:40]!r}")
    for pattern, new in REWORDED.get((sim, line), []):
        found = list(re.finditer(pattern, rest))
        if len(found) != 1:
            raise ValueError(
                f"{sim} {line}: {pattern[:40]!r} matched {len(found)} times"
            )
        above = found[0].groupdict().get("above")
        if above is not None and float(above) < WELL_ABOVE:
            raise ValueError(
                f"{sim} {line}: a gap under {WELL_ABOVE} percent is not well above"
            )
        average = found[0].groupdict().get("average")
        if average is not None and Decimal(average) >= Decimal("1.97"):
            raise ValueError(f"{sim} {line}: the Fiscal Lab average must be below 1.97")
        rest = rest[: found[0].start()] + new + rest[found[0].end() :]
    text = (
        f"Same policy input as Fiscal Lab's line: {verdict}. "
        f"{rest[0].upper()}{rest[1:]}."
    )
    if _QUOTES_A_FIGURE.search(text):
        raise ValueError(f"{sim} {line}: the annotation quotes a Fiscal Lab figure")
    return VERDICTS[verdict], text


def build(repo: Path) -> dict:
    lines = read_lines(_pinned(repo, SCRIPT, SCRIPT_SHA256))
    table = _pinned(repo, TABLE, TABLE_SHA256).decode("utf-8")
    rows: dict[tuple[str, str], dict] = {}
    for r in csv.DictReader(io.StringIO(table)):
        rows.setdefault((r["bill"], r["line"]), []).append(r)
    if set(lines) != set(SIMULATIONS):
        raise ValueError(f"compare.py simulations {sorted(lines)}")
    modeled = []
    for sim, spec in lines.items():
        if spec["bill"] != BILLS[sim]:
            raise ValueError(f"{sim}: bill {spec['bill']!r}")
        for line in spec["lines"]:
            if line["pe"] is None:
                if (spec["bill"], line["label"]) in rows:
                    raise ValueError(f"{sim} {line['label']}: unmodeled but has rows")
                continue
            got = rows.pop((spec["bill"], line["label"]), None)
            if got is None:
                raise ValueError(f"{sim} {line['label']}: no CSV rows")
            if [int(r["fiscal_year"]) for r in got] != YEARS:
                raise ValueError(f"{sim} {line['label']}: not FY2027-2036 once each")
            if {r["policyengine_variables"] for r in got} != {" + ".join(line["pe"])}:
                raise ValueError(f"{sim} {line['label']}: variables disagree")
            if {r["fiscal_year_rule"] for r in got} != {line["fy"]} or (
                line["fy"] not in RULES
            ):
                raise ValueError(f"{sim} {line['label']}: fiscal-year rule disagrees")
            verdict, note = annotation(sim, line["label"], line["same_input"])
            cost = {f"FY{r['fiscal_year']}": r["policyengine_cost_bn"] for r in got}
            total = sum(Decimal(v) for v in cost.values())
            modeled.append(
                {
                    "slug": SIMULATIONS[sim],
                    "simulation": sim,
                    "line": line["label"],
                    "fiscal_lab_lines": list(line["fiscal_lab"]),
                    "policyengine_variables": list(line["pe"]),
                    "fiscal_year_rule": line["fy"],
                    "same_input": verdict,
                    "annotation": note,
                    "policyengine_cost_bn": cost,
                    "total_bn": str(total.quantize(Decimal("0.001"))),
                }
            )
    if rows:
        raise ValueError(f"CSV lines compare.py does not model: {sorted(rows)}")
    return {
        "schema_version": 1,
        "registry": "fiscal_lab_memo_scores",
        "repository": REPOSITORY,
        "commit": COMMIT,
        "committed_at": committed_at(repo),
        "table": {"path": TABLE, "sha256": TABLE_SHA256},
        "script": {"path": SCRIPT, "sha256": SCRIPT_SHA256},
        "runs": provenance(repo),
        "sign_convention": "positive = cost (adds to federal deficits)",
        "lines": modeled,
    }


def render(doc: dict) -> str:
    return json.dumps(doc, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["build", "check"])
    ap.add_argument("--repo", type=Path, default=DEFAULT_REPO)
    args = ap.parse_args(argv)
    text = render(build(args.repo))
    if args.command == "build":
        OUT.write_text(text)
        print(f"wrote {OUT}")
        return 0
    if OUT.read_text() != text:
        print(f"{OUT} is stale against {COMMIT[:12]}", file=sys.stderr)
        return 1
    print(f"{OUT} matches {COMMIT[:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
