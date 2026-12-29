"""Compute one scheduled bill for each printed example with PolicyEngine US.

Run from the repository root with python -m pipeline.compute_student_debt_payments.
No sampling, enrollment prediction, dataset download or tax calculation.
"""

import json
from datetime import datetime, timezone
from hashlib import sha256
from importlib import import_module, metadata

adapter = import_module("sources.student-debt-payments.adapter")
OUT = adapter.HERE / "pe.json"
VARIABLES = {
    "RAP": "repayment_assistance_plan_payment",
    "IBR10": "income_based_repayment_payment",
    "IBR15": "income_based_repayment_payment",
    "SAVE": "save_plan_payment",
    "Standard": "standard_repayment_payment",
    "Parent PLUS": "parent_plus_standard_repayment_payment",
    "Tiered Parent PLUS": "tiered_standard_repayment_payment",
}
GUIDELINE = "income_driven_repayment_poverty_guideline"
CAP = "income_driven_repayment_standard_payment"


def input_digest(inputs):
    return sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()


def situation(cases):
    """Batch independent returns. Each named person represents an adult borrower.

    AGI, family size and dependent count are return inputs. Children and a
    debt-free spouse need no individual attributes. The joint two-debtor
    example needs two people in the same tax unit for PE to prorate.
    """
    people, units, borrowers = {}, {}, {}
    for key, x in cases.items():
        year = x["month"][:4]
        borrowers[key] = []
        for n in range(x["borrowers"]):
            person = f"{key}-{n}"
            borrowers[key].append(person)
            unit = person if x["scope"] == "separate total" else key
            parent = "Parent PLUS" in x["plan"]
            balance = (
                "federal_parent_plus_loan_balance"
                if parent
                else "federal_student_loan_balance"
            )
            people[person] = {
                balance: {year: x["balance"]},
                "is_tax_unit_head_or_spouse": {year: True},
                "is_tax_unit_dependent": {year: False},
                "has_federal_student_loan_made_on_or_after_2026_07_01": {
                    year: x["plan"] == "Tiered Parent PLUS"
                },
            }
            if x["apr_pct"] is not None or x["plan"].startswith("IBR"):
                people[person]["federal_student_loan_interest_rate"] = {
                    year: (x["apr_pct"] or 0) / 100
                }
            if x["plan"].startswith("IBR"):
                people[person]["is_income_based_repayment_new_borrower"] = {
                    year: x["plan"] == "IBR10"
                }
            if x["plan"] == "SAVE":
                people[person]["federal_student_loan_graduate_share"] = {
                    year: x["graduate_share"]
                }
            tax = units.setdefault(unit, {"members": []})
            tax["members"].append(person)
            if x["agi"] is not None:
                tax["income_driven_repayment_adjusted_gross_income"] = {year: x["agi"]}
                tax["tax_unit_size"] = {year: x["family_size"]}
                tax["tax_unit_dependents"] = {year: x["dependents"]}
            if x["guideline"] is not None:
                tax[GUIDELINE] = {year: x["guideline"]}
    return {"people": people, "tax_units": units}, borrowers


def compute(cases):
    from policyengine_us import Simulation

    (month,) = {x["month"] for x in cases.values()}
    data, borrowers = situation(cases)
    sim = Simulation(situation=data)
    people = {p: i for i, p in enumerate(sim.person.ids)}
    amounts = {v: sim.calculate(v, month) for v in sorted(set(VARIABLES.values()))}
    caps = sim.calculate(CAP, month)
    guidelines = dict(zip(sim.tax_unit.ids, sim.calculate(GUIDELINE, month[:4])))
    cells = {}
    for key, x in cases.items():
        var = VARIABLES[x["plan"]]
        values = [float(amounts[var][people[p]]) for p in borrowers[key]]
        cell = {"inputs_sha256": input_digest(x), "payments": values}
        if x["guideline"] is not None and guidelines[key] != x["guideline"]:
            raise ValueError(f"{key}: wrong poverty guideline")
        if x["plan"].startswith("IBR"):
            cap = float(caps[people[borrowers[key][0]]])
            if x["apr_pct"] is None and values[0] >= cap:
                raise ValueError(f"{key}: assumed slack cap binds")
            cell["standard_cap"] = cap
        cells[key] = cell
    return cells


def run():
    cases = {r["id"]: r["inputs"] for r in adapter.read()}
    cells = compute(cases)
    artifact = {
        "computed_at": datetime.now(timezone.utc).isoformat(),
        "versions": {
            name: metadata.version(name)
            for name in ("policyengine-us", "policyengine-core", "numpy")
        },
        "variables": VARIABLES,
        "cases": cells,
    }
    OUT.write_text(json.dumps(artifact, allow_nan=False, indent=1) + "\n")
    print(f"Wrote {len(cells)} cases to {OUT}")


if __name__ == "__main__":
    run()
