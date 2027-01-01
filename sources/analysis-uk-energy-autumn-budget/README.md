# Energy bills and the Autumn Budget 2026: comparables record

A backfill under the pre-publish comparables gate (docs/COMPARABLES.md). The dashboard was
published on 14 October 2026, before the gate existed. The first search ran on 21 October 2026, a
week before the Budget. The second ran on 22 December 2026 and covers the Budget and what
producers said about it. The record holds 57 claims from 17 producers.

## What is pinned

`analysis.json` pins 39 estimates from `PolicyEngine/uk-energy-autumn-budget` at `4d916d5`,
the commit behind the production deployment of 14 October 2026:

- for each option and year, the cost to government, the share of households helped and the
  average gain over all households (`src/data/options.json`);
- the reach of the Warm Home Discount top-up in 2026-27, 7.85m households (`options.json`);
- the average extra energy cost against April–June 2026 rates (`src/data/years.json`).

Both files match the run's receipt (`reproducibility.json`, 12 October 2026: policyengine
6.2.7, policyengine-uk 2.125.1, Microcosm UK 2024-25).

Some published figures are not pinned:

- The breakdowns by decile, household type and region. RF publishes a split of the electricity VAT
  cut now in force: 25% goes to the richest fifth of households and 16% to the poorest. The
  dashboard gives the average gain from extending that cut through 2027-28 and not the shares: £44
  in the lowest tenth of its income ranking and £58 in the highest. RF also charts the gain from
  removing policy costs by income decile (Power struggle, Figure 4). PolicyEngine's Middle East war
  dashboard gives 18.8% to each of the richest and poorest fifths for a full-year cut in 2027-28;
  the Middle East war record sets that beside RF's shares.
- The bill levels: a mean of £1,649 and £1,789, and a typical bill of £1,996 and £2,170. The
  vocabulary has no metric for an energy bill level, only `energy_bill_change`.
- The quarterly price path. It is the dashboard's input (Ofgem caps and forecasts), not an
  estimate.
- The poverty effects. They are in the results file but not on the page.

## What the October search found

The search covered every UK producer. The table includes three claims from publications read in
October that were credited to the December search, which read them again: RF's two income shares and
DESNZ's households on a qualifying benefit.

| Producer | What was staged |
|---|---|
| Resolution Foundation | The targeted discount's cost, reach and average; the levies in total and one by one; the VAT rate's annual cost; how the VAT cut splits between the richest and poorest fifths |
| IFS | A permanent 0% VAT rate on electricity |
| Centre for British Progress | The remaining 25% of the Renewables Obligation (RO) and the Feed-in Tariffs (FiT), the option's exact scope |
| JRF | A wider levy scope; an EPG-style cap |
| Open search | DESNZ's Warm Home Discount caseload, its estimate of households on a qualifying benefit, and the VAT cut's average saving; Good Energy's levy components and its £300 to Warm Home Discount recipients; wider-levy costings (MCS Foundation, REA, the Electricity Bills Taskforce, Octopus Energy); the Green Party's freeze |

No comparable is recorded for the average extra energy cost (£246 in 2026-27 and £386 in 2027-28).
RF's figures for the rise in the typical capped bill against April 2026 (£130, £230 and £440 for
July 2026, and about £500 if prices were sustained) are in the Middle East war record. They are for
a typical household at a point in time, not an average over a year.

Two figures were logged as found but not staged, because neither has a readable primary:
the Treasury's reported £600m for a £100 Warm Home Discount top-up, and the energy secretary's
reported £120 and £3.2bn levy plan. RF's £570 increase in the Warm Home Discount was not staged
either: RF sized the £570 to a £3.75bn budget, so the £3.75bn is not an estimate of the cost.

## What the December search found

The search covered every UK producer again and added 25 claims.

| Producer | What was staged |
|---|---|
| HM Treasury and the OBR | The cost of extending the electricity VAT cut to June 2027, the households it supports and its effect on the April price cap |
| Resolution Foundation, IFS | The gain from the extra three months, and from all nine |
| Nesta, Brown and Lockwood (UCL) | A year at zero VAT |
| Energy UK, Nesta, Green Alliance | The cost and saving from moving the RO and FiT |
| Energy UK, MCS Foundation, Electricity Bills Taskforce | Wider levy packages |
| Energy UK | A £150 Warm Home Discount top-up |

**What the Budget did.** The [Budget of 28 October](https://www.gov.uk/government/publications/budget-2026-document/budget-2026-html)
kept VAT on domestic electricity at zero until 1 July 2027. The dashboard already assumed the
first six months, October to March. Its option asks what a further twelve months would cost.

| Period of relief | Treasury cost | In the dashboard |
|---|---:|---|
| October 2026 to March 2027 | £755m | Already in force |
| April to June 2027 | £305m | First three months of the option |
| April 2027 to March 2028 | No costing | £1.45bn |

The OBR's £304m for April to June is the Treasury's forecast printed to the nearest million. Both
include some charities, care homes and small businesses, and both allow for switching from other
fuels; the dashboard holds household use fixed.

The Budget also brought in a £100 Household Energy Payment for homes in England in council tax
bands A to D, at £2.6bn for up to 20 million homes. No dashboard option matches it. The Budget kept
the Warm Home Discount at £150, and left the remaining RO and FiT on household bills.

Some figures are only described here:

- Nesta's older versions of its own estimates: £42 for the two levies in July 2026 (now £43) and
  about £1.4bn for a year at zero VAT in 2025, as Energy UK quotes it (now £1.5bn).
- The Electricity Bills Taskforce's £10bn a year in September 2026 for taking the levies off
  household and business bills. Its October report gives £8bn to £10bn, which is recorded.
- UKMOD's £820m for the VAT cut in 2026-27, and the Treasury's £755m. The dashboard has that cut in
  its baseline.

## The gaps

**A few months of VAT relief against a full year.** The Treasury's £305m is £1.145bn below the
dashboard's £1.45bn, mainly because it covers three months and not twelve. RF's £12 for those three
months, RF's £40 and the IFS's £36 for all nine, and the Treasury's £50 on the annual price cap sit
beside the dashboard's £49 for the same reason. None is formally compared.

**Levy removal.** The dashboard puts the option at £3.83bn and £130 a household in 2027-28. CBP
puts the same two levies at c. £1.5bn a year and £53 a household, at 2026 rates. Neither pair is
formally compared: CBP prices another year, and it averages over Great Britain households where
the dashboard averages over all UK households. The dashboard's £130 is also about three times RF's
£42 for the same two levies. Other producers agree with CBP and RF: Energy UK put the two levies
at £1.5bn and £43 in March, Nesta at £1.7bn and £43 in October and November, and Green Alliance
at £41 for a home with a gas boiler in December. Green Alliance's £2.5bn includes firms.

- The option does not price its two levies. It applies a press-reported £120 typical-bill
  saving (a fixed £120 in the dashboard's code) as a 12.6% cut to every electricity bill.
- The two levies it names are worth about £50 a household. RF's mean averages are £26 and
  £24; Good Energy puts them at £0.61bn and £0.57bn.
- £120 is nearer to what producers give for removing a wider set of levies, but their figures
  vary: RF's average of £128 (which also counts the Carbon Price Support and levies on gas
  bills), the MCS Foundation's £120 (at a higher use of 3,955 kWh), the REA's £112 on a typical
  bill, the Electricity Bills Taskforce's £100, Octopus's £75, and JRF's £60 for the two levies
  plus the Warm Home Discount. Those estimates are shown beside the option and not formally
  compared with it.
- RF's £3.75bn includes every remaining policy cost plus the Carbon Price Support. The REA
  and the MCS Foundation also price wider sets of levies.
- The note on this gap cites the code, each of those producers, CBP, Good Energy and HM Treasury's
  costing of the 75% of the RO already moved.

**Warm Home Discount top-up reach.** The dashboard's 7.85m households are meant to stand in for
Warm Home Discount recipients. That is 33% above the 5.9m rebates DESNZ forecasts, because the
dashboard assumes that every household on a qualifying benefit receives the discount.

- The dashboard's proxy pays every household with a means-tested benefit. Its 7.85m is 5% below
  DESNZ's 8.3m households on a qualifying benefit, which DESNZ scales up from 2024 English Housing
  Survey data. The cause of the 5% is not established.
- DESNZ's impact assessment explains why only about 70–85% of those households get the rebate.
- On DESNZ's 5.9m, £100 a household would cost about £0.59bn, against the dashboard's £0.78bn.
  No producer's costing of a £100 top-up has a readable primary. Energy UK puts a £150 top-up at
  £900m, which is about 6 million payments.

**Targeted discount.** The dashboard's cost is £2.14bn, beside the £2bn RF set as the budget. The
two are not formally compared. The dashboard uses RF's £175 average, so the £0.14bn reflects only
the number of eligible households (12.25m against about 11.4m implied by RF). RF tests income over
the previous three months and the dashboard over a year. The
share of households reached is 41.7%, beside RF's 40%. RF's share is of Great Britain households
and the dashboard's is of all UK households, which lowers the dashboard's by about one percentage
point, so the two are not formally compared.

**0% VAT on electricity.** IFS puts the yearly cost of keeping the cut at around £1.5bn and RF at
£1.7bn; the dashboard's £1.45bn is about 3% and 15% lower. Nesta also gives £1.5bn. None says how it
treats demand, so the figures are shown side by side and not formally compared. For a typical bill,
Nesta gives £41 and Brown and Lockwood £48, beside the dashboard's average of £49. DESNZ's £45 a year is the value of
the cut in force this winter; the dashboard's £49 is for extending it through 2027-28 at its own
forecast prices.

**PolicyEngine's two dashboards differ.** The Middle East war dashboard puts £400 for every
household in 2027-28 at £12.63bn and a year of 0% electricity VAT at £1.55bn; the energy dashboard
has £11.78bn and £1.45bn. They use different datasets: 31.6m households in the first and 29.45m in
the second, against 28.6m in ONS's 2024 figure. The war dashboard's VAT figure also includes
Northern Ireland.

**Denominators.** The dashboard's shares and means count all UK households, with Northern
Ireland at zero for the options paid only in Great Britain. Against Great Britain figures they
therefore read slightly low.

## Periods

Each claim carries its source's own period: the year it covers, else the year of its prices or
rates, else the year it was published. Most levy figures are per year at 2026 rates, so they are
dated 2026 and sit beside the dashboard's 2027-28 figures. Nesta's and Green Alliance's use January
2027 bills, so they are dated 2027. A figure whose source names neither a year nor a price level,
such as RF's £42, takes the year it was published. The three-month VAT extension, April to
June 2027, falls in 2027-28. The figures for the VAT cut in force this winter, and for support in
2026-27, keep their own dates.

The year does not explain the levy gap. On the Treasury's costing the RO part falls in 2027-28,
and the FiT part (£0.57bn to c. £0.73bn) is too small to make up a difference of about £2.3bn.

## Not read

In October:

- Energy UK's report returned 401. The December search read it.
- Cornwall Insight, the Commons Library and obr.uk returned 403. The OBR was read through
  Wayback and gov.uk mirrors.
- ifs.org.uk's HTML pages returned 403 during the search. The Green Budget PDF was read.
- The Guardian and FT reports are known only from press citations.

In December:

- landmaneconomics.co.uk did not resolve in either search.
- The December select committee report was read only in search results, which describe a £150
  Warm Home Discount top-up.
- The IFS's July response to the VAT cut, two JRF pages, Uswitch and MoneySavingExpert did not open.
- The Treasury's reported £600m and the £3.2bn levy plan still have no public costing.

## 1 January 2027 re-harvest

The search covered the UK producer list again, with particular attention to releases after
22 December. The 29 December Resolution Foundation outlook and Cornwall Insight update concern
the price cap. The December select committee report recommends extra support without costing it.

This search adds earlier estimates missed in the first two reviews. The New Economics Foundation
puts a £100 Warm Home Discount increase at £600m in its own package. The dashboard costs it at
£780m, £180m more. NEF does not specify take-up or behaviour, so the scorecard shows the figures
side by side. The Treasury proposal still lacks a published costing.

NEF also estimates a six-month rise in typical bills, six months of levy savings and one quarter
of VAT relief. UKERC and the MCS Foundation price a wider set of levies. The MCS ranges describe
different types of homes. None of the additions supports a like-for-like gap calculation.
