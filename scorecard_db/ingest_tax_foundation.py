"""Ingest the Tax Foundation staged claims (2026-08-02 harvest).

Taxes and Growth model output: OBBBA canonical revenue tables (conv + dyn),
provision-level TCJA-permanence XLSX, universal-tariff options, and the
Tariff Tracker (July-2026 vintage). Revenue values staged verbatim in
billions -> normalized ×1e9 here; distribution tables in percent (PERCENT).

Reform worlds: the enacted OBBBA keys to the same statute world as PWBM's
signed-bill scores (obbba_enacted_pl119_21); the House-passed version keys
to JCX-26-25R's world (obbba_house_passed_20250522). Tariff-tracker rows
are one regime world decomposed by conditions["tariff_policy"].
Calendar-vs-fiscal year is UNSTATED on the OBBBA/TCJA revenue tables —
the per-row staged note rides publication["note"]; do not assume FY.

Beside the harvest, the December 2026 CTC-expansion piece ("Restoring the
2021 Child Tax Credit Expansion Could Cost Hundreds of Billions") stages
from sources/tax-foundation-ctc-expansion (data/externals/
tax-foundation-ctc-expansion.json, the adapter's rows in the harvest's own
schema): 66 conventional revenue claims (six options, 2027-2036 and the
total) and 36 distribution claims (2036), 21 of them printed as signed
bounds and staged suppressed. Each option is its own policy world; the US
campaign attaches PolicyEngine counterparts to all 102
(pipeline/campaign_us/tf_ctc_expansion.py).

The December 2026 childless-EITC piece ("Restoring the 2021 Earned Income
Tax Credit Expansion Could Cost $80 to $140 Billion") stages the same way
from sources/tax-foundation-arpa-eitc (data/externals/
tax-foundation-arpa-eitc.json): 22 conventional revenue claims (two
options, 2027-2036 and the total) and 12 distribution claims (2036), 8 of
them printed as "Less than +0.05%" and staged suppressed. Each option is its
own policy world; the US campaign attaches PolicyEngine counterparts to all
34 (pipeline/campaign_us/tf_arpa_eitc.py).
"""

from __future__ import annotations

import json
from pathlib import Path

from .db import ScorecardDB
from .harvest import (
    REPO,
    billions,
    finish,
    load_staged,
    merge_republications,
    parse_window,
    policy_ref,
    require_fields,
)
from .models import ExternalScore, Metric, TimeBasis, UnitConcept

TRUMP_TARIFFS = "trump_tariffs_2025_2026"

# reform_hint -> policy slug (all scored against current law). TF's
# OBBBA pages model the TAX provisions, so they key to the tax-title
# worlds JCT scores (obbba_enacted_title_vii = JCX-35-25's world,
# obbba_house_passed_tax_provisions = JCX-26-25R's world) — not the
# whole-bill worlds PWBM and Budget Lab score.
REFORMS = {
    "One Big Beautiful Bill Act (P.L. 119-21, enacted 2025-07-04)": "obbba_enacted_title_vii",
    "One Big Beautiful Bill Act (House-passed version, May 2025)": "obbba_house_passed_tax_provisions",
    "TCJA Permanence (making expiring TCJA provisions permanent)": "tcja_permanence",
    "Combined TCJA Permanence": "tcja_permanence",
    "TCJA Individual Permanence": "tcja_permanence_individual",
    "TCJA Estate Tax Permanence": "tcja_permanence_estate",
    "TCJA Business Permanence": "tcja_permanence_business",
    "10 percent universal tariff (US baseline, April 2025)": "universal_tariff_10pct",
    "15 percent universal tariff (US baseline, April 2025)": "universal_tariff_15pct",
    "20 percent universal tariff (US baseline, April 2025)": "universal_tariff_20pct",
    "2025-2026 Trump tariffs (All Tariffs)": TRUMP_TARIFFS,
}
# The December 2026 CTC-expansion options, keyed by Tax Foundation's own
# row labels (Tables 1-3). Each takes effect 2027-01-01 against current law.
# The two ARPA options are Tax Foundation's construction, not ARPA as
# enacted: children under 17 only and no advance payments, hence "under17".
CTC_EXPANSION_REFORMS = {
    "ARPA CTC: $3,000 per child ($3,600 under age 6), fully refundable, not "
    "indexed": "ctc_arpa_2027_under17_not_indexed",
    "ARPA CTC: $3,000 per child ($3,600 under age 6), fully refundable, "
    "indexed to inflation after 2027": "ctc_arpa_2027_under17_indexed",
    "Make the current-law CTC fully refundable": "ctc_fully_refundable_2027",
    "Begin CTC refundability at the first dollar of earnings": (
        "ctc_refundable_from_first_dollar_2027"
    ),
    "Remove the cap on the refundable portion of the CTC": (
        "ctc_refundable_cap_removed_2027"
    ),
    "Begin CTC refundability at the first dollar of earnings and remove the "
    "refundable cap (combined)": "ctc_first_dollar_and_cap_removed_2027",
}
REFORMS.update(CTC_EXPANSION_REFORMS)
CTC_EXPANSION_EXTRACT = (
    REPO / "data" / "externals" / "tax-foundation-ctc-expansion.json"
)
CTC_EXPANSION_CLAIMS = 102
# The December 2026 childless-EITC options, keyed by Tax Foundation's own row
# labels (Tables 1-3). Each takes effect 2027-01-01 against current law with
# Table 4's maximum credit, 15.3% phase-in and phaseout rates and thresholds,
# indexed from 2028, and ARPA's 2021 age rules (IRC 32(n)(1)). The page
# describes both options as restoring the ARPA childless EITC but lists no
# ages (Table 4 has no age row), so the age rules are the scorecard's
# reading of that description; a current-law-ages sensitivity is quoted.
EITC_EXPANSION_REFORMS = {
    "ARPA childless EITC expansion, 2021 dollar amounts, indexed after 2027": (
        "eitc_childless_arpa_2027_2021_amounts"
    ),
    "ARPA childless EITC expansion, amounts indexed from 2021": (
        "eitc_childless_arpa_2027_indexed_from_2021"
    ),
}
REFORMS.update(EITC_EXPANSION_REFORMS)
EITC_EXPANSION_EXTRACT = REPO / "data" / "externals" / "tax-foundation-arpa-eitc.json"
EITC_EXPANSION_CLAIMS = 34
# Every option world staged beside the harvest, by Tax Foundation's label;
# the campaign's "tf" family resolves its counterparts through it.
OPTION_REFORMS = {**CTC_EXPANSION_REFORMS, **EITC_EXPANSION_REFORMS}
# Tariff Tracker rows: one regime world; the component rides
# conditions["tariff_policy"] (staged alongside the hint).
_TRACKER_PREFIX = "2025-2026 Trump tariffs: "

_KNOWN_FIELDS = frozenset(
    {
        "source",
        "source_model",
        "proposed_metric",
        "proposed_unit",
        "value",
        "value_verbatim",
        "period",
        "time_basis",
        "conditions",
        "reform_hint",
        "source_column",
        "publication",
        "calibration_relationship",
        "value_kind",
        "status",
        "note",
    }
)
_KNOWN_CONDITIONS = frozenset(
    {
        "scoring",
        "tariff_policy",
        "income_group",
        "income_measure",
        "window",
        "retaliation",
        "provision",
        "provision_section",
    }
)


def _reform_slug(hint: str) -> str:
    if hint in REFORMS:
        return REFORMS[hint]
    if hint.startswith(_TRACKER_PREFIX):
        return TRUMP_TARIFFS
    raise ValueError(f"tax_foundation: unmapped reform_hint {hint!r}")


def _extract_rows(
    extract: Path, adapter: str, claims: int, reforms: dict, what: str
) -> list[dict]:
    """A December 2026 piece's rows (adapter output, QC'd there)."""
    if not extract.exists():
        raise FileNotFoundError(f"{extract} missing — run python3 {adapter}")
    rows = json.loads(extract.read_text())
    if len(rows) != claims:
        raise ValueError(f"tax_foundation: {len(rows)} {what} rows, want {claims}")
    if {r["reform_hint"] for r in rows} != set(reforms):
        raise ValueError(f"tax_foundation: {what} options drifted")
    return rows


def _ctc_expansion_rows() -> list[dict]:
    """The December 2026 CTC-expansion rows."""
    return _extract_rows(
        CTC_EXPANSION_EXTRACT,
        "sources/tax-foundation-ctc-expansion/adapter.py",
        CTC_EXPANSION_CLAIMS,
        CTC_EXPANSION_REFORMS,
        "CTC-expansion",
    )


def _eitc_expansion_rows() -> list[dict]:
    """The December 2026 childless-EITC rows."""
    return _extract_rows(
        EITC_EXPANSION_EXTRACT,
        "sources/tax-foundation-arpa-eitc/adapter.py",
        EITC_EXPANSION_CLAIMS,
        EITC_EXPANSION_REFORMS,
        "EITC-expansion",
    )


def stage_scores() -> list[ExternalScore]:
    scores = []
    for row in (
        load_staged("tax_foundation") + _ctc_expansion_rows() + _eitc_expansion_rows()
    ):
        require_fields(row, _KNOWN_FIELDS, "tax_foundation")
        staged_conds = row["conditions"]
        unknown = set(staged_conds) - _KNOWN_CONDITIONS
        if unknown:
            raise ValueError(f"tax_foundation: unmapped conditions {sorted(unknown)}")
        if row["calibration_relationship"] != "held_out":
            raise ValueError("tax_foundation: unexpected relationship")

        metric_name = row["proposed_metric"]
        unit_name = row["proposed_unit"]
        if metric_name == "revenue_change" and unit_name == "usd_billion":
            metric, unit = Metric.REVENUE_CHANGE, UnitConcept.USD
            value = billions(row["value"])
            value_kind = "usd"
        elif metric_name == "pct_change_after_tax_income" and unit_name == "percent":
            metric = Metric.PCT_CHANGE_AFTER_TAX_INCOME
            unit = UnitConcept.PERCENT
            # null only for a cell the source prints as a bound
            # ("<+0.05%" or "<-0.05%"; "Less than +0.05%" on the EITC
            # piece), staged suppressed with the bound verbatim
            value = row["value"]
            value_kind = "share"
        else:
            raise ValueError(
                f"tax_foundation: unmapped metric/unit {metric_name}/{unit_name}"
            )

        conditions = {"geography": "US"}
        for key in (
            "scoring",
            "tariff_policy",
            "income_group",
            "retaliation",
            "provision",
            "provision_section",
        ):
            if key in staged_conds:
                conditions[key] = staged_conds[key]
        if "income_measure" in staged_conds:
            conditions["income_axis"] = staged_conds["income_measure"]

        period_start = period_end = None
        if "window" in staged_conds:
            period_start, period_end = parse_window(staged_conds["window"])
            if row["period"] != period_end:
                raise ValueError(
                    f"tax_foundation: window row period {row['period']} != "
                    f"end {period_end}"
                )
            conditions["window_kind"] = "total"

        publication = dict(row["publication"])
        publication["value_verbatim"] = row["value_verbatim"]
        if row.get("note"):
            publication["note"] = row["note"]

        scores.append(
            ExternalScore(
                source="tax_foundation",
                source_model=row["source_model"],
                metric=metric,
                unit_concept=unit,
                period=row["period"],
                time_basis=TimeBasis(row["time_basis"]),
                value=value,
                conditions=conditions,
                reform=policy_ref(_reform_slug(row["reform_hint"])),
                source_column=row["source_column"],
                publication=publication,
                value_kind=value_kind,
                status=row["status"],
                period_start=period_start,
                period_end=period_end,
            )
        )
    # TF publishes some tables twice — rounded on the HTML page, full
    # precision in the companion XLSX (e.g. the House-bill conventional
    # total: -$4,006.5B page vs -4006.51028…B workbook).
    merged = merge_republications(
        scores,
        "tax_foundation",
        precision=_verbatim_decimals,
        tolerance=lambda coarse: (
            (1e9 if coarse.value_kind == "usd" else 1.0)
            * 0.55
            * 10 ** -_verbatim_decimals(coarse)
        ),
    )
    return finish(merged, "tax_foundation")


def _verbatim_decimals(score: ExternalScore) -> int:
    verbatim = str(score.publication["value_verbatim"])
    digits = verbatim.replace("$", "").replace(",", "").lstrip("-")
    return len(digits.split(".")[1]) if "." in digits else 0


def ingest(db_path: Path) -> dict:
    scores = stage_scores()
    db = ScorecardDB(db_path)
    n = db.upsert_scores(scores)
    db.set_lane(
        "tax-foundation-scores",
        "ingested",
        f"{n} claims: OBBBA conv/dyn revenue + provision-level TCJA "
        "permanence + tariff tracker (July-2026 vintage) + CTC expansion "
        "options and childless EITC options (Dec. 2026 vintage: conventional "
        "revenue 2027-2036 and 2036 distribution); state/district Datawrapper "
        "CSVs pending follow-up fetch",
        "2026-12-15",
    )
    db.close()
    return {"scores": n}


if __name__ == "__main__":
    import sys

    out = Path(sys.argv[1] if len(sys.argv) > 1 else "data/scorecard.db")
    print(json.dumps(ingest(out), indent=1))
