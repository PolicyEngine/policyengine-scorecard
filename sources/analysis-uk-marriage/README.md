# UK marriage calculator: comparables record

A backfill under the pre-publish comparables gate (docs/COMPARABLES.md): the calculator was
listed on policyengine.org on 11 September 2026, before the gate existed.

- **No published estimate**: the calculator works out taxes, benefits and net income for the
  couple a reader describes, living together and in two separate households. It publishes no
  fixed estimate, so none of the 120 outside figures below is compared with a PolicyEngine
  figure, and there is no gap to explain.
- **Two searches**: 22 October 2026 and 22 December 2026, each covering every UK producer on the
  list except the Scottish Fiscal Commission, which covers Scotland only. The first found 97 of
  the figures. The second found 23, six of them in two papers the first search had already read.
- **What was found**: 46 figures are estimates for the population of couples. The other 74 are for
  example families, averages over a set of example families, or (one figure) a maximum with no
  family described. They say nothing about how many couples are affected.

| Producer | Figures | Kind | Rules |
|---|---|---|---|
| Institute for Fiscal Studies, 2010 | 39 | population | 2010–11 |
| Anderberg, Kondylis and Walker, 2008 | 4 | population | 2004 |
| Centre for Social Justice, 2009 | 3 | population, needs-adjusted | 2009 |
| Marriage Foundation, 2013 | 27 | example families | 2013–14 for 24; tax year not stated for 3 |
| OECD, 2009 | 20 | example families | 1998 |
| Policy Exchange, 2022 | 8 | example families | October 2021 |
| Institute for Fiscal Studies, 2006 | 6 | example families | tax year not stated; release dated March 2006 |
| Joseph Rowntree Foundation, 2012 | 4 | example families, 2 needs-adjusted | April 2011 |
| Centre for Policy Studies, 2005 | 4 | example families | 2004 |
| CARE (Draper), 2009 | 2 | averages over example families | 2008–09 |
| Centre for Social Justice, 2026 | 2 | example families | July 2026 |
| Marriage Foundation, 2021 | 1 | maximum, family not described | 2021 |

- **The figures measure different things.** Some count only benefits and tax credits, and
  others also count income tax. Some allow for the lower cost of sharing a home, and others do
  not. The Joseph Rowntree Foundation's example family gets less state support together than
  apart, but is worse off apart once the needs of two homes are counted.
- **Current rules**: only the Centre for Social Justice's two figures for 2026 use this year's
  rules. All the population estimates are for 2010–11 or earlier.
- **Possible source error**: the Marriage Foundation's 2013 table prints the same six results
  for a mother earning £5,000 as for one earning £10,000. Its own tax credit amounts differ at
  those incomes, so the six part-time figures are marked as less certain.
- **Not recorded as figures**, each explained in `search_log.json`:
  - the Institute for Fiscal Studies' average penalty and average premium among those affected,
    for each of its three family types;
  - Anderberg, Kondylis and Walker's results for 1996 and 2001, and for tax credits and Income
    Support alone;
  - CARE's results by income band, and its cost to the Treasury;
  - the Centre for Policy Studies' costs to the Exchequer;
  - nine examples in a Civitas paper of May 2002, because the paper gives no exact publication
    day.
- **Not read**: CARE's full report (by Don Draper), whose figures come from an archived copy of the author's
  summary page. In the second search, most producers were checked from search results alone.

`manifest.jsonl` lists each publication a figure was taken from and the main papers read for
context, with its address, SHA-256 hash and the date it was retrieved. `search_log.json` lists the
other pages opened. The source files are not kept in the repository.

## 30 December 2026 re-harvest

The search covered all 19 applicable producers. It added 171 figures, bringing the total
to 291. IFS tables 4 and 27 supplied 72 results by work status and presence of children.
Hirsch’s JRF appendix supplied 88 weekly or percentage-point differences across three
measures of family needs. Both PDFs matched the hashes already in the manifest.

The other 11 figures cover Universal Credit in 2026–27, Child Tax Credit in 2013–14
and four examples in Patricia Morgan’s 2007 book. The claims flag arithmetic
discrepancies on pages 76 and 77 and preserve the printed losses. The calculator still
publishes no fixed estimate, so no gap can be calculated.
