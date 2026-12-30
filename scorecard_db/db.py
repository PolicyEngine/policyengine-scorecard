"""SQLite storage for the Scorecard database.

One file (`scorecard.db`), five tables:

- external_scores — the claims (Microcosm-targets shape; see models.py)
- pe_results     — PolicyEngine computations, full history per claim
- baselines      — registry of baseline worlds (issue #13): every claim and
                   every PE run carries a baseline_key FK; the comparisons
                   view exposes both sides and refuses to render plain
                   agreement across different baselines
- diagnoses      — adjudications of material divergences (descriptive
                   register, issue #9: pe_gap / external_issue require a
                   citable known issue in action_link)
- lanes          — live mission-control status per (source × area) lane

`comparisons` is a VIEW joining each claim to its latest PE result (a
result on a local-area dataset first, then the newest data bundle; within
it the canonical platform grid). Common
conditions (geography, program) are extracted into indexed columns; the full
conditions mapping stays canonical JSON queryable via json_extract.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from pathlib import Path

from .models import (
    CURRENT_LAW_DESCRIPTOR,
    GATED_DIAGNOSIS_CLASSES,
    DiagnosisClass,
    ExternalScore,
    PEResult,
)
from .models import baseline_key as _baseline_key

# The null world's key, injected into the view SQL so the guard works on
# fresh files before the registry is seeded.
CURRENT_LAW_KEY = _baseline_key(CURRENT_LAW_DESCRIPTOR)

# pe_results.dataset of a result scored on a US ACS local-area release:
# the dataset policyengine.py runs a state region on. NULL means the
# release's national dataset. ingest_reform_validation sets it for the
# releases listed in COUNTRIES["US"]["local_area_releases"] (never by
# name), admits only State reform rows from them, and refuses a local-area
# result that a newer national release has overtaken. A claim's latest
# result is then its newest local-area one whenever it has one.
LOCAL_AREA_DATASET = "acs_local"


DDL = """
CREATE TABLE IF NOT EXISTS external_scores (
    claim_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    source_model TEXT,
    ledger_fact TEXT,
    source_column TEXT,
    publication TEXT NOT NULL DEFAULT '{}',
    reform_key TEXT NOT NULL,
    reform_json TEXT NOT NULL,
    metric TEXT NOT NULL,
    unit_concept TEXT NOT NULL,
    period INTEGER NOT NULL,
    time_basis TEXT NOT NULL,
    conditions TEXT NOT NULL DEFAULT '{}',
    geography TEXT,
    program TEXT,
    value REAL,
    value_kind TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ok','suppressed')),
    calibration_relationship TEXT NOT NULL CHECK (
        calibration_relationship IN
        ('consumed_as_target','seed_source','held_out')
    ),
    period_start INTEGER,
    period_end INTEGER,
    baseline_key TEXT REFERENCES baselines(baseline_key) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS idx_scores_source ON external_scores(source);
CREATE INDEX IF NOT EXISTS idx_scores_geo ON external_scores(geography);
CREATE INDEX IF NOT EXISTS idx_scores_prog ON external_scores(program);
CREATE INDEX IF NOT EXISTS idx_scores_reform ON external_scores(reform_key);

CREATE TABLE IF NOT EXISTS pe_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id TEXT NOT NULL REFERENCES external_scores(claim_id),
    computed_value REAL,
    status TEXT NOT NULL CHECK (status IN (
        'comparable','constructed','concept_mismatch','pe_gap','not_computed'
    )),
    engine_version TEXT NOT NULL,
    data_bundle TEXT NOT NULL,
    pe_construction TEXT NOT NULL DEFAULT '',
    run_id TEXT NOT NULL DEFAULT '',
    computed_at TEXT NOT NULL DEFAULT '',
    annotations TEXT NOT NULL DEFAULT '[]',
    baseline_key TEXT REFERENCES baselines(baseline_key) DEFERRABLE INITIALLY DEFERRED,
    policyengine_variables TEXT NOT NULL DEFAULT '[]',
    dataset TEXT
);
CREATE INDEX IF NOT EXISTS idx_results_claim ON pe_results(claim_id);

CREATE TABLE IF NOT EXISTS baselines (
    baseline_key TEXT PRIMARY KEY,
    label TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    framework TEXT NOT NULL DEFAULT '',
    spec_json TEXT,
    provenance TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS diagnoses (
    claim_id TEXT PRIMARY KEY REFERENCES external_scores(claim_id),
    diagnosis_class TEXT NOT NULL CHECK (diagnosis_class IN (
        'pe_gap','external_issue','concept_mismatch',
        'methodological_difference','vintage','undiagnosed'
    )),
    rationale TEXT NOT NULL DEFAULT '',
    action_link TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS pe_exhibits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exhibit TEXT NOT NULL,
    reform_key TEXT NOT NULL,
    reform_json TEXT NOT NULL,
    metric TEXT NOT NULL,
    unit_concept TEXT NOT NULL,
    period INTEGER NOT NULL,
    time_basis TEXT NOT NULL,
    conditions TEXT NOT NULL DEFAULT '{}',
    geography TEXT,
    program TEXT,
    value REAL NOT NULL,
    baseline_value REAL,
    delta REAL,
    engine_version TEXT NOT NULL,
    data_bundle TEXT NOT NULL,
    run_id TEXT NOT NULL DEFAULT '',
    computed_at TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    baseline_key TEXT REFERENCES baselines(baseline_key) DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS idx_exhibits_kind ON pe_exhibits(exhibit);

CREATE TABLE IF NOT EXISTS lanes (
    lane TEXT PRIMARY KEY,
    stage TEXT NOT NULL CHECK (stage IN (
        'registered','cataloged','ingested','computed','diagnosing',
        'published','regressed'
    )),
    detail TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

"""

# Construction is free text for some older results. Check the JSON shape
# before reading the comparables ingest's explicit comparison flag.
_SIDE_BY_SIDE = """CASE
        WHEN json_valid(s.publication) AND json_valid(r.pe_construction)
        THEN json_extract(s.publication, '$.registry') = 'analysis_comparables'
             AND json_type(r.pe_construction, '$.compared') = 'false'
    END"""


def historical_pin_sql(alias: str) -> str:
    """Return the canonical recipe for a superseded pin, null otherwise."""
    return f"""CASE
        WHEN {alias}.run_id LIKE 'analysis:%' AND json_valid({alias}.pe_construction)
        THEN CASE WHEN json_type({alias}.pe_construction, '$.superseded_on') IS 'text'
                  THEN {alias}.pe_construction END
    END"""


# Correlated with external_scores s in both the view and populations export.
# Prefer ACS local-area results, then the bundle of the newest eligible result
# that is not a superseded pin: a national rerun must not promote an older
# local bundle, and a superseded pin never picks the bundle, whatever its
# timestamp. Within that bundle the canonical Urban grid (data/comparison.json)
# beats overlapping campaign runs, then current pins beat superseded ones.
LATEST_RESULT_ID_SQL = f"""(
    SELECT p.id FROM pe_results p
    WHERE p.claim_id = s.claim_id
    ORDER BY
        (p.dataset IS '{LOCAL_AREA_DATASET}') DESC,
        p.data_bundle = (
            SELECT q.data_bundle FROM pe_results q
            WHERE q.claim_id = p.claim_id
              AND (q.dataset IS '{LOCAL_AREA_DATASET}')
                  = (p.dataset IS '{LOCAL_AREA_DATASET}')
            ORDER BY ({historical_pin_sql("q")}) IS NOT NULL,
                     q.computed_at DESC, q.id DESC
            LIMIT 1
        ) DESC,
        p.run_id LIKE 'platform-grid-%' DESC,
        ({historical_pin_sql("p")}) IS NOT NULL,
        p.computed_at DESC,
        p.id DESC
    LIMIT 1
)"""


# Everything below is (re)created after _migrate so it may reference
# columns added by migration (baseline_key on pre-#13 files); DROP+CREATE
# keeps the view definition current on old files.
VIEW_DDL = f"""
CREATE INDEX IF NOT EXISTS idx_scores_baseline
    ON external_scores(baseline_key);
DROP VIEW IF EXISTS comparisons;
CREATE VIEW comparisons AS
SELECT
    s.*,
    r.computed_value AS pe_value,
    r.status AS pe_status,
    r.engine_version,
    r.data_bundle,
    r.pe_construction,
    r.policyengine_variables,
    r.computed_at,
    r.baseline_key AS pe_baseline_key,
    bc.label AS claim_baseline_label,
    bp.label AS pe_baseline_label,
    -- Issue #13 guard: a result computed against a different baseline
    -- world than the claim's can never render as plain agreement — it is
    -- at best a documented construction. (A registry-equivalence table
    -- can relax specific pairs later; none exist yet.)
    CASE
        WHEN r.status = 'comparable'
             AND r.baseline_key IS NOT NULL
             AND s.baseline_key IS NOT NULL
             AND r.baseline_key != s.baseline_key
        THEN 'constructed'
        -- Legacy result with no recorded executed baseline meeting a
        -- claim scored against a non-current-law world: agreement is
        -- unverifiable, never plain.
        WHEN r.status = 'comparable'
             AND r.baseline_key IS NULL
             AND s.baseline_key IS NOT NULL
             AND s.baseline_key != '__CURRENT_LAW_KEY__'
        THEN 'baseline_unvalidated'
        ELSE r.status
    END AS pe_status_effective,
    CASE WHEN {_SIDE_BY_SIDE} THEN NULL ELSE r.computed_value - s.value END AS delta,
    CASE
        WHEN {_SIDE_BY_SIDE} THEN NULL
        WHEN s.value != 0 THEN r.computed_value / s.value
    END AS ratio,
    d.diagnosis_class,
    d.rationale AS diagnosis_rationale,
    d.action_link
FROM external_scores s
LEFT JOIN pe_results r ON r.id = {LATEST_RESULT_ID_SQL}
LEFT JOIN diagnoses d ON d.claim_id = s.claim_id
LEFT JOIN baselines bc ON bc.baseline_key = s.baseline_key
LEFT JOIN baselines bp ON bp.baseline_key = r.baseline_key;
"""


SCORES_SQL = (
    "INSERT INTO external_scores"
    " (claim_id, source, source_model, ledger_fact,"
    " source_column, publication, reform_key, reform_json,"
    " metric, unit_concept, period, time_basis, conditions,"
    " geography, program, value, value_kind, status,"
    " calibration_relationship, period_start, period_end, baseline_key)"
    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
    " ON CONFLICT(claim_id) DO UPDATE SET"
    " source=excluded.source, source_model=excluded.source_model,"
    " ledger_fact=excluded.ledger_fact, source_column=excluded.source_column,"
    " publication=excluded.publication, reform_key=excluded.reform_key,"
    " reform_json=excluded.reform_json, metric=excluded.metric,"
    " unit_concept=excluded.unit_concept, period=excluded.period,"
    " time_basis=excluded.time_basis, conditions=excluded.conditions,"
    " geography=excluded.geography, program=excluded.program,"
    " value=excluded.value, value_kind=excluded.value_kind,"
    " status=excluded.status,"
    " calibration_relationship=excluded.calibration_relationship,"
    " period_start=excluded.period_start, period_end=excluded.period_end,"
    " baseline_key=excluded.baseline_key"
)
RESULTS_SQL = (
    "INSERT INTO pe_results (claim_id, computed_value, status,"
    " engine_version, data_bundle, pe_construction, run_id,"
    " computed_at, annotations, baseline_key, policyengine_variables,"
    " dataset)"
    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)"
)
EXHIBITS_SQL = (
    "INSERT INTO pe_exhibits (exhibit, reform_key, reform_json,"
    " metric, unit_concept, period, time_basis, conditions,"
    " geography, program, value, baseline_value, delta,"
    " engine_version, data_bundle, run_id, computed_at, note,"
    " baseline_key)"
    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)
LANE_SQL = (
    "INSERT INTO lanes (lane, stage, detail, updated_at)"
    " VALUES (?,?,?,?) ON CONFLICT(lane) DO UPDATE SET"
    " stage=excluded.stage, detail=excluded.detail,"
    " updated_at=excluded.updated_at"
)
DIAGNOSES_SQL = (
    "INSERT INTO diagnoses VALUES (?,?,?,?) ON CONFLICT(claim_id)"
    " DO UPDATE SET diagnosis_class=excluded.diagnosis_class,"
    " rationale=excluded.rationale,"
    " action_link=excluded.action_link"
)
BASELINE_SQL = (
    "INSERT INTO baselines VALUES (?,?,?,?,?,?)"
    " ON CONFLICT(baseline_key) DO UPDATE SET"
    " label=excluded.label, description=excluded.description,"
    " framework=excluded.framework, spec_json=excluded.spec_json,"
    " provenance=excluded.provenance"
)


def _legacy_claim_baseline_key(row) -> str:
    """Exact projection of a legacy claim's baseline world from its own
    reform_json. Absent baseline (missing key or JSON null) IS the null
    current_law world by the registry convention; any other shape —
    non-dict reform_json, falsy-but-present baseline ({} / [] / false),
    non-string policy — fails loudly rather than silently keying current
    law."""
    parsed = json.loads(row["reform_json"])
    if not isinstance(parsed, dict):
        raise ValueError(  # noqa: TRY004 - Malformed data in a stored JSON string.
            f"{row['claim_id']}: reform_json is not an object: {row['reform_json']!r}"
        )
    descriptor = parsed.get("baseline", None)
    if descriptor is None:
        return CURRENT_LAW_KEY
    return _baseline_key(descriptor)


class ScorecardDB:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(DDL)
        self._migrate()
        self._ensure_view()

    def _ensure_view(self):
        """(Re)create the comparisons view ONLY when its stored
        definition differs from the code's. The old unconditional
        DROP+CREATE wrote a schema change on EVERY open, so a process
        that merely READ the committed DB (tests, exporters) bumped its
        header counters and left the binary dirty — the recurring
        "harmless header churn" the #48/#52 gates kept flagging."""
        ddl = VIEW_DDL.replace("__CURRENT_LAW_KEY__", CURRENT_LAW_KEY)
        index_sql, create = ddl.split("DROP VIEW IF EXISTS comparisons;", 1)
        self.conn.executescript(index_sql)  # IF NOT EXISTS — no-op when present
        expected = create.strip().removesuffix(";")
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")
            stored = self.conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='view' AND name='comparisons'"
            ).fetchone()
            if stored is None or stored["sql"] != expected:
                self.conn.execute("DROP VIEW IF EXISTS comparisons")
                self.conn.execute(create)

    def _migrate(self):
        """Bring a pre-existing file up to the current schema.

        CREATE TABLE IF NOT EXISTS leaves old files untouched, so columns
        added later (period_start/period_end 2026-08-02, baseline_key
        2026-08-02 #13) are ALTERed in, and the diagnoses CHECK is
        rebuilt when it predates methodological_difference (issue #9).
        The comparisons view is dropped and recreated after migration so
        its definition always matches the code.
        """

        def cols(table):
            return {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}

        with self.conn:
            score_cols = cols("external_scores")
            for col, typ in (
                ("period_start", "INTEGER"),
                ("period_end", "INTEGER"),
            ):
                if col not in score_cols:
                    self.conn.execute(
                        f"ALTER TABLE external_scores ADD COLUMN {col} {typ}"
                    )
            if "policyengine_variables" not in cols("pe_results"):
                self.conn.execute(
                    "ALTER TABLE pe_results ADD COLUMN policyengine_variables"
                    " TEXT NOT NULL DEFAULT '[]'"
                )
            if "dataset" not in cols("pe_results"):
                self.conn.execute("ALTER TABLE pe_results ADD COLUMN dataset TEXT")
            diag_sql = self.conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='diagnoses'"
            ).fetchone()
            if diag_sql and "methodological_difference" not in diag_sql["sql"]:
                self.conn.executescript(
                    """
                    ALTER TABLE diagnoses RENAME TO diagnoses_old;
                    CREATE TABLE diagnoses (
                        claim_id TEXT PRIMARY KEY
                            REFERENCES external_scores(claim_id),
                        diagnosis_class TEXT NOT NULL CHECK (
                            diagnosis_class IN (
                                'pe_gap','external_issue','concept_mismatch',
                                'methodological_difference','vintage',
                                'undiagnosed'
                            )
                        ),
                        rationale TEXT NOT NULL DEFAULT '',
                        action_link TEXT NOT NULL DEFAULT ''
                    );
                    INSERT INTO diagnoses SELECT * FROM diagnoses_old;
                    DROP TABLE diagnoses_old;
                    """
                )
            # Old diagnosis files can predate their claims. Preserve them
            # before enabling enforcement for baseline migration and writes.
            self.conn.execute("PRAGMA foreign_keys = ON")
            # SQLite cannot add a constraint to an existing column. Copy
            # just the keys, preserving row IDs and the rest of each table.
            self.conn.execute("BEGIN IMMEDIATE")
            seed = not self.conn.execute("SELECT 1 FROM baselines LIMIT 1").fetchone()
            for table in ("external_scores", "pe_results", "pe_exhibits"):
                refs = self.conn.execute(f"PRAGMA foreign_key_list({table})")
                if any(r["from"] == "baseline_key" for r in refs):
                    continue
                seed = True
                existing = "baseline_key" in cols(table)
                if existing:
                    self.conn.execute("DROP VIEW IF EXISTS comparisons")
                    self.conn.execute("DROP INDEX IF EXISTS idx_scores_baseline")
                    self.conn.execute(
                        f"ALTER TABLE {table} RENAME COLUMN baseline_key TO old_key"
                    )
                self.conn.execute(
                    f"ALTER TABLE {table} ADD COLUMN baseline_key TEXT"
                    " REFERENCES baselines(baseline_key) DEFERRABLE INITIALLY DEFERRED"
                )
                if existing:
                    self.conn.execute(f"UPDATE {table} SET baseline_key = old_key")
                    self.conn.execute(f"ALTER TABLE {table} DROP COLUMN old_key")
            if seed:
                from .baselines import baseline_rows

                # Leave an existing registry's provenance intact on open.
                self.conn.executemany(
                    "INSERT INTO baselines VALUES (?,?,?,?,?,?)"
                    " ON CONFLICT(baseline_key) DO NOTHING",
                    baseline_rows(),
                )
            # Backfill legacy claims' baseline_key by exact projection
            # from the descriptor each row already carries in reform_json
            # — never an inference (a claim without a baseline descriptor
            # IS the null current_law world by the registry convention).
            # Legacy pe_results stay NULL: the baseline a run actually
            # executed is provenance we don't have; the comparisons view
            # downgrades those to 'baseline_unvalidated' wherever the
            # claim's world is not current law.
            legacy = self.conn.execute(
                "SELECT claim_id, reform_json FROM external_scores"
                " WHERE baseline_key IS NULL"
            ).fetchall()
            if legacy:
                self.conn.executemany(
                    "UPDATE external_scores SET baseline_key = ? WHERE claim_id = ?",
                    [(_legacy_claim_baseline_key(r), r["claim_id"]) for r in legacy],
                )

    def close(self):
        self.conn.close()

    # -- writes ---------------------------------------------------------
    # Row preparers are exposed so ingests that need several writes in ONE
    # transaction can executemany(SCORES_SQL / RESULTS_SQL, ...) inside a
    # single `with db.conn:` block; the convenience methods below commit
    # per call.
    @staticmethod
    def score_row(s: ExternalScore) -> tuple:
        return (
            s.claim_id(),
            s.source,
            s.source_model,
            s.ledger_fact,
            s.source_column,
            json.dumps(s.publication, sort_keys=True),
            s.reform.key(),
            s.reform.to_json(),
            s.metric.value,
            s.unit_concept.value,
            s.period,
            s.time_basis.value,
            json.dumps(s.conditions, sort_keys=True),
            s.conditions.get("geography"),
            s.conditions.get("program"),
            s.value,
            s.value_kind,
            s.status,
            s.calibration_relationship.value,
            s.period_start,
            s.period_end,
            s.reform.baseline_key(),
        )

    @staticmethod
    def result_row(r: PEResult) -> tuple:
        return (
            r.claim_id,
            r.computed_value,
            r.status.value,
            r.engine_version,
            r.data_bundle,
            r.pe_construction,
            r.run_id,
            r.computed_at,
            json.dumps(r.annotations),
            r.baseline_key,
            json.dumps(list(r.policyengine_variables)),
            r.dataset,
        )

    def upsert_scores(self, scores: Iterable[ExternalScore]) -> int:
        rows = [self.score_row(s) for s in scores]
        with self.conn:
            self.conn.executemany(SCORES_SQL, rows)
        return len(rows)

    def add_results(self, results: Iterable[PEResult]) -> int:
        rows = [self.result_row(r) for r in results]
        with self.conn:
            self.conn.executemany(RESULTS_SQL, rows)
        return len(rows)

    @staticmethod
    def exhibit_row(r: dict) -> tuple:
        return (
            r["exhibit"],
            r["reform_key"],
            r["reform_json"],
            r["metric"],
            r["unit_concept"],
            r["period"],
            r["time_basis"],
            json.dumps(r.get("conditions", {}), sort_keys=True),
            r.get("geography"),
            r.get("program"),
            r["value"],
            r.get("baseline_value"),
            r.get("delta"),
            r["engine_version"],
            r["data_bundle"],
            r.get("run_id", ""),
            r.get("computed_at", ""),
            r.get("note", ""),
            r.get("baseline_key"),
        )

    def add_exhibits(self, rows: Iterable[dict]) -> int:
        """PE-only exhibits: computations with no external claim to attach
        to (e.g. per-program take-up poverty attribution)."""
        prepared = [self.exhibit_row(r) for r in rows]
        with self.conn:
            self.conn.executemany(EXHIBITS_SQL, prepared)
        return len(prepared)

    def exhibits(self, exhibit: str) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM pe_exhibits WHERE exhibit = ?", (exhibit,)
        ).fetchall()

    def valued_claims(
        self, claim_ids: Iterable[str], runs: set[str] | None = None
    ) -> dict[str, str]:
        """Map claims to bundles when their newest result has a value.

        Check run membership after ranking so history cannot mask a newer gap.
        """
        rows = self.conn.execute(
            "SELECT r.claim_id, r.data_bundle, r.run_id FROM external_scores s"
            " JOIN pe_results r ON r.id = ("
            " SELECT id FROM pe_results WHERE claim_id = s.claim_id"
            " ORDER BY computed_at DESC, id DESC LIMIT 1)"
            " WHERE s.claim_id IN (SELECT value FROM json_each(?))"
            " AND r.computed_value IS NOT NULL",
            (json.dumps(list(claim_ids)),),
        )
        return {
            row["claim_id"]: row["data_bundle"]
            for row in rows
            if runs is None or row["run_id"] in runs
        }

    def set_lane(self, lane: str, stage: str, detail: str = "", at: str = ""):
        with self.conn:
            self.conn.execute(LANE_SQL, (lane, stage, detail, at))

    def register_baseline(
        self,
        baseline_key: str,
        label: str,
        description: str = "",
        framework: str = "",
        spec_json: str | None = None,
        provenance: str = "",
    ):
        with self.conn:
            self.conn.execute(
                BASELINE_SQL,
                (baseline_key, label, description, framework, spec_json, provenance),
            )

    def unregistered_baselines(self) -> list[str]:
        """baseline_keys referenced by claims or results but missing from
        the registry — runners fail loudly on these so every baseline
        world is deliberately described (issue #13)."""
        return [
            r["baseline_key"]
            for r in self.conn.execute(
                "SELECT DISTINCT baseline_key FROM ("
                "  SELECT baseline_key FROM external_scores"
                "  UNION SELECT baseline_key FROM pe_results"
                "  UNION SELECT baseline_key FROM pe_exhibits)"
                " WHERE baseline_key IS NOT NULL AND baseline_key NOT IN"
                "  (SELECT baseline_key FROM baselines)"
            )
        ]

    @staticmethod
    def diagnosis_row(
        claim_id: str,
        diagnosis_class: str,
        rationale: str = "",
        action_link: str = "",
    ) -> tuple:
        """Prepare a diagnoses row for DIAGNOSES_SQL, applying the
        descriptive-register gate (issue #9): the normative classes
        (pe_gap, external_issue) need a citable known issue in
        action_link; divergence alone never qualifies. Exposed like
        score_row / result_row so an ingest can write claims, results
        and diagnoses inside ONE `with db.conn:` block (diagnose() below
        commits per call, which would break a wholesale-replace
        transaction the way baselines.py documents)."""
        if DiagnosisClass(diagnosis_class) in GATED_DIAGNOSIS_CLASSES and (
            not action_link
        ):
            raise ValueError(
                f"{diagnosis_class} requires a citable known issue in "
                "action_link (descriptive register, issue #9)"
            )
        return (claim_id, diagnosis_class, rationale, action_link)

    def diagnose(
        self,
        claim_id: str,
        diagnosis_class: str,
        rationale: str = "",
        action_link: str = "",
    ):
        row = self.diagnosis_row(claim_id, diagnosis_class, rationale, action_link)
        with self.conn:
            self.conn.execute(DIAGNOSES_SQL, row)

    # -- reads ----------------------------------------------------------
    def comparisons(
        self,
        source: str | None = None,
        program: str | None = None,
        geography: str | None = None,
        held_out_only: bool = False,
        condition: tuple[str, str] | None = None,
    ) -> list[sqlite3.Row]:
        q = "SELECT * FROM comparisons WHERE 1=1"
        args: list = []
        for col, val in (
            ("source", source),
            ("program", program),
            ("geography", geography),
        ):
            if val is not None:
                q += f" AND {col} = ?"
                args.append(val)
        if held_out_only:
            q += " AND calibration_relationship = 'held_out'"
        if condition:
            q += " AND json_extract(conditions, ?) = ?"
            args += [f"$.{condition[0]}", condition[1]]
        return self.conn.execute(q, args).fetchall()

    def coverage(self) -> dict:
        row = self.conn.execute(
            "SELECT COUNT(*) AS claims,"
            " SUM(pe_value IS NOT NULL) AS computed,"
            " SUM(pe_value IS NOT NULL AND"
            "     calibration_relationship='held_out') AS held_out_computed"
            " FROM comparisons WHERE status='ok'"
        ).fetchone()
        return dict(row)
