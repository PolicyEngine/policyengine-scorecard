"""Ingest Fiscal Lab's Memo Bill Scores (released 2026-11-24).

Fiscal Lab on Capitol Hill scored 110 bills and proposals from the
Cost-of-Living Healthcare Working Group memo: each one's effect on federal
deficits over FY2027-2036, against current law (CBO's February 2026
baseline), with a low and a high case on 69 of them, and each bill's central
case by fiscal year. Every figure is staged, including the bills PolicyEngine
can run little or none of: 110 central totals and 138 range totals, plus
1,100 single-year claims, one per bill and fiscal year, 1,348 bill claims.
Beside them sit 15 line claims on H.R. 4849 and H.R. 1428, for the lines
PolicyEngine/fiscal-lab-comparison computes: each the score-table line the
comparison matches, or the sum of the lines it matches, with H.R. 4849's
low and high cases. That makes 1,363 claims in all.

Nothing from Fiscal Lab is committed raw:
sources/fiscal-lab-memo-scores/adapter.py reads the fetched page
(hash-checked against source.json, git-ignored) and writes only per-bill
identifiers and titles, model and effect labels, the
CSV's printed values (the ten fiscal years, the total and the range, plus
H.R. 4849's superseded totals from the November 21 build), a link to the
bill's dashboard page and its congress.gov link, to
data/externals/fiscal-lab-memo-scores.json. For the two comparison bills it
also writes the 15 line figures, labelled with the score-table lines each
one adds. This module reads that extract, never the page.

pe_status.json states, per bill, what a PolicyEngine counterpart would be:
``not_computed`` where policyengine-us could plausibly run most of it (no
result row; the feed shows the synthetic not_computed), ``pe_gap`` where the
household model has no lever for the provisions that carry the score, or for
only a minority of it (a result row with no value). No bill claim carries a
PolicyEngine number. The pe_gap rows carry no diagnosis: a gated pe_gap
diagnosis needs a citable known issue (issue #9), and none is filed.

Each line claim carries one PolicyEngine result, read from pe_lines.json:
the FY2027-2036 sum of the comparison's yearly costs for its line at one
pinned commit. Its status is ``concept_mismatch`` where the comparison says
its line does not rest on the same policy input as Fiscal Lab's, and
``constructed`` where it partly does. The two bills' own claims stay
not_computed, because PolicyEngine runs only some of their provisions.

Usage:
    PYTHONPATH=. python -m scorecard_db.ingest_fiscal_lab data/scorecard.db
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path

from .baselines import register_baselines_txn
from .db import LANE_SQL, RESULTS_SQL, SCORES_SQL, ScorecardDB
from .harvest import REPO, finish, policy_ref
from .ingest_harvest import sync_lane_feed
from .models import (
    BenchmarkClass,
    CalibrationRelationship,
    ComparisonStatus,
    ExternalScore,
    Metric,
    PEResult,
    TimeBasis,
    UnitConcept,
)

SOURCE_DIR = REPO / "sources" / "fiscal-lab-memo-scores"
SOURCE_PATH = SOURCE_DIR / "source.json"
PE_STATUS_PATH = SOURCE_DIR / "pe_status.json"
PE_LINES_PATH = SOURCE_DIR / "pe_lines.json"
EXTRACT_PATH = REPO / "data" / "externals" / "fiscal-lab-memo-scores.json"

EXTRACT_SHA256 = "a6f81e764bab9d3a1c92b60bb495cdd929e3cb1ba340e6e18b4bf341a2203538"
PE_STATUS_SHA256 = "29482cd25e5e96368d64993198087d4a4bfb5852fb547c7adb8011f830871122"
PE_LINES_SHA256 = "a1cbc2e07024cd8b440473ead573c1c24995971a58d7c17fdea8a382c7dc0614"

SOURCE = "fiscal_lab"
REGISTRY_MARK = "fiscal_lab_memo_scores"
LANE_ID = "fiscal-lab-memo-scores"
UPDATED = "2026-11-26"
RELEASED = "2026-11-24"
SOURCE_PIN = "dashboard_20261125"
WINDOW = "FY2027-2036"
PERIOD_START, PERIOD_END = 2027, 2036

ENGINE_PIN = "2.2.2"  # policyengine-us source the statuses were judged against
# Every classifier run this module writes is "fiscal-lab-pe-status-<judged>",
# with <judged> an ISO date, and each of its rows is a valueless pe_gap under
# NO_RUN_BUNDLE. A rerun deletes exactly the rows of that shape, so a later
# dated reclassification leaves no gap row from an earlier one behind, while
# a result of any other shape survives whatever its run id.
STATUS_RUN_PREFIX = "fiscal-lab-pe-status-"
STATUS_RUN_GLOB = STATUS_RUN_PREFIX + "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
STATUS_RUN_ID = STATUS_RUN_PREFIX + "2026-11-26"
STATUS_COMPUTED_AT = "2026-11-26T00:00:00+00:00"
# The feed labels a result's release from its bundle id; "no run" reads as
# what it is (the annotations say the status is judged against the source).
NO_RUN_BUNDLE = "no run"

N_BILLS = 110
N_RANGES = 69
# The CSV's FY columns: each bill's central case by fiscal year, labelled by
# the year the fiscal year ends in, as every live claim's period is.
YEARS = tuple(range(PERIOD_START, PERIOD_END + 1))
N_YEARS = len(YEARS)
N_TOTALS = N_BILLS + 2 * N_RANGES
N_BILL_CLAIMS = N_TOTALS + N_BILLS * N_YEARS

# The two bills PolicyEngine/fiscal-lab-comparison is replicating: whatever
# pe_status.json says of the rest, their bill claims stay not_computed, since
# it runs only some of their provisions. Its results sit on line claims, one
# per comparison line and case: H.R. 4849's three lines with low, central and
# high cases, and H.R. 1428's six with the central case alone.
COMPARISON_REPO = "https://github.com/PolicyEngine/fiscal-lab-comparison"
COMPARISON_BILLS = {"H_R_4849", "H_R_1428"}
LINE_RANGES = {"H_R_4849": True, "H_R_1428": False}
N_LINES = {"H_R_4849": 3, "H_R_1428": 6}
# The original provision strings are part of the published claim IDs.
# Key them by the Fiscal Lab rows being compared, independent of the
# comparison's display name. A new grouping needs an explicit decision.
_PROVISIONS = {
    ("Federal Medicaid and CHIP spending",): "Federal Medicaid and CHIP spending",
    ("Premium tax credits for marketplace coverage",): "Premium tax credits",
    ("Basic Health Program",): "Basic Health Program",
    (
        "Medicaid: Part B premiums for new Qualified Medicare Beneficiary and other Medicare Savings Program enrollees, federal share",
        "Medicaid: cost sharing for new Qualified Medicare Beneficiaries, federal share",
        "Less: premiums and cost sharing of people 65+ already in Fiscal Lab’s coverage model’s Medicaid run of the bill",
    ): "Medicare Savings Programs (federal Medicaid share)",
    (
        "SNAP: current participants, standard deduction at 8.31 percent of the household’s own line (no ramp)",
        "SNAP: newly eligible households, with take-up ramp",
    ): "SNAP",
    (
        "School meals, children outside community eligibility schools: category and meal-taking under the household’s line",
        "School meals, CEP schools: free claim rises with the identified-student percentage",
    ): "School meals",
}
# The comparison simulation each bill's lines come from.
_SIMULATION = {"H_R_4849": "hr4849_coverage", "H_R_1428": "hr1428_poverty_line"}
N_LINE_CLAIMS = sum(n * (3 if LINE_RANGES[s] else 1) for s, n in N_LINES.items())
N_CLAIMS = N_BILL_CLAIMS + N_LINE_CLAIMS
# Each comparison run this module writes is "fiscal-lab-comparison-<the
# commit's first 12 hex digits>". A rerun replaces the rows with this run-id
# shape and a fiscal-lab-comparison construction on retained line claims.
LINE_RUN_PREFIX = "fiscal-lab-comparison-"
LINE_RUN_GLOB = LINE_RUN_PREFIX + "[0-9a-f]" * 12
LINE_STATUS = {
    "no": ComparisonStatus.CONCEPT_MISMATCH,
    "partly": ComparisonStatus.CONSTRUCTED,
}
_FY_RULES = {
    "coverage": (
        "a fiscal year takes a quarter of the calendar year before it and "
        "three quarters of its own"
    ),
    "october": (
        "a fiscal year takes a quarter of the calendar year before it and "
        "three quarters of its own, except that the first calendar year's "
        "change goes wholly to the next fiscal year"
    ),
    "school_year": (
        "a fiscal year takes five sixths of the school year before it and one "
        "sixth of its own"
    ),
}

SIGN_CONVENTION = "positive = cost (adds to federal deficits)"
FISCAL_MEASURE = "deficit_effect_direct_spending_and_revenues"

_TOP_FIELDS = {
    "schema_version",
    "registry",
    "source_pin",
    "source_sha256",
    "build",
    "unit",
    "bills",
    "lines",
}
_UNIT = "billions of dollars, as the page's CSV prints them"
_LINE_FIELDS = ("slug", "line", "fiscal_lab_lines", "central", "low", "high")
_PE_LINES_TOP = {
    "schema_version",
    "registry",
    "repository",
    "commit",
    "committed_at",
    "table",
    "script",
    "runs",
    "sign_convention",
    "lines",
}
_PE_LINE_FIELDS = (
    "slug",
    "simulation",
    "line",
    "fiscal_lab_lines",
    "policyengine_variables",
    "fiscal_year_rule",
    "same_input",
    "annotation",
    "policyengine_cost_bn",
    "total_bn",
)
_PE_RUN_FIELDS = (
    "commit",
    "policyengine",
    "policyengine-us",
    "policyengine-core",
    "data_build",
)
_PE_VALUE = re.compile(r"^-?\d+\.\d{1,3}$")
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")
# The numbers a comparison note may hold once pe_lines.py has reworded it,
# and years; any other number may be a Fiscal Lab figure. This is the
# ingest's own copy of pe_lines.py's ALLOWED_NUMBERS (see the reasons
# there), so a pe_lines.json edited by hand is checked too; a test keeps
# the two equal.
_ALLOWED_NUMBERS = frozenset(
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
_FIGURE_NUMBER = r"\d+(?:\.\d+)?"
# pe_lines.py's patterns, copied: an amount in billions or trillions (or
# a bare lowercase bn or tn), a dollar figure other than the statutory
# literals, a percentage above or below Fiscal Lab, or an average of some
# multiple.
_QUOTES_A_FIGURE = re.compile(
    r"\b(?:billion|trillion)s?\b|(?-i:\b(?:bn|tn)\b)|\d\s*(?:bn|tn|mn|[kmbt])\b"
    r"|\$(?!(?:6,960|580)\b"
    r"(?![.,]\d|\s*(?:[kmbt]|mn|bn|tn|thousand|million)\b))"
    rf"|{_FIGURE_NUMBER} percent (?:above|below) Fiscal Lab"
    rf"|averag\w*(?: of)?(?: about| roughly)? {_FIGURE_NUMBER}",
    re.IGNORECASE,
)
_YEAR_TOKEN = re.compile(r"20[23]\d")
_NUMBER_TOKEN = re.compile(r"\.?\d+(?:[.,]\d+)*")


def _quoted_figure(note: str) -> str | None:
    """The first thing in a comparison note that may be a Fiscal Lab figure:
    a pattern above, or a number neither listed nor a year."""
    found = _QUOTES_A_FIGURE.search(note)
    if found:
        return found.group(0)
    for token in _NUMBER_TOKEN.findall(note):
        if token not in _ALLOWED_NUMBERS and not _YEAR_TOKEN.fullmatch(token):
            return token
    return None


_ROW_FIELDS = (
    "slug",
    "bill",
    "kind",
    "congress",
    "version",
    "title",
    "models",
    "window",
    "central",
    "low",
    "high",
    "annual",
    "effect",
    "url",
    "bill_url",
)
_ANNUAL_KEYS = [f"FY{year}" for year in YEARS]
_SUPERSEDED_FIELDS = {"build", "central", "low", "high", "changelog_id"}
# The one bill Fiscal Lab revised after the release; its released values
# ride along as `superseded`.
SUPERSEDED_SLUGS = {"H_R_4849"}
_OPTIONAL_ROW_FIELDS = {"superseded", "range_rounded"}
# Slug prefix -> the bill label Fiscal Lab prints, and the row's kind.
_LABELS = {"H_R": "H.R.", "S": "S.", "H_J_Res": "H.J.Res."}
_KIND_OF_PREFIX = {
    "H_R": "bill",
    "S": "bill",
    "H_J_Res": "resolution",
    "Concept": "proposal",
}
_KINDS = {"bill", "resolution", "proposal"}
_VERSIONS = {"introduced", "memo_description"}
_EFFECTS = {
    1: "adds to deficits",
    -1: "reduces deficits",
    0: "no significant effect",
}
_VALUE = re.compile(r"^-?\d+\.\d{3}$")
_SLUG = re.compile(r"^(?:H_R|H_J_Res|S)_\d+$|^Concept_[A-Za-z0-9_]+$")
_PAGE = (
    "https://fiscallab.org/score/healthcare-working-group-memo-scores/dashboard.html#"
)
# congress.gov bill pages, or bill text for an earlier Congress's bill
_BILL_URL = re.compile(
    r"^https://www\.congress\.gov/(?:bill/(\d+)(?:st|nd|rd|th)-congress/"
    r"(?:house-bill|senate-bill|house-joint-resolution)/\d+$"
    r"|(\d+)/bills/[a-z]+\d+/)"
)

_STATUS_TOP = {
    "schema_version",
    "registry",
    "engine",
    "judged",
    "method",
    "statuses",
    "bills",
}
_ENTRY_FIELDS = {"status", "scope", "gap_class", "reason", "pe_paths"}
# not_computed: PolicyEngine's levers carry all or most of the score;
# pe_gap: they carry a minority of it (partial) or none of it.
_SCOPES = {"not_computed": {"full", "partial"}, "pe_gap": {"partial", "none"}}
_GAP_CLASS = re.compile(r"^[a-z][a-z0-9_]*$")
# Reasons are PolicyEngine's side in our words: no Fiscal Lab dollar figure
# (its component lines are not committed). Program names that look like
# figures ("340B", "H-1B", "H-2A") are blanked before the check.
_PROGRAM_NAMES = re.compile(r"\b340B\b|\bH-[12][ABC]?\b", re.IGNORECASE)
_DOLLARS = re.compile(
    r"\$|\b(?:million|billion|trillion|dollars?|USD)\b"
    r"|\b\d[\d,]*(?:\.\d+)?\s?(?:bn|mn|[BM])\b",
    re.IGNORECASE,
)


def _quotes_dollars(text: str) -> bool:
    return bool(_DOLLARS.search(_PROGRAM_NAMES.sub(" ", text)))


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _require_hash(path: Path, expected: str, label: str) -> None:
    actual = _sha256(path)
    if actual != expected:
        raise ValueError(f"Fiscal Lab {label} SHA-256 drifted: {actual} != {expected}")


def _sign(text: str) -> int:
    value = Decimal(text)
    return (value > 0) - (value < 0)


def load_source(path: Path = SOURCE_PATH) -> dict:
    """source.json: every raw file is recorded by hash and none is stored."""
    source = json.loads(path.read_text())
    raw = {r["id"]: r for r in source["raw"]}
    if len(raw) != len(source["raw"]):
        raise ValueError("Fiscal Lab source.json: duplicate raw ids")
    if any(r["stored_in_repo"] is not False for r in raw.values()):
        raise ValueError("Fiscal Lab raw files must all be stored_in_repo false")
    if SOURCE_PIN not in raw or not re.fullmatch(
        r"[0-9a-f]{64}", raw[SOURCE_PIN]["sha256"]
    ):
        raise ValueError(f"Fiscal Lab source.json: no hash for {SOURCE_PIN}")
    return source


def _nonempty(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_extract(payload: dict, source: dict) -> None:
    """The extract's shape and census, and its tie to source.json: the page
    hash and build it was rebuilt from must be the ones source.json pins."""
    if set(payload) != _TOP_FIELDS:
        raise ValueError(f"Fiscal Lab extract top level drifted: {sorted(payload)}")
    if payload["schema_version"] != 1 or payload["registry"] != REGISTRY_MARK:
        raise ValueError("Fiscal Lab extract schema version or registry drifted")
    if payload["source_pin"] != SOURCE_PIN:
        raise ValueError(f"Fiscal Lab extract pin drifted: {payload['source_pin']}")
    page = {r["id"]: r for r in source["raw"]}[SOURCE_PIN]
    if payload["source_sha256"] != page["sha256"] or payload["build"] != page.get(
        "build"
    ):
        raise ValueError("Fiscal Lab extract and source.json pin different pages")
    if payload["unit"] != _UNIT:
        raise ValueError(f"Fiscal Lab extract unit drifted: {payload['unit']!r}")
    rows = payload["bills"]
    if len(rows) != N_BILLS:
        raise ValueError(f"Fiscal Lab census: {len(rows)} bills, expected {N_BILLS}")
    slugs = [r.get("slug") for r in rows]
    if len(set(slugs)) != len(slugs):
        raise ValueError("Fiscal Lab extract: duplicate slugs")
    ranges = 0
    for row in rows:
        slug = row.get("slug")
        extra = set(row) - set(_ROW_FIELDS)
        if (
            tuple(k for k in row if k in _ROW_FIELDS) != _ROW_FIELDS
            or extra - _OPTIONAL_ROW_FIELDS
        ):
            raise ValueError(f"Fiscal Lab row schema drifted: {slug}")
        if not isinstance(slug, str) or not _SLUG.match(slug):
            raise ValueError(f"Fiscal Lab slug malformed: {slug!r}")
        if row["kind"] not in _KINDS or row["version"] not in _VERSIONS:
            raise ValueError(f"{slug}: unknown kind or version")
        if (row["kind"] == "proposal") != (row["bill"] is None):
            raise ValueError(f"{slug}: a proposal, and only a proposal, has no bill")
        prefix = "Concept" if slug.startswith("Concept_") else slug.rsplit("_", 1)[0]
        if row["kind"] != _KIND_OF_PREFIX[prefix]:
            raise ValueError(f"{slug}: kind {row['kind']!r} does not fit the slug")
        if row["bill"] is not None:
            prefix, number = slug.rsplit("_", 1)
            if row["bill"] != f"{_LABELS.get(prefix)} {number}":
                raise ValueError(f"{slug}: bill label {row['bill']!r} is not its slug")
        if not _nonempty(row["title"]):
            raise ValueError(f"{slug}: no title")
        if row["congress"] is None and row["version"] != "memo_description":
            raise ValueError(f"{slug}: an introduced bill needs its Congress")
        if row["window"] != WINDOW:
            raise ValueError(f"{slug}: window {row['window']!r}")
        if row["url"] != _PAGE + slug:
            raise ValueError(f"{slug}: link is not the bill's dashboard page")
        if row["bill_url"] is not None:
            m = _BILL_URL.match(row["bill_url"])
            if not m or (m.group(1) or m.group(2)) != row["congress"]:
                raise ValueError(f"{slug}: congress.gov link and Congress disagree")
        if row["congress"] is not None and not re.fullmatch(r"\d{3}", row["congress"]):
            raise ValueError(f"{slug}: Congress {row['congress']!r}")
        if (
            not isinstance(row["models"], list)
            or not row["models"]
            or not all(_nonempty(m) for m in row["models"])
        ):
            raise ValueError(f"{slug}: no model label")
        if (row["low"] is None) != (row["high"] is None):
            raise ValueError(f"{slug}: a range needs both ends")
        values = [row["central"]] + (
            [] if row["low"] is None else [row["low"], row["high"]]
        )
        if not all(isinstance(v, str) and _VALUE.fullmatch(v) for v in values):
            raise ValueError(f"{slug}: values must print as the CSV's 3 decimals")
        if row["low"] is not None:
            ranges += 1
            if (
                not Decimal(row["low"])
                <= Decimal(row["central"])
                <= Decimal(row["high"])
            ):
                raise ValueError(f"{slug}: the range does not bracket the central case")
        annual = row["annual"]
        if not isinstance(annual, dict) or list(annual) != _ANNUAL_KEYS:
            raise ValueError(
                f"{slug}: the annual path must be FY{PERIOD_START}-{PERIOD_END}"
            )
        if not all(isinstance(v, str) and _VALUE.fullmatch(v) for v in annual.values()):
            raise ValueError(
                f"{slug}: annual values must print as the CSV's 3 decimals"
            )
        if sum(Decimal(v) for v in annual.values()) != Decimal(row["central"]):
            raise ValueError(f"{slug}: the annual path does not add to the total")
        if row["effect"] != _EFFECTS[_sign(row["central"])]:
            raise ValueError(f"{slug}: effect {row['effect']!r} disagrees with sign")
        if "range_rounded" in row and (
            row["range_rounded"] is not True or row["low"] is None
        ):
            raise ValueError(f"{slug}: range_rounded is true and needs a range")
        if ("superseded" in row) != (slug in SUPERSEDED_SLUGS):
            raise ValueError(f"{slug}: only {sorted(SUPERSEDED_SLUGS)} is superseded")
        if "superseded" in row:
            sup = row["superseded"]
            if set(sup) != _SUPERSEDED_FIELDS or (sup["low"] is None) != (
                row["low"] is None
            ):
                raise ValueError(f"{slug}: superseded record drifted")
            old = [sup["central"]] + (
                [] if sup["low"] is None else [sup["low"], sup["high"]]
            )
            if not all(isinstance(v, str) and _VALUE.fullmatch(v) for v in old):
                raise ValueError(f"{slug}: superseded values must print as 3 decimals")
            if sup["low"] is not None and not (
                Decimal(sup["low"]) <= Decimal(sup["central"]) <= Decimal(sup["high"])
            ):
                raise ValueError(f"{slug}: the superseded range does not bracket")
            if not _nonempty(sup["build"]) or not _nonempty(sup["changelog_id"]):
                raise ValueError(f"{slug}: superseded build or changelog id missing")
    if ranges != N_RANGES:
        raise ValueError(f"Fiscal Lab census: {ranges} ranges, expected {N_RANGES}")
    validate_lines(payload["lines"], {r["slug"]: r for r in rows})


def validate_lines(lines: list, bills: dict) -> None:
    """The comparison lines: on the two comparison bills only, in census,
    each with its score-table labels and the CSV's 3 decimals, and a low
    and a high case exactly on H.R. 4849's."""
    if not isinstance(lines, list) or not lines:
        raise ValueError("Fiscal Lab extract: lines must be a non-empty list")
    seen = []
    for line in lines:
        if not isinstance(line, dict) or tuple(line) != _LINE_FIELDS:
            raise ValueError(f"Fiscal Lab line schema drifted: {line!r:.80}")
        slug = line["slug"]
        if slug not in COMPARISON_BILLS or slug not in bills:
            raise ValueError(f"Fiscal Lab line on {slug!r}, not a comparison bill")
        if not _nonempty(line["line"]):
            raise ValueError(f"{slug}: a line needs its comparison name")
        labels = line["fiscal_lab_lines"]
        if (
            not isinstance(labels, list)
            or not labels
            or not all(_nonempty(label) for label in labels)
            or len(set(labels)) != len(labels)
        ):
            raise ValueError(f"{slug} {line['line']!r}: score-table labels")
        ranged = line["low"] is not None
        if (line["high"] is not None) != ranged or ranged != LINE_RANGES[slug]:
            raise ValueError(f"{slug} {line['line']!r}: low and high cases")
        values = [line["central"]] + ([line["low"], line["high"]] if ranged else [])
        if not all(isinstance(v, str) and _VALUE.fullmatch(v) for v in values):
            raise ValueError(f"{slug} {line['line']!r}: values must print 3 decimals")
        seen.append((slug, line["line"]))
    if len(set(seen)) != len(seen):
        raise ValueError("Fiscal Lab extract: a comparison line appears twice")
    counts = {slug: sum(s == slug for s, _ in seen) for slug in COMPARISON_BILLS}
    if counts != N_LINES:
        raise ValueError(f"Fiscal Lab line census: {counts}, expected {N_LINES}")


def load_extract(
    path: Path = EXTRACT_PATH, *, verify_sha: bool = True, source: dict | None = None
) -> dict:
    if verify_sha:
        _require_hash(path, EXTRACT_SHA256, "extract")
    payload = json.loads(path.read_text())
    validate_extract(payload, source or load_source())
    return payload


def validate_pe_status(status: dict, slugs: set[str]) -> None:
    if set(status) != _STATUS_TOP:
        raise ValueError(f"Fiscal Lab pe_status top level drifted: {sorted(status)}")
    if status["schema_version"] != 1 or status["registry"] != REGISTRY_MARK:
        raise ValueError("Fiscal Lab pe_status schema version or registry drifted")
    if status["engine"] != f"policyengine-us {ENGINE_PIN}":
        raise ValueError(f"Fiscal Lab pe_status engine drifted: {status['engine']}")
    if status["judged"] != STATUS_COMPUTED_AT[:10] or not _DATE.match(status["judged"]):
        raise ValueError(f"Fiscal Lab pe_status judged {status['judged']!r}")
    if not _nonempty(status["method"]) or set(status["statuses"]) != set(_SCOPES):
        raise ValueError("Fiscal Lab pe_status method or status legend drifted")
    if not all(_nonempty(v) for v in status["statuses"].values()):
        raise ValueError("Fiscal Lab pe_status status legend has an empty entry")
    bills = status["bills"]
    if set(bills) != slugs:
        raise ValueError(
            "Fiscal Lab pe_status census drifted: "
            f"missing={sorted(slugs - set(bills))}, extra={sorted(set(bills) - slugs)}"
        )
    for slug, entry in bills.items():
        if set(entry) - {"counterpart"} != _ENTRY_FIELDS:
            raise ValueError(f"{slug}: pe_status fields drifted: {sorted(entry)}")
        if entry["status"] not in _SCOPES:
            raise ValueError(f"{slug}: pe status {entry['status']!r}")
        if entry["scope"] not in _SCOPES[entry["status"]]:
            raise ValueError(f"{slug}: scope {entry['scope']!r} for {entry['status']}")
        if not _GAP_CLASS.match(entry["gap_class"]):
            raise ValueError(f"{slug}: gap_class {entry['gap_class']!r}")
        if (entry["gap_class"] == "none") != (entry["scope"] == "full"):
            raise ValueError(f"{slug}: only a full scope has no gap class")
        if not _nonempty(entry["reason"]) or _quotes_dollars(entry["reason"]):
            raise ValueError(f"{slug}: reason empty or quotes a dollar figure")
        if not isinstance(entry["pe_paths"], list) or not all(
            isinstance(p, str) and p.startswith("policyengine_us/")
            for p in entry["pe_paths"]
        ):
            raise ValueError(f"{slug}: pe_paths must be policyengine_us paths")
        if entry["status"] == "not_computed" and not entry["pe_paths"]:
            raise ValueError(f"{slug}: not_computed must name the levers it would use")
        if slug in COMPARISON_BILLS:
            if entry["status"] != "not_computed" or COMPARISON_REPO not in entry.get(
                "counterpart", ""
            ):
                raise ValueError(
                    f"{slug}: stays not_computed, pointing at {COMPARISON_REPO}"
                )
        elif "counterpart" in entry:
            raise ValueError(f"{slug}: only the comparison bills name a counterpart")


def load_pe_status(
    slugs: set[str], path: Path = PE_STATUS_PATH, *, verify_sha: bool = True
) -> dict:
    if verify_sha:
        _require_hash(path, PE_STATUS_SHA256, "pe_status")
    status = json.loads(path.read_text())
    validate_pe_status(status, slugs)
    return status


def validate_pe_lines(doc: dict, lines: list[dict]) -> None:
    """pe_lines.json: PolicyEngine's side of each comparison line, tied to
    one commit of COMPARISON_REPO, its yearly costs adding to its total, and
    the same lines, in the same order and with the same score-table labels,
    as the extract's."""
    if set(doc) != _PE_LINES_TOP:
        raise ValueError(f"Fiscal Lab pe_lines top level drifted: {sorted(doc)}")
    if doc["schema_version"] != 1 or doc["registry"] != REGISTRY_MARK:
        raise ValueError("Fiscal Lab pe_lines schema version or registry drifted")
    if doc["repository"] != COMPARISON_REPO or not _HEX40.match(doc["commit"]):
        raise ValueError("Fiscal Lab pe_lines must pin a commit of the comparison")
    # Line claims carry no pe_gap row, so their results need no date after
    # the classifier's stamp; a reclassification on a later date leaves them.
    if not _STAMP.match(doc["committed_at"]):
        raise ValueError(
            f"Fiscal Lab pe_lines committed_at {doc['committed_at']!r} must be a "
            "UTC stamp"
        )
    for part in ("table", "script"):
        if set(doc[part]) != {"path", "sha256"} or not _HEX64.match(
            doc[part]["sha256"]
        ):
            raise ValueError(f"Fiscal Lab pe_lines {part} pin drifted")
    runs = doc["runs"]
    if (
        tuple(runs) != _PE_RUN_FIELDS
        or not _HEX40.match(runs["commit"])
        or not all(_nonempty(runs[f]) for f in _PE_RUN_FIELDS)
    ):
        raise ValueError("Fiscal Lab pe_lines runs record drifted")
    if runs["policyengine-us"] != ENGINE_PIN:
        raise ValueError(f"Fiscal Lab pe_lines ran policyengine-us {runs!r}")
    if doc["sign_convention"] != SIGN_CONVENTION:
        raise ValueError("Fiscal Lab pe_lines sign convention drifted")
    keys = [f"FY{year}" for year in YEARS]
    for pe in doc["lines"]:
        where = f"{pe.get('slug')} {pe.get('line')!r}"
        if tuple(pe) != _PE_LINE_FIELDS:
            raise ValueError(f"Fiscal Lab pe_lines {where}: fields drifted")
        if pe["fiscal_year_rule"] not in _FY_RULES or pe["same_input"] not in (
            LINE_STATUS
        ):
            raise ValueError(f"{where}: fiscal-year rule or same-input verdict")
        if not pe["policyengine_variables"] or not all(
            isinstance(v, str) and re.fullmatch(r"[a-z][a-z0-9_]*", v)
            for v in pe["policyengine_variables"]
        ):
            raise ValueError(f"{where}: PolicyEngine variables")
        # The note names PolicyEngine's, Microcosm's and the law's numbers
        # (a $580-a-month income test); pe_lines.py rewords every Fiscal Lab
        # figure, and this check fails on any number in digits it does not
        # list.
        if not _nonempty(pe["annotation"]):
            raise ValueError(f"{where}: annotation empty")
        figure = _quoted_figure(pe["annotation"])
        if figure is not None:
            raise ValueError(
                f"{where}: annotation may quote a Fiscal Lab figure ({figure!r}); "
                "reword it in pe_lines.py REWORDED, or list the number in "
                "pe_lines.py ALLOWED_NUMBERS and here in _ALLOWED_NUMBERS"
            )
        if not isinstance(pe["slug"], str) or pe["simulation"] != _SIMULATION.get(
            pe["slug"]
        ):
            raise ValueError(f"{where}: simulation {pe['simulation']!r}")
        cost = pe["policyengine_cost_bn"]
        if list(cost) != keys or not all(
            isinstance(v, str) and _PE_VALUE.fullmatch(v) for v in cost.values()
        ):
            raise ValueError(f"{where}: the yearly costs must be FY2027-2036")
        if not _VALUE.fullmatch(pe["total_bn"]) or sum(
            Decimal(v) for v in cost.values()
        ) != Decimal(pe["total_bn"]):
            raise ValueError(f"{where}: the yearly costs do not add to the total")
    ours = [(p["slug"], p["line"], p["fiscal_lab_lines"]) for p in doc["lines"]]
    theirs = [(x["slug"], x["line"], x["fiscal_lab_lines"]) for x in lines]
    if ours != theirs:
        raise ValueError("Fiscal Lab pe_lines and the extract name different lines")


def load_pe_lines(
    lines: list[dict], path: Path = PE_LINES_PATH, *, verify_sha: bool = True
) -> dict:
    if verify_sha:
        _require_hash(path, PE_LINES_SHA256, "pe_lines")
    doc = json.loads(path.read_text())
    validate_pe_lines(doc, lines)
    return doc


def _conditions() -> dict:
    return {
        "geography": "US",
        "benchmark_class": BenchmarkClass.DIFFERENT_MODEL.value,
        "sign_convention": SIGN_CONVENTION,
        "fiscal_measure": FISCAL_MEASURE,
        "data_vintage": "cbo_baseline_2026_02",
    }


def policy_slug(slug: str) -> str:
    """H_R_4849 -> federal.hr4849; Concept_Medicare_for_Kids ->
    federal.concept.medicare_for_kids (memo proposals have no bill)."""
    if slug.startswith("Concept_"):
        return "federal.concept." + slug[len("Concept_") :].lower()
    return "federal." + slug.replace("_", "").lower()


def _reform(row: dict):
    detail = {"version": row["version"]}
    if row["congress"] is not None:
        detail["congress"] = row["congress"]
    return policy_ref(policy_slug(row["slug"]), **detail)


def _usd(text: str) -> float:
    return float(Decimal(text) * 1_000_000_000)


# Interest is on every bill's page, apart from the figure. Spending subject
# to appropriation is in the page's data for 12 bills, but only 11 of their
# notes show it, so the notes say only that the figure leaves it out.
_EXCLUDED = (
    "Interest, which the page shows separately, is not part of the figure, "
    "and neither is spending subject to appropriation."
)
_TOTAL_SCOPE = "Ten-year total of direct spending and revenues. " + _EXCLUDED
_YEAR_SCOPE = (
    f"One fiscal year of the central case's {WINDOW} path, as the page's CSV "
    "prints it: direct spending and revenues. "
    + _EXCLUDED
    + " Fiscal Lab gives no low or high case by year."
)
# H.R. 4849's years are the revised build's; the app shows `window`.
REVISED_WINDOW = "FY{year} (revised build)"
_LINE_SCOPE = (
    "Ten-year total of the bill's score-table lines that "
    "PolicyEngine/fiscal-lab-comparison matches to one of its own lines: the "
    "line's figure, or where the comparison matches several, their sum, added "
    "here from the page's figures. Fiscal Lab gives a low and a high case by "
    "line on H.R. 4849 and not on H.R. 1428."
)


def _publication(
    row: dict,
    scenario: str,
    entry: dict,
    payload: dict,
    source: dict,
    year: int | None = None,
) -> dict:
    """A total's publication, or with ``year`` that fiscal year's on the
    central case's path.

    A year carries no range note, since Fiscal Lab gives no range by year,
    and no superseded values: H.R. 4849's released path is not recorded,
    and its years' path_note and window say so. Nor does a year carry
    Fiscal Lab's effect label, which describes the ten-year total (a year
    of $0 can sit on a bill that adds to deficits): it carries that label
    as ten_year_effect."""
    if year is not None and scenario != "central":
        raise ValueError("Fiscal Lab gives a path by year for the central case only")
    name = row["title"] if row["bill"] is None else f"{row['bill']}: {row['title']}"
    value = row[scenario] if year is None else row["annual"][f"FY{year}"]
    publication = {
        "registry": REGISTRY_MARK,
        "publish_without_result": True,
        "publisher": source["organization"],
        "title": "Memo Bill Scores",
        "name": name,
        "kind": row["kind"],
        "date": RELEASED,
        "build": payload["build"],
        "url": row["url"],
        "bill_url": row["bill_url"],
        "window": WINDOW if year is None else f"FY{year}",
        "scenario": scenario,
        "value_verbatim": f"{value} ($ billions)",
        "effect": row["effect"],
        "models": list(row["models"]),
        "scope_note": _TOTAL_SCOPE if year is None else _YEAR_SCOPE,
        "source_pin": SOURCE_PIN,
        "source_sha256": {r["id"]: r for r in source["raw"]}[SOURCE_PIN]["sha256"],
        "pe_status": entry["status"],
        "pe_scope": entry["scope"],
    }
    if entry["status"] == "pe_gap":
        publication["pe_missing"] = entry["reason"]
    if "counterpart" in entry:
        publication["pe_counterpart"] = entry["counterpart"]
    if year is not None:
        publication["ten_year_effect"] = publication.pop("effect")
        if "superseded" in row:
            publication["window"] = REVISED_WINDOW.format(year=year)
            publication["path_note"] = (
                f"The {payload['build']} build's path. Fiscal Lab revised this "
                "bill after the release; the released path is not recorded "
                "here, and the bill's total claims carry the released totals."
            )
        return publication
    if scenario != "central" and row.get("range_rounded"):
        publication["range_rounded"] = True
        publication["range_note"] = (
            "Fiscal Lab's CSV and headline range round this case to $0.1 "
            "billion. The total row of the bill's score table carries it to "
            "three decimals in the page's embedded data; the page's table "
            "prints one decimal."
        )
    if "superseded" in row:
        sup = row["superseded"]
        publication["superseded"] = {
            "build": sup["build"],
            "value_verbatim": f"{sup[scenario]} ($ billions)",
            "changelog_id": sup["changelog_id"],
        }
    return publication


def stage_scores(
    payload: dict | None = None,
    status: dict | None = None,
    source: dict | None = None,
) -> list[ExternalScore]:
    source = source or load_source()
    payload = payload if payload is not None else load_extract(source=source)
    validate_extract(payload, source)
    slugs = {r["slug"] for r in payload["bills"]}
    status = status if status is not None else load_pe_status(slugs)
    validate_pe_status(status, slugs)
    scores = []
    for row in payload["bills"]:
        entry = status["bills"][row["slug"]]
        conditions = _conditions()
        scenarios = ["central"] + ([] if row["low"] is None else ["low", "high"])
        for scenario in scenarios:
            scores.append(
                ExternalScore(
                    source=SOURCE,
                    source_model="Fiscal Lab: " + "; ".join(row["models"]),
                    source_column=(
                        f"{WINDOW} total, {scenario} case: {row[scenario]} ($bn"
                        + (
                            ", rounded by Fiscal Lab to $0.1bn)"
                            if scenario != "central" and row.get("range_rounded")
                            else ")"
                        )
                    ),
                    publication=_publication(row, scenario, entry, payload, source),
                    metric=Metric.PRIMARY_DEFICIT_CHANGE,
                    unit_concept=UnitConcept.USD,
                    period=PERIOD_END,
                    time_basis=TimeBasis.FISCAL_YEAR,
                    value=_usd(row[scenario]),
                    value_kind="usd",
                    conditions={
                        **conditions,
                        "window_kind": "total",
                        "scenario": scenario,
                    },
                    reform=_reform(row),
                    calibration_relationship=CalibrationRelationship.HELD_OUT,
                    period_start=PERIOD_START,
                    period_end=PERIOD_END,
                )
            )
        # One single-year claim per fiscal year, beside the total, as PWBM,
        # JCT and NZ Treasury stage theirs: the total's conditions without
        # window_kind, and no period_start or period_end.
        vintage = (
            f"; {payload['build']} build, revised after the release"
            if "superseded" in row
            else ""
        )
        for year in YEARS:
            value = row["annual"][f"FY{year}"]
            scores.append(
                ExternalScore(
                    source=SOURCE,
                    source_model="Fiscal Lab: " + "; ".join(row["models"]),
                    source_column=f"FY{year}, central case: {value} ($bn{vintage})",
                    publication=_publication(
                        row, "central", entry, payload, source, year=year
                    ),
                    metric=Metric.PRIMARY_DEFICIT_CHANGE,
                    unit_concept=UnitConcept.USD,
                    period=year,
                    time_basis=TimeBasis.FISCAL_YEAR,
                    value=_usd(value),
                    value_kind="usd",
                    conditions={**conditions, "scenario": "central"},
                    reform=_reform(row),
                    calibration_relationship=CalibrationRelationship.HELD_OUT,
                )
            )
    if len(scores) != N_BILL_CLAIMS:
        raise ValueError(
            f"Fiscal Lab census: {len(scores)} bill claims, not {N_BILL_CLAIMS}"
        )
    return finish(scores, REGISTRY_MARK)


def _line_publication(
    row: dict, line: dict, scenario: str, pe: dict, payload: dict, source: dict
) -> dict:
    """A line claim's publication: the bill's page and models, the summed
    labels, and the comparison commit its PolicyEngine result comes from.
    It carries no effect label (that describes the bill's total) and no
    pe_status: the bill's status is the bill's, and the line has a result."""
    labels = line["fiscal_lab_lines"]
    value = line[scenario]
    summed = f", the sum of {len(labels)} score-table lines" if len(labels) > 1 else ""
    return {
        "registry": REGISTRY_MARK,
        "publish_without_result": True,
        "publisher": source["organization"],
        "title": "Memo Bill Scores",
        "name": f"{row['bill']}: {line['line']} line",
        "kind": row["kind"],
        "date": RELEASED,
        "build": payload["build"],
        "url": row["url"],
        "bill_url": row["bill_url"],
        "window": WINDOW,
        "scenario": scenario,
        "value_verbatim": f"{value} ($ billions{summed})",
        "fiscal_lab_lines": list(labels),
        "models": list(row["models"]),
        "scope_note": _LINE_SCOPE,
        "source_pin": SOURCE_PIN,
        "source_sha256": {r["id"]: r for r in source["raw"]}[SOURCE_PIN]["sha256"],
        "pe_counterpart": (
            f"PolicyEngine/fiscal-lab-comparison at {pe['commit'][:8]} "
            f"({COMPARISON_REPO}/tree/{pe['commit']}): its {line['line']!r} line"
        ),
    }


def stage_lines(
    payload: dict | None = None,
    pe_lines: dict | None = None,
    source: dict | None = None,
) -> list[ExternalScore]:
    """One claim per comparison line and case, beside the bill's totals: the
    bill's reform and conditions with a stable provision key. The current
    comparison name stays in the publication's pe_counterpart."""
    source = source or load_source()
    payload = payload if payload is not None else load_extract(source=source)
    validate_extract(payload, source)
    pe = pe_lines if pe_lines is not None else load_pe_lines(payload["lines"])
    validate_pe_lines(pe, payload["lines"])
    bills = {r["slug"]: r for r in payload["bills"]}
    scores = []
    for line in payload["lines"]:
        row = bills[line["slug"]]
        labels = line["fiscal_lab_lines"]
        provision = _PROVISIONS.get(tuple(labels))
        if provision is None:
            raise ValueError(f"Unmapped Fiscal Lab provision: {labels!r}")
        quoted = "; ".join(f'"{label}"' for label in labels)
        named = (
            f"the sum of Fiscal Lab's lines {quoted}"
            if len(labels) > 1
            else f"Fiscal Lab's line {quoted}"
        )
        scenarios = (
            ["central", "low", "high"] if LINE_RANGES[line["slug"]] else ["central"]
        )
        for scenario in scenarios:
            scores.append(
                ExternalScore(
                    source=SOURCE,
                    source_model="Fiscal Lab: " + "; ".join(row["models"]),
                    source_column=(
                        f"{WINDOW} total, {scenario} case: {line[scenario]} ($bn): "
                        f"{named}"
                    ),
                    publication=_line_publication(
                        row, line, scenario, pe, payload, source
                    ),
                    metric=Metric.PRIMARY_DEFICIT_CHANGE,
                    unit_concept=UnitConcept.USD,
                    period=PERIOD_END,
                    time_basis=TimeBasis.FISCAL_YEAR,
                    value=_usd(line[scenario]),
                    value_kind="usd",
                    conditions={
                        **_conditions(),
                        "window_kind": "total",
                        "scenario": scenario,
                        "provision": provision,
                    },
                    reform=_reform(row),
                    calibration_relationship=CalibrationRelationship.HELD_OUT,
                    period_start=PERIOD_START,
                    period_end=PERIOD_END,
                )
            )
    if len(scores) != N_LINE_CLAIMS:
        raise ValueError(
            f"Fiscal Lab census: {len(scores)} line claims, not {N_LINE_CLAIMS}"
        )
    return finish(scores, REGISTRY_MARK)


def line_run_id(pe_lines: dict) -> str:
    return LINE_RUN_PREFIX + pe_lines["commit"][:12]


def line_rows(
    db: ScorecardDB, scores: list[ExternalScore], pe_lines: dict
) -> list[tuple]:
    """One PolicyEngine result per line claim: the comparison's FY2027-2036
    sum for its line, the same figure on each of H.R. 4849's three cases."""
    baseline = {
        r["claim_id"]: r["baseline_key"]
        for r in db.conn.execute(
            "SELECT claim_id, baseline_key FROM external_scores "
            "WHERE json_extract(publication, '$.registry') = ?",
            (REGISTRY_MARK,),
        )
    }
    by_line = {(p["slug"], tuple(p["fiscal_lab_lines"])): p for p in pe_lines["lines"]}
    runs = pe_lines["runs"]
    commit = pe_lines["commit"]
    rows = []
    for score in scores:
        slug = score.publication["url"].rsplit("#", 1)[1]
        pe = by_line[(slug, tuple(score.publication["fiscal_lab_lines"]))]
        variables = pe["policyengine_variables"]
        annotations = [
            pe["annotation"],
            (
                f"PolicyEngine/fiscal-lab-comparison at {commit[:8]}, "
                f"{pe_lines['table']['path']}: the FY2027-2036 sum of its yearly "
                f"change in {' + '.join(variables)}, reform minus baseline, where "
                f"{_FY_RULES[pe['fiscal_year_rule']]}. policyengine "
                f"{runs['policyengine']} with policyengine-us "
                f"{runs['policyengine-us']} and policyengine-core "
                f"{runs['policyengine-core']} on {runs['data_build']}; every "
                f"simulation ran at {runs['commit'][:7]}."
            ),
        ]
        if len(pe["fiscal_lab_lines"]) > 1:
            annotations.append(
                f"Fiscal Lab's side adds the {len(pe['fiscal_lab_lines'])} "
                "score-table lines the comparison matches to this one."
            )
        if LINE_RANGES[slug]:
            annotations.append(
                "PolicyEngine has one run; it stands beside each of Fiscal "
                "Lab's low, central and high cases."
            )
        rows.append(
            ScorecardDB.result_row(
                PEResult(
                    claim_id=score.claim_id(),
                    computed_value=float(Decimal(pe["total_bn"]) * 1_000_000_000),
                    status=LINE_STATUS[pe["same_input"]],
                    engine_version=runs["policyengine-us"],
                    data_bundle=runs["data_build"],
                    pe_construction=(
                        f"fiscal-lab-comparison:{pe['simulation']}:"
                        f"{'+'.join(variables)}:reform_minus_baseline:"
                        f"fy_rule_{pe['fiscal_year_rule']}:{WINDOW}"
                    ),
                    run_id=line_run_id(pe_lines),
                    computed_at=pe_lines["committed_at"],
                    annotations=annotations,
                    baseline_key=baseline[score.claim_id()],
                    policyengine_variables=list(variables),
                )
            )
        )
    return rows


def gap_rows(db: ScorecardDB, scores: list[ExternalScore], status: dict) -> list[tuple]:
    """One valueless pe_gap result per claim on a bill whose score the
    household model cannot carry (none or only a minority of it);
    not_computed bills get none."""
    baseline = {
        r["claim_id"]: r["baseline_key"]
        for r in db.conn.execute(
            "SELECT claim_id, baseline_key FROM external_scores "
            "WHERE json_extract(publication, '$.registry') = ?",
            (REGISTRY_MARK,),
        )
    }
    rows = []
    for score in scores:
        slug = score.publication["url"].rsplit("#", 1)[1]
        entry = status["bills"][slug]
        if entry["status"] != "pe_gap":
            continue
        rows.append(
            ScorecardDB.result_row(
                PEResult(
                    claim_id=score.claim_id(),
                    computed_value=None,
                    status=ComparisonStatus.PE_GAP,
                    engine_version=ENGINE_PIN,
                    data_bundle=NO_RUN_BUNDLE,
                    pe_construction=f"pe_gap:{entry['gap_class']}:{slug}",
                    run_id=STATUS_RUN_ID,
                    computed_at=STATUS_COMPUTED_AT,
                    annotations=[
                        entry["reason"],
                        (
                            "no run executed: the status is judged against the "
                            f"policyengine-us {ENGINE_PIN} source"
                        ),
                    ],
                    baseline_key=baseline[score.claim_id()],
                    policyengine_variables=[],
                )
            )
        )
    return rows


_PROTECTED_STAGES = {"diagnosing", "published", "regressed"}


def _refuse_ties(db: ScorecardDB) -> None:
    """Fail when two results on one of this registry's claims share a
    computed_at. The feed and the lane would then order them by insert id,
    and a rerun reinserts this module's rows with new ids, so which row
    shows would flip. build_db refuses the same ties across all claims;
    this check makes a standalone rerun refuse them too, inside the
    transaction, so nothing is written."""
    tie = db.conn.execute(
        "SELECT r.claim_id, r.computed_at FROM pe_results r "
        "JOIN external_scores s ON s.claim_id = r.claim_id "
        "WHERE json_extract(s.publication, '$.registry') = ? "
        "GROUP BY r.claim_id, r.computed_at HAVING COUNT(*) > 1 "
        "ORDER BY r.claim_id LIMIT 1",
        (REGISTRY_MARK,),
    ).fetchone()
    if tie is not None:
        raise ValueError(
            f"Fiscal Lab claim {tie['claim_id']} has two results at "
            f"{tie['computed_at']}; the feed would order them by insert id. "
            "Date one of them apart from the other."
        )


def _write_lane(db: ScorecardDB, status: dict, n_claims: int) -> tuple[str, int]:
    """Set the lane from each claim's latest result, ordered as the feed
    orders them (computed_at, then id), with the NZ Treasury ingest's stage
    rules: a later stage (diagnosing, published, regressed) is never rolled
    back, and losing every computed claim after computed is a regression. A
    claim counts as computed when its latest result carries a PolicyEngine
    value, the rule the populations feed and the app use for "with a
    PolicyEngine value". This module's own pe_gap rows carry none, and
    neither does a valueless gap or mismatch from another run, so where one
    is the latest row the lane does not count that claim."""
    state = db.conn.execute(
        "SELECT COUNT(*) AS n, MAX(substr(r.computed_at, 1, 10)) AS latest "
        "FROM external_scores s JOIN pe_results r ON r.id = ("
        "SELECT id FROM pe_results WHERE claim_id = s.claim_id "
        "ORDER BY computed_at DESC, id DESC LIMIT 1) "
        "WHERE json_extract(s.publication, '$.registry') = ? "
        "AND r.computed_value IS NOT NULL",
        (REGISTRY_MARK,),
    ).fetchone()
    computed = state["n"]
    gaps = sum(1 for e in status["bills"].values() if e["status"] == "pe_gap")
    base = (
        f"{n_claims} claims on {N_BILLS} bills ({WINDOW} totals, "
        f"{N_RANGES} with low-high ranges, each bill's central case by "
        f"fiscal year, and {N_LINE_CLAIMS} score-table line claims on "
        "H.R. 4849 and H.R. 1428)"
    )
    outside = f"{gaps} mostly or wholly outside the household model (pe_gap)"
    current = db.conn.execute(
        "SELECT stage FROM lanes WHERE lane = ?", (LANE_ID,)
    ).fetchone()
    if current is not None and current["stage"] in _PROTECTED_STAGES:
        return current["stage"], computed
    if computed:
        detail = (
            f"{computed} of {n_claims} claims computed — {base}; "
            f"{N_BILLS - gaps} bills classed not_computed, {outside}"
        )
        db.conn.execute(
            LANE_SQL, (LANE_ID, "computed", detail, state["latest"] or UPDATED)
        )
        return "computed", computed
    if current is not None and current["stage"] == "computed":
        detail = (
            f"0 of {n_claims} claims retain a PolicyEngine value — {base}; {outside}"
        )
        db.conn.execute(LANE_SQL, (LANE_ID, "regressed", detail, UPDATED))
        return "regressed", computed
    detail = f"{base}; none computed: {N_BILLS - gaps} bills not computed, {outside}"
    db.conn.execute(LANE_SQL, (LANE_ID, "ingested", detail, UPDATED))
    return "ingested", computed


def _check_run_id() -> None:
    """The rerun delete finds the classifier's rows by STATUS_RUN_GLOB, so
    this run's id must take that shape and carry the stamp's date, or a
    rerun would leave its own earlier rows behind."""
    if STATUS_RUN_ID != STATUS_RUN_PREFIX + STATUS_COMPUTED_AT[:10] or not (
        fnmatch.fnmatchcase(STATUS_RUN_ID, STATUS_RUN_GLOB)
    ):
        raise ValueError(
            f"Fiscal Lab status run id {STATUS_RUN_ID!r} is not "
            f"{STATUS_RUN_PREFIX}<the stamp's ISO date>"
        )


def _check_line_run_id(pe_lines: dict) -> None:
    """The rerun delete finds the comparison's rows by LINE_RUN_GLOB, so the
    run id must take that shape, or a rerun would leave them behind."""
    if not fnmatch.fnmatchcase(line_run_id(pe_lines), LINE_RUN_GLOB):
        raise ValueError(
            f"Fiscal Lab line run id {line_run_id(pe_lines)!r} is not "
            f"{LINE_RUN_PREFIX}<12 hex digits>"
        )


# Rows per IN list: under SQLite's oldest default bound of 999 variables,
# with room for the other parameters of the statement.
_CHUNK = 500


def _chunks(ids: list[str]) -> list[list[str]]:
    return [ids[i : i + _CHUNK] for i in range(0, len(ids), _CHUNK)]


def ingest(db_path: Path) -> dict:
    """Validate, replace this registry, then mirror the lane.

    Claims that left the census go with their results and diagnoses. On
    retained bill claims, only this module's own pe_gap rows are replaced:
    valueless pe_gap rows under NO_RUN_BUNDLE from any classifier run
    (STATUS_RUN_GLOB, the prefix and an ISO date), so a reclassification
    under a new date leaves no stale gap, while a counterpart attached later
    by another step survives a rerun whatever its run id. The feed shows a
    claim's latest row by (computed_at, id), so a counterpart replaces the
    pe_gap status only when dated after STATUS_COMPUTED_AT; one dated on the
    stamp itself would be ordered by insert id alone, which a rerun changes,
    so the ingest refuses it.

    On retained line claims, rows matching LINE_RUN_GLOB and the comparison's
    construction prefix are replaced by pe_lines.json's, so a later pinned
    commit leaves none of an earlier one's behind.

    The write lock is taken before the registry is read, so two overlapping
    ingests run one after the other instead of both reading an empty
    registry and each writing every gap row."""
    _check_run_id()
    source = load_source()
    payload = load_extract(source=source)
    status = load_pe_status({r["slug"] for r in payload["bills"]})
    pe_lines = load_pe_lines(payload["lines"])
    _check_line_run_id(pe_lines)
    bill_scores = stage_scores(payload, status, source)
    lines = stage_lines(payload, pe_lines, source)
    scores = finish(bill_scores + lines, REGISTRY_MARK)
    new_ids = {s.claim_id() for s in scores}
    line_ids = {s.claim_id() for s in lines}
    db = ScorecardDB(db_path)
    try:
        with db.conn:
            db.conn.execute("BEGIN IMMEDIATE")
            old = {
                r[0]
                for r in db.conn.execute(
                    "SELECT claim_id FROM external_scores "
                    "WHERE json_extract(publication, '$.registry') = ?",
                    (REGISTRY_MARK,),
                )
            }
            for stale in _chunks(sorted(old - new_ids)):
                marks = ",".join("?" for _ in stale)
                for table in ("diagnoses", "pe_results", "external_scores"):
                    db.conn.execute(
                        f"DELETE FROM {table} WHERE claim_id IN ({marks})", stale
                    )
            for kept in _chunks(sorted((old & new_ids) - line_ids)):
                marks = ",".join("?" for _ in kept)
                db.conn.execute(
                    "DELETE FROM pe_results WHERE run_id GLOB ? AND status = ? "
                    "AND computed_value IS NULL AND data_bundle = ? "
                    f"AND claim_id IN ({marks})",
                    [
                        STATUS_RUN_GLOB,
                        ComparisonStatus.PE_GAP.value,
                        NO_RUN_BUNDLE,
                        *kept,
                    ],
                )
            for kept in _chunks(sorted(old & line_ids)):
                marks = ",".join("?" for _ in kept)
                db.conn.execute(
                    "DELETE FROM pe_results WHERE run_id GLOB ? "
                    "AND pe_construction GLOB 'fiscal-lab-comparison:*' "
                    f"AND claim_id IN ({marks})",
                    [LINE_RUN_GLOB, *kept],
                )
            db.conn.executemany(SCORES_SQL, [ScorecardDB.score_row(s) for s in scores])
            register_baselines_txn(db)
            results = gap_rows(db, bill_scores, status)
            db.conn.executemany(RESULTS_SQL, results)
            counterparts = line_rows(db, lines, pe_lines)
            db.conn.executemany(RESULTS_SQL, counterparts)
            _refuse_ties(db)
            lane_stage, computed_claims = _write_lane(db, status, len(scores))
        lanes_synced = sync_lane_feed(
            db,
            REPO / "data" / "lanes.json",
            UPDATED,
            lanes={
                LANE_ID: {
                    "source": "Fiscal Lab",
                    "area": "health bill scores (Healthcare Working Group memo)",
                    "mode": 2,
                    "country": "US",
                }
            },
        )
        coverage = db.coverage()
    finally:
        db.close()
    return {
        "claims": len(scores),
        "pe_gap_results": len(results),
        "line_results": len(counterparts),
        "computed_claims": computed_claims,
        "lane": LANE_ID,
        "lane_stage": lane_stage,
        "lanes_synced": lanes_synced,
        "coverage": coverage,
    }


if __name__ == "__main__":
    import sys

    output = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(output), indent=1))
