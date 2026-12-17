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
if a pattern does not match exactly once, if a REWORDED entry names a line
PolicyEngine does not model, or if a note still holds an amount in
billions or trillions, a dollar figure other than the statutory literals,
or any number not in ALLOWED_NUMBERS (and not a year) afterwards.

Checks (any failure raises):
  1. the pinned blobs' sha256 equal TABLE_SHA256 and SCRIPT_SHA256
  2. every output file of both simulations and the baseline records the
     same model versions, data build and run commit, unmodified
  3. each CSV line has the ten fiscal years 2027-2036, once each, with the
     variables and fiscal-year rule compare.py gives it
  4. the CSV's lines are exactly compare.py's modeled lines

compare.py is read without running it: only its string constants and
LINES are evaluated, from literal and concatenation expressions, with no
builtins. A second assignment to one of them, or a later statement of a
form _refuse_later_changes lists, fails the read. Other changes, such as
one made through an alias, a loop variable over LINES, a function that is
passed a constant (dict.update(LINES, ...)), globals() or exec, pass. So the procedure is that a person reads each new pin of
compare.py before it is committed. A new pin changes SCRIPT_SHA256, which
makes it visible; nothing checks that it was read.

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
# compare.py's FACTOR_1428_COVERAGE gives the average of Fiscal Lab's
# state factors; the notes keep only that Fiscal Lab's factor varies.
_FACTOR_AVERAGE = (
    rf"one factor by state \(averaging {_NUMBER}\)",
    "one factor by state",
)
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
    ("hr1428_poverty_line", "Federal Medicaid and CHIP spending"): [
        _FACTOR_AVERAGE,
        (
            (
                rf"Fiscal Lab applies a {_NUMBER} percent limit to people 65 "
                r"and older in every state"
            ),
            "Fiscal Lab applies a single limit to people 65 and older in every state",
        ),
    ],
    ("hr1428_poverty_line", "Premium tax credits"): [_FACTOR_AVERAGE],
    ("hr1428_poverty_line", "Basic Health Program"): [_FACTOR_AVERAGE],
    ("hr1428_poverty_line", "Medicare Savings Programs (federal Medicaid share)"): [
        (
            (
                r"Fiscal Lab's line for a Medicare couple averages about "
                rf"(?P<average>{_NUMBER}) times today's line"
                r"(?=; PolicyEngine applies 1\.97 to everyone\b)"
            ),
            "Fiscal Lab's line for a Medicare couple is lower on average than PolicyEngine's",
        ),
    ],
}
# What no annotation may say once reworded: a figure in billions, a
# percentage above or below Fiscal Lab, or an average multiple of Fiscal
# Lab's. The only dollar literals allowed are the statutory amounts as
# used by PolicyEngine. The 1.97 the notes keep is the one national
# multiple PolicyEngine applies (the bill sets none), never an average of
# Fiscal Lab's, so an average fails here whatever its number.
_QUOTES_A_FIGURE = re.compile(
    r"\b(?:billion|trillion)s?\b|(?-i:\b(?:bn|tn)\b)|\d\s*(?:bn|tn|mn|[kmbt])\b"
    r"|\$(?!(?:6,960|580)\b"
    r"(?![.,]\d|\s*(?:[kmbt]|mn|bn|tn|thousand|million)\b))"
    rf"|{_NUMBER} percent (?:above|below) Fiscal Lab"
    rf"|averag\w*(?: of)?(?: about| roughly)? {_NUMBER}",
    re.IGNORECASE,
)
# The patterns above cannot list every way to write a figure, so the check
# fails closed on numbers written in digits: once reworded, an annotation
# may hold only these numbers, each read against the comparison's notes at
# the pinned commit, and years. A number not listed fails the build until
# a person reads the note and either rewords it or lists the number here
# (and in the ingest's copy, scorecard_db/ingest_fiscal_lab.py
# _ALLOWED_NUMBERS, which a test keeps equal). A figure written in words,
# or a listed number used as Fiscal Lab's, can pass unless a pattern above
# catches it. So the procedure is that a person reads each new pin of
# compare.py before it is committed; the hash pins make a new pin visible,
# though nothing checks that it was read. The numbers are:
# - law and regulation: $6,960 and $580 (42 CFR 435.552(f)), 42 U.S.C.
#   1396a(a)(25), the credit's 2.15 to 10.22 percent applicable percentages
#   and 400 percent limit, and H.R. 1428's number;
# - the 1.97 multiple PolicyEngine applies, and 7.9, 400 percent of it
#   (no note may call 1.97 an average of Fiscal Lab's: see above);
# - PolicyEngine's and Microcosm's own numbers: 1.0 to 1.1 million people,
#   91 percent and 51 to 100 percent take-up, 180 school days, and ages
#   5 to 17 and 65.
ALLOWED_NUMBERS = frozenset(
    {
        "6,960",
        "580",
        "42",
        "435.552",
        "1396",
        "25",
        "2.15",
        "10.22",
        "400",
        "1428",
        "1.97",
        "7.9",
        "1.0",
        "1.1",
        "91",
        "51",
        "100",
        "180",
        "5",
        "17",
        "65",
    }
)
_YEAR = re.compile(r"20[23]\d")
_NUMBER_TOKEN = re.compile(r"\.?\d+(?:[.,]\d+)*")


def quoted_figure(text: str) -> str | None:
    """The first thing in ``text`` that may be a Fiscal Lab figure: a
    pattern above, or a number that is neither listed nor a year."""
    found = _QUOTES_A_FIGURE.search(text)
    if found:
        return found.group(0)
    for token in _NUMBER_TOKEN.findall(text):
        if token not in ALLOWED_NUMBERS and not _YEAR.fullmatch(token):
            return token
    return None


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


_MUTATORS = {
    "append",
    "clear",
    "extend",
    "insert",
    "pop",
    "popitem",
    "remove",
    "reverse",
    "setdefault",
    "sort",
    "update",
}


def _is_dunder(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def _root_name(node: ast.AST) -> str | None:
    while isinstance(node, (ast.Subscript, ast.Attribute, ast.Call)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def _target_names(target: ast.AST) -> set[str]:
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_target_names(e) for e in target.elts))
    name = _root_name(target)
    return {name} if name else set()


def _refuse_later_changes(tree: ast.Module) -> None:
    """read_lines evaluates each constant's one top-level assignment, so a
    second assignment, or a statement anywhere in compare.py that changes a
    constant afterwards, would leave the value read here stale. Refuse
    these forms, each written through the constant's own name:
    - augmented, annotated, subscript, attribute and nested assignments,
      and walrus, loop, comprehension and with targets, including a target
      starred or nested in a list or tuple;
    - del, global or nonlocal declarations, and imports that bind its name;
    - a call to a method named in _MUTATORS, or to any dunder method, whose
      receiver traces back to the constant through zero or more attribute
      accesses, subscripts or calls (LINES.update, LINES['x'].append,
      LINES.get('x').__imul__).
    _root_name does that tracing, for targets and receivers alike, so a
    call whose receiver merely starts from a constant is refused even when
    it changes only another object. Any other route passes: an alias, a
    function that is passed a constant, globals(), exec. The module
    docstring says why that is acceptable."""
    assigned: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id in _CONSTANTS:
                if target.id in assigned:
                    raise ValueError(f"compare.py assigns {target.id} twice")
                assigned.add(target.id)
    top = {
        id(n.targets[0])
        for n in tree.body
        if isinstance(n, ast.Assign)
        and len(n.targets) == 1
        and isinstance(n.targets[0], ast.Name)
    }
    for node in ast.walk(tree):
        targets: list[ast.AST] = []
        if isinstance(node, ast.Assign):
            targets = [t for t in node.targets if id(t) not in top]
        elif isinstance(
            node,
            (
                ast.AugAssign,
                ast.AnnAssign,
                ast.NamedExpr,
                ast.For,
                ast.AsyncFor,
                ast.comprehension,
            ),
        ):
            targets = [node.target]
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            targets = [node.optional_vars]
        elif isinstance(node, ast.Delete):
            targets = list(node.targets)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            hit = _CONSTANTS & set(node.names)
            if hit:
                raise ValueError(f"compare.py declares {sorted(hit)} global")
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            bound = {(a.asname or a.name).split(".")[0] for a in node.names}
            hit = _CONSTANTS & bound
            if hit:
                raise ValueError(f"compare.py imports a name over {sorted(hit)}")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and (node.func.attr in _MUTATORS or _is_dunder(node.func.attr))
            and _root_name(node.func.value) in _CONSTANTS
        ):
            raise ValueError(
                f"compare.py changes {_root_name(node.func.value)} "
                f"with .{node.func.attr}()"
            )
        for target in targets:
            hit = _CONSTANTS & _target_names(target)
            if hit:
                raise ValueError(f"compare.py changes {sorted(hit)} after setting it")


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
    tree = ast.parse(script.decode("utf-8"))
    _refuse_later_changes(tree)
    ns: dict = {}
    for node in tree.body:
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
            raise ValueError(
                f"{sim} {line}: the reworded note needs the comparison's average "
                "under PolicyEngine's multiple"
            )
        rest = rest[: found[0].start()] + new + rest[found[0].end() :]
    text = (
        f"Same policy input as Fiscal Lab's line: {verdict}. "
        f"{rest[0].upper()}{rest[1:]}."
    )
    figure = quoted_figure(text)
    if figure is not None:
        raise ValueError(
            f"{sim} {line}: the annotation may quote a Fiscal Lab figure "
            f"({figure!r}); reword it in REWORDED, or list the number in "
            "ALLOWED_NUMBERS here and in the ingest's _ALLOWED_NUMBERS"
        )
    return VERDICTS[verdict], text


def check_rewordings_used(modeled: list[dict]) -> None:
    """Each REWORDED entry names a line PolicyEngine models, so a renamed
    line cannot leave its rewording behind unnoticed."""
    unused = set(REWORDED) - {(m["simulation"], m["line"]) for m in modeled}
    if unused:
        raise ValueError(
            f"REWORDED names lines PolicyEngine does not model: {sorted(unused)}"
        )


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
    check_rewordings_used(modeled)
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
