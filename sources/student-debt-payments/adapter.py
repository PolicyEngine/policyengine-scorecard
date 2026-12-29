"""Read monthly payment illustrations and resolve publication and rule references."""

import csv
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
COLUMNS = [
    "id",
    "status",
    "plan",
    "filing",
    "agi_usd",
    "family_size",
    "dependents",
    "balance_usd",
    "apr_pct",
    "graduate_share",
    "guideline_year",
    "guideline_usd",
    "scope",
    "published",
    "location",
]
RULES = {
    "RAP": "RAP, July 2026, whole AGI less dependent relief, §685.209(b)(2)–(3), (f)(5), (g)(3)",
    "IBR10": "New IBR, 10% above 150% of poverty, §685.209(f)(2), (g)(1)",
    "IBR15": "Original IBR, 15% above 150% of poverty, §685.209(f)(3), (g)(1)",
    "SAVE": "SAVE as codified in 2023, since vacated, 5–10% above 225% of poverty, §685.209(f)(1), (g)(1)",
    "Standard": "Standard Direct, 120 months, §685.208(b)(1)",
    "Parent PLUS": "Standard Parent PLUS, 120 months, §685.208(b)(1)",
    "Tiered Parent PLUS": "Tiered standard Parent PLUS below $25,000, 120 months, §685.208(c)",
}
EXPECTED = {"comparable": 286, "constructed": 52, "concept_mismatch": 4}


def inputs(row):
    """Tax-unit inputs per return. A balance in the couple example is per debtor."""
    plan = row["plan"]
    idr = plan in {"SAVE", "IBR10", "IBR15"}
    fixed = not idr and plan != "RAP"
    agi, size, dependents, balance, apr, grad, year, guideline = (
        row[k] for k in COLUMNS[4:12]
    )
    filing = row["filing"]
    scope = row["scope"]
    if scope not in {"borrower", "joint total", "per spouse", "separate total"}:
        raise ValueError("unknown payment scope")
    if scope != "borrower" and (
        plan != "RAP" or filing != ("joint" if scope == "joint total" else "separate")
    ):
        raise ValueError("unexpected couple example")
    if fixed:
        if not balance or not apr or filing or agi or size or dependents:
            raise ValueError("expected a fixed principal and rate")
    elif (
        filing not in {"single", "joint", "separate"}
        or not agi.isdigit()
        or not dependents.isdigit()
        or int(size) != 1 + (filing == "joint") + int(dependents)
    ):
        raise ValueError("invalid family or AGI")
    if bool(year) != idr or bool(guideline) != idr:
        raise ValueError("guideline required exactly for SAVE and IBR")
    if grad not in ({"0", "1"} if plan == "SAVE" else {""}):
        raise ValueError("invalid graduate share")
    return {
        "plan": plan,
        "month": "2026-07",
        "filing": filing or None,
        "agi": int(agi) if agi else None,
        "family_size": int(size) if size else None,
        "dependents": int(dependents) if dependents else None,
        "scope": scope,
        "borrowers": 2 if scope in {"joint total", "separate total"} else 1,
        "balance": float(balance) if balance else 300_000,
        "apr_pct": float(apr) if apr else None,
        "graduate_share": int(grad) if grad else None,
        "guideline_year": int(year) if year else None,
        "guideline": int(guideline) if guideline else None,
        "region": "48 contiguous states",
    }


def assumptions(row, x):
    notes = [
        (
            f"{x['borrowers']} borrower(s) in this amount, {x['region']}, active repayment, "
            "unconsolidated Direct loans, no FFEL debt."
        )
    ]
    if x["agi"] is None:
        notes.append("Income and family composition do not enter the level payment.")
    else:
        notes.append(
            f"{x['filing'].capitalize()} return, family of {x['family_size']}, "
            f"{x['dependents']} dependent(s). Treat stated earnings as AGI."
        )
    if not row["balance_usd"]:
        notes.append("Assume $300,000 solely to keep the balance and cap nonbinding.")
    if x["plan"].startswith("IBR"):
        notes.append(
            "Use stated principal at entry to compute the ten-year cap."
            if x["apr_pct"] is not None
            else "Assume a nonbinding standard cap, checked even at zero interest."
        )
    if x["guideline"]:
        notes.append(f"{x['guideline_year']} HHS guideline of ${x['guideline']:,}.")
    if x["plan"] == "SAVE":
        notes.append(f"Assume {100 * x['graduate_share']}% graduate principal.")
    if x["filing"] == "joint" and x["borrowers"] == 1:
        notes.append("The spouse has no eligible debt.")
    if row["id"].startswith("SBPS-") and x["filing"] == "joint":
        notes.append("One earner. Assume 2025 guidelines where used.")
    if x["scope"] != "borrower":
        notes.append(
            "Each spouse earns $27,500 and owes $20,000. Separate returns are not an unmarried tax simulation."
        )
    return " ".join(notes)


def read():
    registry = json.loads((HERE / "source.json").read_text())
    rows = []
    ids, seen = set(), set()
    with (HERE / "cases.csv").open(newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != COLUMNS:
            raise ValueError("unexpected payment columns")
        for raw in reader:
            key = raw["id"]
            pub = registry["publications"][key.split("-")[0]]
            plan = raw["plan"]
            x = inputs(raw)
            identity = (pub["publisher"], tuple(x.values()))
            if key in ids or identity in seen:
                raise ValueError(f"repeated id or publisher example {key}")
            ids.add(key)
            seen.add(identity)
            printed = raw["published"]
            if not re.fullmatch(r"\d+(?:\.\d{2})?", printed) or not raw["location"]:
                raise ValueError(f"missing locator or malformed amount {key}")
            rows.append(
                {
                    **pub,
                    "id": key,
                    "source": registry["id"],
                    "program": "student_loans",
                    "metric": "monthly_student_loan_payment",
                    "unit_concept": "usd",
                    "geography": registry["country"],
                    "period": x["month"],
                    "variant": plan,
                    "subgroup": x["scope"],
                    "source_column": raw["location"],
                    "value": float(printed),
                    "printed": printed,
                    "precision": 2 if "." in printed else 0,
                    "status": "ok",
                    "comparison": raw["status"],
                    "inputs": x,
                    "assumptions": assumptions(raw, x),
                    "plan_rules": RULES[plan],
                    "authority": registry["save_rule"]
                    if plan == "SAVE"
                    else registry["publications"]["RF"]["url"],
                    "guideline_url": registry["guidelines"][raw["guideline_year"]]
                    if x["guideline"]
                    else None,
                }
            )
    if Counter(r["comparison"] for r in rows) != EXPECTED:
        raise ValueError("payment case counts changed")
    return rows


if __name__ == "__main__":
    print(Counter(r["comparison"] for r in read()))
