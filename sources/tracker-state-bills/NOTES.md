# State legislative tracker, 2026 state bills — notes (2026-12-04)

Source: PolicyEngine's state legislative tracker, every state bill it scored
in 2026: 73 (45 published, 28 in review). The raw file is a read-only
snapshot of the tracker's database (`research`, `reform_impacts`,
`validation_metadata`; only the columns this lane uses, no credentials or
database address). The tracker records each bill's fiscal note and outside
analyses as text in `research.key_findings`, and for five bills also in
`validation_metadata`. This lane stages them as the tracker stores them; it
did not re-research them, apart from the spot checks below.

## Claims: 112 (data/externals/tracker-state-bills.json)

| | Bills | Claims |
|---|---|---|
| fiscal note stored (`<st>_fiscal_note`) | 15 | 27 |
| executive figure (`<st>_executive`: governor, OPB, revenue department) | 5 | 6 |
| legislative figure (`<st>_legislature`: sponsor, caucus, chamber) | 3 | 3 |
| think tank (nine organizations, one slug each) | 12 | 18 |
| fiscal note not stored: claim without a value (suppressed) | 58 | 58 |

30 bills have at least one stored estimate; 43 have none, and appear only
through their fiscal-note claim without a value. Two think-tank claims (RI
H7313) are staged without a value because the stored text lost the figure
("ITEP:  million/year").

`curation.json` is the lane's reading of every stored figure. Each staged
estimate names its field and verbatim text (the adapter checks both), its
value (USD, negative = revenue loss; a cost stated unsigned is staged
negative; ranges are two claims, `conditions.statistic` range_low and
range_high) and its period. Every other dollar figure in millions or
billions is accounted for with a reason, and the adapter fails if one is
not:

- `back_of_envelope`: the tracker's own arithmetic
- `policyengine_own`: PolicyEngine's own estimate (often the stored one)
- `analog`: a different bill or proposal (Prop 208, HB 798, HF812, ...)
- `context`: a revenue level or the cost of existing law
- `component`, `derived`, `superseded`, `unattributed` (no source named),
  `no_revenue_figure`, `policy_parameter`

Periods. A State fiscal year is labelled by both years and keyed on its end
year; PolicyEngine computes the tax year whose returns are filed in it
(FY 2026-27 from tax year 2026). A biennium sums its two fiscal years' tax
years; a multi-year total sums its tax years. When the tracker records an
estimate without its year ("annual", "steady-state", "annualized"), the
claim takes the tracker's analysis year, which PolicyEngine computes. A
fiscal year that a note says stacks more than one tax year (Maryland's
state and county lines and Oklahoma's first year, per the spot checks;
California's partial first year; North Carolina's biennium of a freeze
starting mid-biennium) is `concept_mismatch`, as are estimates of a
different framing or policy: Georgia HB 463 against the 2025 rate, the
Georgia OPB figure that includes corporate tax, Virginia's fiscal impact
against a forecast that already assumes the extension, the New York
Senate's "$37 billion over 10 years" (a ten-year total or a yearly figure),
and both Utah HB210 lines (the analyst scored 2nd Substitute; the stored
reform names the introduced bill's credit add-on).

Overlaps. Fourteen bills are also reform-validation registry claims
(`state.<st>.<bill>`, scored there with Microcosm's own encodings on the
same ACS local-area release, #278). This lane keeps its own claims, because
it re-scores the tracker's stored encodings, and each overlapping claim's
annotation names the registry claim. FTB's estimates for AB 1690 stay in
lane ca-fiscal-notes.

## Spot checks (2026-12-04)

Seven fiscal notes read against the document the tracker links
(`curation.json` `spot_checks`):

| Bill | Result |
|---|---|
| IA HF1020 | match: $17.7M, $16.2M, $17.2M for FY 2026-28 |
| ND HB1388 | match: -$40,557,000 per biennium |
| CO HB1062 | match: $530M in tax year 2027, about $565M a year after |
| UT HB210 | match: +$1,288,900 ongoing; FY 2027 -$299,400 with a one-time item |
| MD HB411 | match; FY 2027 holds tax year 2026 and part of 2027 (restaged concept_mismatch) |
| OK SB2156 | match; FY27 = tax year 2026 + 40% of tax year 2027 (restaged concept_mismatch) |
| SC H.4216 | mismatch: the stored -$308.7M is not in the linked statement, which scores the January version at a net -$119.1M for FY 2026-27 |

The South Carolina figure is staged as stored, with the finding in its
annotation; the correction belongs in the tracker.

## PolicyEngine counterparts

`pipeline/campaign_us/tracker_state_bills.py`, run on Modal by
`modal_run.py` (one container per simulation): each bill's stored
`reform_params` against current law plus those of its stored
`baseline_params` that differ from current law, on policyengine-us 2.2.1
(the us-6.2.1 environment) and the state's slice of
populace-us-2024-buildo-acs-local-766b7c7-20261017T030317Z, the files #278
scored state reforms on. The measure is the state's own income tax
(`<st>_income_tax`); Maryland's county line uses
`md_local_income_tax_before_refundable_credits`. The tracker's own measure
(`state_income_tax`, which also holds Maryland's county tax and New York
City's tax) is recorded beside it.

Why only the differing baseline entries: the tracker backfilled
`baseline_params` after scoring most bills, each restating the engine's
value at the reform's start as one range to 2100. Applied as stored they
freeze the engine's own later schedule (Mississippi's 3.75% for 2027 pinned
through 2030, where the law reaches 3%), which the tracker's own runs
followed. Entries that differ from current law hold prior law for enacted
bills and are applied.

Checks before anything is written: every slice's SHA-256 equals the digest
#278 recorded; every household on a slice is in its state; current law
reproduces #278's 2026 Georgia and Kansas totals; every reformed parameter
reads back; a contributed-reform switch adds a structural reform or moves
the tax (Michigan's surtax reform is always applied and gates itself).
Contributed reforms that start after 1 January 2024 run with
`start_instant` at their start, as policyengine-us asks.

The tracker's stored estimate (engine and dataset as stored) is kept as an
earlier result wherever it covers every tax year the claim needs, so the
published figure stays in the claim's history.

## Not computed (10 bills)

Each carries its reason on every claim (`curation.json` `pe_override`):
Georgia HB1001, HB463, HB880, SB168 and SB476 (the stored reforms set
bracket rates that policyengine-us 2.2.1 no longer uses for Georgia's flat
tax); South Carolina H.4216, both versions (enacted, and current law in
2.2.1; the contributed reform is gone); Rhode Island H7313 (its switch is
inert in 2.2.1); Utah SB60 (stored reform and baseline are the reverse of
the bill); Virginia HB12 (the stored baseline is not the sunset the bill was
scored against). The measured effect of each stored reform, where it runs,
is in the annotation.
