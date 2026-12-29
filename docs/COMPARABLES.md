# Pre-publish comparables

Before PolicyEngine publishes an analysis, someone searches for every external estimate of what
it estimates, records each one here, and explains any large gap. Max set the rule on
2026-10-21 ("how do we ensure we always do a full review of comparables to add to scorecard
before publishing an analysis - pe-wide").

The case that prompted it: the £100,000 childcare dashboard went live on 12 October 2026 with the
30 funded hours costing £0.43bn in 2027-28. CenTax had published £0.80bn in September, from HMRC
administrative data. The dashboard listed CenTax as a benchmark, but nothing required the gap to
be explained. Its cause, a Microcosm hours draw, had been filed as [microcosm#1126] on
7 October, five days before launch. The record is
`sources/analysis-uk-childcare-100k-threshold/`; without the annotation it carries, the
validator below fails it on seven rows.

[microcosm#1126]: https://github.com/PolicyEngine/microcosm/issues/1126

## What the validator decides, and what a reviewer decides

- **Refused:** a claim whose quote contradicts its sign, scale, currency or range, and a gap over
  the threshold with no cited cause.
- **Shown:** every claim. The ways a source can print a figure have no end, so the validator
  will misread some. For a passing record `check` prints a review sheet with one entry for each
  claim, and the reviewer reads each entry against the source:
  - `stored`: the value at full scale with its unit, period, kind, place, sign convention and
    normalization;
  - `labels`: every other label the claim carries, such as its metric, price base and scenario.
    A default that stands in for an absent label is shown as `(not stated)`: a claim without
    `prices` is compared as cash, and one without `statistic` as a mean, whatever its unit;
  - `printed`: the quote, with the staged figure marked «like this» everywhere it is printed;
  - `source`: the publication, the hash of the version cited, the table and column the figure
    comes from, the producer's model, and who found it and when;
  - `note` and `reform`: the claim's scope note and the producer's words for the policy;
  - `beside`: the estimate it is compared with and the gap; or, for an uncompared claim,
    `pe_missing`, the estimate its author names, if any (`Named`), and the one whose labels are
    closest, which the sheet picks (`Closest`), with what differs. `Closest` is left out when it
    is the one named or the analysis publishes no estimate;
  - `also`: when the claim is within the threshold of its own estimate, others that one label sets
    apart. It counts those that would be over the threshold, after converting shares and
    percentages, and those with no gap to measure, such as one in another currency. They are
    grouped by the label that differs, and each group names up to three. A mislabelled claim
    shows up here;
  - `why`: the annotation on the claim;
  - `other`: fields that no line above took, by their place in the record. Certain optional
    top-level fields, including `baseline_policy` and `compare_to`, are omitted when null or
    empty. Blank condition labels remain visible here. Where a default applies, `labels` shows it.

  The field formatter uses JSON for structured values, blanks, strings that parse as JSON, and text
  that needs escaping. In `other`, nonempty lists and objects are expanded into indexed and named
  fields. Marks, and references to a field printed elsewhere, may repeat its text as written.

  Printed once each at the top of the record, in full: the policy worlds, the annotations with
  what kind of evidence each citation is, and every estimate that a claim is compared with or set
  beside. Anything else the author says of one of them follows on its line, and anything else said
  of a citation follows that citation in brackets. An estimate's line gives its label, the figure
  in its results file, any reversal of its sign and the reason, its other labels, and the dataset,
  code and date behind it.
- **Marked:** entries that need a closer look come first, each with its reasons: a `reading`, a
  `range_reason`, a chart reading, `shared_value_reason`, `compare_to.reason`, a comparison across
  places or policy worlds, an uncompared claim one label from an estimate, a bound or period word
  near the figure ("up to", "a month"), words that contradict a label ("in today's prices" on a
  cash figure, "typical" on a mean, "behavioural" on a static cost), a
  sign convention that a comparison would refuse, "minus" or a lone dash before a positive figure,
  a scale or currency printed elsewhere in the quote, and figures joined as a range, ratio or
  list. An entry with no mark is still read.
- **Stageable:** a figure the source prints in a form the validator cannot read is staged with a
  statement of how it reads. A statement adds what the print lacks and never overrides it.

## How it is enforced

An index listing certifies that the submitted record is internally consistent. Before
publication, every recorded comparison with a gap over 25% in either direction or with
opposite signs must have a cited explanation. After publication, the index flags any
new differences still pending on a tracking issue and blocks promotion until resolution.
An index listing does not certify that the figures match their sources or that the search
was complete. Authors and reviewers check the sources, the choice of metric, period and
basis, and the coverage of the search.

1. **The search** runs before publishing, as the `policyengine-comparables-review` skill
   (PolicyEngine/policyengine-skills#100), or as a research job built from that skill's brief. It
   writes a directory here and opens a scorecard PR.
2. **This repository's CI** validates every directory (`tests/test_comparables.py`, and the build,
   which refuses an incomplete record) and checks that `data/comparables/index.json` is exactly
   what the directories build. So everything on main is a complete record.
3. **The proposed policyengine-app-v2 CI gate** (PolicyEngine/policyengine-app-v2#1380) checks each research
   entry that is not on its list of entries published before the cutover. The entry's
   `comparables` block must name a directory that the index on this repository's main lists,
   with the same search date, kind, producers and count. The scorecard PR therefore lands before
   the registry entry can.
4. **After publishing**, a separately scheduled weekly job can use `due` and `report` to
   re-search analyses published in the last `reharvest_window_days` (183), stage new
   comparables, and open an issue for the analysis's owner when it finds a large gap.

## Before a push

Publishing is not the only moment that counts. When an analysis that is already published is
featured in a newsletter, a social campaign, a webinar or a press push, its comparables search is
run again first (Max, 2026-10-21: "even if we've already published something, we should do a
fresh comp review before big pushes like newsletters"). The UK newsletter dated 21 October
(PolicyEngine/newsletters `editions/2026-10-20-uk.html`) featured the childcare dashboard at
£0.59bn for both schemes. A fresh search would have put CenTax's £0.80bn static cost for the
30 hours alone beside it.

- The search is appended to the analysis's `search_log.json` with `kind: prepromotion`, or is the
  analysis's first search if it has none yet (`backfill`).
- The push may go ahead only when:
  - a search is dated on the push date or in the `promotion_window_days` before it
    (`data/comparables/policy.json`, 7 by default);
  - that search compared the results files the analysis reads now (its `results_pins` equal
    the index's `current_pins`);
  - no gap or scope difference found by the push date is still `pending`;
  - PolicyEngine has not withdrawn the analysis.
- `python -m scorecard_db.comparables fresh analysis-<country>-<slug> --on <date>` says yes or why
  not.
- The proposed PolicyEngine/newsletters CI gate (PolicyEngine/newsletters#29) applies the same rule to every
  policyengine.org analysis an edition links, for editions dated on or after its cutover.
  `tests/fixtures/comparables_fresh_cases.json` holds cases both implementations are tested
  against. The index publishes the window, each search's pins and when each claim was found, so
  that check needs nothing but the index.

## The directory

`sources/analysis-<country>-<slug>/`, where `<slug>` is the analysis's slug on policyengine.org
(the apps.json slug, or the post's filename up to its first dot, lower-cased with underscores as
hyphens).

| File | What it holds |
|---|---|
| `analysis.json` | The registry entry, scope, search terms, the policy worlds it scores, and every PolicyEngine estimate it publishes, each pinned to its results file by repo, commit, path, field and SHA-256 |
| `search_log.json` | Every search: date, kind (`prepublish`, `backfill`, `reharvest`, `prepromotion`), who ran it, the results files it compared, and one entry per listed producer |
| `manifest.jsonl` | One line per saved version of a primary publication, with its SHA-256. Every line is cited by a claim, an annotation basis or a page a search checked |
| `claims_staged.jsonl` | Every comparable found, staged under the harvest rules |
| `annotations.json` | The status and cause of anything that is not a plain comparison, each citing a basis |

Start one with:

```bash
PYTHONPATH=. python -m scorecard_db.comparables scaffold --country uk --kind app --slug <slug>
# validate it, and print the review sheet
PYTHONPATH=. python -m scorecard_db.comparables check analysis-uk-<slug>
```

The JSON files are strict: a repeated key fails the record.

`analysis.json` may list `deployments`: the other https URLs the analysis is served from, such as
its own Vercel deployment. PolicyEngine/newsletters holds a link to any of them to the record, so
a dashboard taken off policyengine.org cannot be promoted through its deployment URL. A bill
scored on the state legislative tracker, which no registry lists, is recorded with
`registry.kind: tracker`; `due` lists such records by their `published` date.

An analysis that PolicyEngine took down after publishing it keeps its record, and
`analysis.json` gives `withdrawn`: the date it came down (`on`, no earlier than `published`)
and an https URL that records the takedown (`ref`). Its figures stay on the scorecard as that
publication's, the index entry carries `withdrawn`, and each result's construction carries
`withdrawn_on`. The app does not show that mark yet. A withdrawn analysis is never fresh enough to
promote. The childcare record is one: the dashboard came down on 21 October 2026
([policyengine-app-v2#1379](https://github.com/PolicyEngine/policyengine-app-v2/pull/1379)).

### The estimates

Each estimate in `pe_estimates` names its `world`, `metric`, `unit_concept`, `period` and
`time_basis`, and two conditions:

- `conditions.basis`: `static`, `post_behavioural`, `forecast` or `outturn`;
- `conditions.program`: a slug for what is costed: the programmes or taxes whose change the
  figure counts (`thirty_hours`, `both_schemes`, or `ny_dependent_exemption_ny_state_income_tax`
  for a state tax expenditure beside a net budget effect).

A money figure in a base year's prices has `conditions.prices: real` and `conditions.price_base`
naming the calendar year (`2025`) or financial year (`2025-26`). If a source leaves the
base year unstated, use `prices: unstated` on the claim. Absent `prices` means cash.
When `conditions.fy` names a fiscal year, `period` is its end year and `time_basis` is
`fiscal_year`. Each estimate is stated in PolicyEngine's own orientation for its metric; when the
results file prints it the other way round (a cost as a positive number), the estimate carries
`sign: -1` and a `sign_basis`. The `conditions.sign_convention` of a change metric must say that
same orientation, in one of the wordings listed under [the claims](#the-claims).

An estimate that a rerun replaced moves to `superseded_estimates` with `superseded_on`, and stays
on the scorecard as history. History must measure the same quantity, including the
multi-year window and aggregation. Each historical `computed_at` must identify a distinct
instant before the current estimate's timestamp. `superseded_on` must be on or after
the date the old result was computed in UTC. Ingest stores timestamps in UTC so results
sort chronologically.

A household calculator, which computes figures for the household a reader describes and
publishes no fixed estimate, is still searched: it declares `"calculator": {"reason": "..."}`
and may pin no estimates, its searches record `results_pins: []`, and every claim found says
in `pe_missing` that the calculator publishes no aggregate.

### The search

`data/comparables/producers.json` lists the producers for each country. A search logs every
producer whose `added` date is on or before the search date, with one of:

- `found`: the claim keys it found;
- `none_found` requires at least one query with two or more words or at least eight characters,
  even when pages were checked.
- `found_not_staged`: a comparable exists but its primary cannot be read (harvest rule 8), so the
  note says what it is and the pages it was seen on;
- `not_applicable`: only when the producer's `applies_to` excludes the analysis's scope (the
  Scottish Fiscal Commission for a UK-wide analysis, state fiscal notes for a federal one).

The searches are in date order, and each is dated on a real day that is no later than today and
no earlier than the country's producer list. Their kinds follow the analysis's life:

| Kind | When |
|---|---|
| `prepublish` | The first search, on or before `published` |
| `backfill` | The first search of an analysis already published, on or after `published` |
| `reharvest` | A later search, after `published` and after the first search |
| `prepromotion` | A later search before a push, after `published` and after the first search |

Each search records `results_pins`, the results files it compared (`repo@commit:sha256`; `python
-m scorecard_db.comparables pins <source>` prints them). The latest search's pins are the
estimates' current pins: a new results file needs a new search. A search may cite only results
computed by its date in UTC. List each pin once. A repository, commit and path identify
one file digest, and a field in that file has one value across estimates. Repeated-character
SHA-256 placeholders, reserved example or test hosts, localhost and empty URL fragments
are rejected. Reviewers still open the links and verify the hashes.

`open_search` and `academic` are on every list: a comparable from a producer not on the list
when the search ran is found under them and keeps its producer's own slug as `source`. A claim
from a producer listed on that date is logged under that producer's entry.
`source` is never `open_search`, `academic` or
`policyengine`. When an open search keeps finding one producer, add it to the list with a `why`
(the first search added DfE this way).

### The claims

Staged under the harvest rules (`sources/harvest-uk-ab2025-2026-09-24/README.md`), checked
mechanically where they can be:

- **Verbatim values.** `value_raw` is one number as printed, and `value` is it under a registered
  `normalization`; the validator parses one back to the other, for a chart reading too. `quote`
  must print the whole number with its sign and scale, except for a chart reading, whose quote
  must not print it with the other sign. A currency or percentage must fit `unit_concept`, and a
  printed percentage point is never a percent. When a money figure has no scale of its own and the
  quote gives one in a label ("£ million", "$ in billions", "[Billions of Dollars]"),
  `normalization` uses it. A label that gives only a currency must fit too. A claim is never
  re-signed. Part of a longer number is refused: "10" from "10 000", or the "1" of "1 in 4".
- **Plain print only.** `scorecard_db/printed.py` reads a figure where each mark has one meaning:
  a minus sign touching the number (or its currency), the words "minus" and "negative", and a
  scale after the number (`m`, `bn`, `bln`, `%`, `ppts`, an uppercase `B` or `T`), and an exponent
  (`6.1e-05`). It never guesses at the rest: brackets (an accounting negative, or an aside), a
  spaced dash or an em dash (a minus, a range or punctuation), a number in words, a fraction,
  pence, basis points, a unit such as `pw`, a footnote joined to the scale, a number that could be
  a year, three-digit cells in a row that could be one number ("165 166 167"). For those the claim
  states how the figure reads:

  ```json
  "value_raw": "(£434m)",
  "reading": {"value": "-£434m", "reason": "The table prints costs in brackets, as its notes say."}
  ```

  A reading may state the sign or the scale, and give a fraction or a number in words, pence or
  basis points as a decimal ("half a million" as "0.5 million", "45p" as "£0.45"). A proportion is
  one figure: "1 in 4" is 0.25 or 25%, and "one in 15" is 0.0667 or 6.67%. "No households" is 0. A
  reading may not change the number, or a sign, scale or currency the quote prints for it, and it is
  refused where the quote prints the figure plainly. `check` marks every reading, and the database
  keeps it with the publication.
- **Sign conventions.** A change metric's `conditions.sign_convention` is `positive = ` and one of
  the wordings in `CONVENTIONS` (`scorecard_db/comparables.py`), such as "yield to the Exchequer",
  "cost to the Exchequer", "increase in poverty" or "gain to households". For a compared claim
  the list is closed, and the error message gives the wordings for the metric. To add one, add it there and to
  `scorecard_db/signs.py`. A note may follow in brackets or after a comma, colon or semicolon, to
  say where the convention comes from. It may not turn the convention round or name someone else:
  on a compared claim the validator refuses "cost (reduction)", "cost (to households)", "yield (a cost to the
  Exchequer)" and "sign reversed", and `check` prints both conventions in full. An
  uncompared claim may use the producer's own words, and `check` marks any that a comparison would
  refuse. If the convention has a `negative = ` leg, it must be a
  listed wording for the other direction, or "the reverse".
- **Chart readings.** For `value_kind: approx_chart_reading`, name a chart or figure in
  `publication.locator` and explain the method in `note`, for example interpolation
  between gridlines or reading coordinates from a vector file. A table locator is ineligible.
  When the caption prints the figure itself, its sign, scale and currency must agree.
- **Repeated figures.** When claims from one publication share a quote and `value_raw`,
  use distinct `publication.locator` entries for distinct rows or passages. For repeated
  numbers in the same row, name distinct `source_column` entries and quote each occurrence.
  If one printed value serves multiple claims, add `shared_value_reason` to each reuse
  after the first and explain why in at least ten characters.
- **The same identity as an estimate**: `metric`, `unit_concept`, `period`, `time_basis`,
  `conditions.basis`, `conditions.program` and `conditions.prices` (`cash` when absent, `real`,
  or `unstated` when the producer does not say), with matching `conditions.price_base` for
  real prices and the same `conditions.fy` rule. For a distributional or poverty figure it also
  includes what the statistic is and whom it covers: `statistic` (`mean` when absent),
  `income_concept`, `equivalisation`, `poverty_measure`, `poverty_line`, `poverty_line_anchor`,
  `population` and `subgroup`. A claim or estimate for one place names it in
  `conditions.geography`; case and spacing don't matter, and an empty label is refused. A claim
  for one nation or state is set beside a wider estimate, with a
  cited mismatch; it need not be compared. The basis is
  one word; a fuller account of it goes in `conditions.basis_note`. A claim whose producer does
  not say whether it allows for behaviour has basis `unstated`: it is never the same quantity as
  an estimate, so it can only sit beside one with a stated mismatch.
- **Registered vocabulary** for `metric` and `unit_concept`, or `null` with a proposal (such a
  claim is staged but waits for its vocabulary decision before it reaches the database).
  Use `proposed_metric` or `proposed_unit` only for new vocabulary.
- **Named baselines**: `baseline_policy` is a label in `scorecard_db/baselines.py`, or null for
  current law. The label `current_law` and null are equivalent. A world in `analysis.json`
  may name its `baseline` the same way. Two keys with identical definitions
  refer to the same world. A policy can have separate definitions for different scopes.
- **Attribution and benchmark class.** Only a producer's own estimate (`attribution: own`) is
  compared. An administrative level is calibration material and belongs in a producer-level
  source, where `relationships.py` assigns it.
- **Primaries, hashed**: `publication.primary_sha256` is a line in `manifest.jsonl`, and
  `publication.date` is no later than the day the claim was found.
- **Ranges**: a printed range is two claims, `value_kind` `range_low` and `range_high`, sharing a
  `conditions.range_group`, the same publication, identity, orientation and `compare_to` (a range
  between percentiles of one distribution differs in `statistic`). One quote prints the two values
  as a range: "£1–3bn", "£1bn to £3bn", "between £1bn and £3bn", "ranging from £1bn to £3bn". When
  the scale is printed once ("£1–3bn"), both bounds use its `normalization`. "From £1bn to £3bn" may
  be a change, and "£1bn and £3bn" or "£1bn or £3bn" may be two figures. For those, and for the ends
  of a source's own scenarios or confidence interval, one bound carries a `range_reason` of 20 or
  more characters that says how the source gives them as one estimate; `check` marks it. A `point`
  or `central` claim cannot take one end of a printed range: stage both ends, or say in
  `range_reason` why the source gives one figure. A one-sided figure ("over £1 billion") is
  `lower_bound` or `upper_bound`, set beside an estimate and never compared with one. A multi-year
  figure carries its full `conditions.window` as `YYYY-YYYY` (for example `2026-2035`) and its
  `conditions.window_kind` (`total` or `annual_average`). For financial years the window gives end
  years: 2026-27 to 2030-31 is `2027-2031`. A claim for a window total uses `value_kind:
  cumulative`, a bound, an end of a range or `approx_chart_reading`, never `point` or `central`.
  When it is compared, its estimate is a total for the same window. A one-sided bound is never
  compared. The final year stays in `period` for sorting, and the database and feeds carry both
  window bounds. Multi-year figures use `time_basis: annual` or `time_basis: fiscal_year`. An `FY`
  prefix requires the fiscal-year basis. Reserve `conditions.fy` for a single fiscal year; a window
  such as `2027-28` is refused as one. The scorecard claim ID uses the normalized window and the
  time basis. Publication metadata retains the window as written.

### The comparison

A claim either names the PolicyEngine estimate it is compared with (`compare_to`), or says in
`pe_missing` why there is none.

- A compared claim has the estimate's full identity and baseline, and is the producer's own. When
  other estimates are the same quantity (variants of one figure) and the claim is within the
  threshold of the one it names but not of another, `compare_to.reason` says why that one is its
  counterpart. If the claim and its estimate name the same place, an estimate that names another is
  not a variant. When a claim and its estimate score different policy worlds,
  `compare_to.across_worlds` gives the reason the quantities match and its basis, and the comparison
  is `constructed`, not `comparable`.
- An uncompared claim that has an estimate near it names that estimate in `nearest_estimate`. Near
  figures share a period and any named metric and unit. A multi-year figure also needs the same
  window, time basis, and aggregation. An estimate also counts as near if it differs in one thing
  only, such as the period, metric or unit. The fields that date a figure count as one thing, and so
  do its price fields. A different policy world or baseline is not counted at all, so filing a claim
  under another world does not hide it. A claim keeps its source's own period: the year it covers,
  else the year of its prices or rates, else the year it was published. One that is not near may
  still name an estimate of the same metric and unit for another year, unless either is a window
  total. So may one that is near only estimates of other policies. An annotation with status
  `concept_mismatch` (or `pe_gap`) explains the difference and cites its basis. The scorecard
  displays the two figures beside each other with the mismatch label and without a calculated gap. A
  claim that measures the same quantity as any estimate, for the same place, must be compared with
  it.

The gap is PolicyEngine's value over the external value, minus one, with the external value in
PolicyEngine's orientation (`signs.py`; an unsigned level compares absolute values). A
nonzero estimate against a published zero is over any threshold, and so is any pair whose signs
disagree. A range is over only when the estimate lies outside it by more than the threshold,
measured from the nearer bound.

### The threshold

`data/comparables/policy.json` `gap_threshold`, 0.25 by default and always below 1, so that a
sign disagreement is always over it. A gap of exactly the threshold is within it. A compared
claim whose absolute gap exceeds it needs an annotation with `explains_gap: true`: its `cause`,
and a `basis` that is one of:

- a GitHub issue or pull request URL;
- engine metadata, as a GitHub blob pinned to a commit or a file in this repository;
- a document or a measured diagnostic, as a URL with a path or a file in this repository.

This is the scorecard's existing rule against fabricated mechanisms: a cause that cannot cite one
of those does not ship. A miss is allowed; an unexplained one is not.

A comparable that a search after publication finds (`backfill`, `reharvest` or `prepromotion`)
may instead carry a `pending` annotation naming the `tracking_issue` opened for the owner.
An unresolved difference in scope can also remain pending when the claim sits beside its nearest
estimate. That pairing carries no calculated gap. The index counts the pending finding and blocks
promotion until it is resolved. Nothing found before publication can be pending.

### The database

`scorecard_db/ingest_analysis_comparables.py` (build step `analysis_comparables`) puts every
record on the scorecard. Claims are held out (another producer's estimate is a comparator, never
a calibration target), with `conditions.analysis` naming the analysis. Each claim's result is:

- for a compared claim, the analysis's own figure with its record's status (a pending gap shows
  as `comparable` or `constructed`, with an annotation naming its tracking issue);
- for a claim beside its nearest estimate, that estimate's figure, labelled with the mismatch;
- for any other claim, none.

A superseded estimate adds a history result. Lanes `analysis-comparables-uk` and
`analysis-comparables-us` show the tally.

## The index and the app-v2 record

`python -m scorecard_db.comparables index` writes `data/comparables/index.json`, keyed by
directory. The index labels an unannotated claim with no PolicyEngine counterpart as
`concept_mismatch`. Its `pe_missing` reason explains the absence of a gap or database result.
The app-v2 gate is designed to read it from this repository's public main branch.
The block to paste into the analysis's apps.json or
posts.json entry is printed by:

```bash
PYTHONPATH=. python -m scorecard_db.comparables record analysis-uk-<slug>
```

It cites the record's latest search; `--search-date` and `--search-kind` pick another. A revised
analysis returning to the site cites the new search its results were compared in.

```json
"comparables": {
  "status": "reviewed",
  "scorecardSource": "analysis-uk-<slug>",
  "searchDate": "2026-10-21",
  "searchKind": "prepublish",
  "producersSearched": ["academic", "centax", "..."],
  "found": 20,
  "searchLog": "https://github.com/PolicyEngine/policyengine-scorecard/blob/main/sources/analysis-uk-<slug>/search_log.json"
}
```

A post that publishes no estimate (an event, an announcement) declares
`{"status": "no_estimate", "reason": "..."}` instead. That is allowed only for a post tagged as
one of those kinds (`org`, `event`, `giving`, `conferences`, `year-in-review`, `april-fools`) and
no analysis tag; an app never declares it.

## Re-harvest support

```bash
# analyses in supported countries published in the window, and whether each has a record
PYTHONPATH=. python -m scorecard_db.comparables due --apps apps.json --posts posts.json
# what a re-harvest found since a date, and its gaps over the threshold
PYTHONPATH=. python -m scorecard_db.comparables report analysis-uk-<slug> --since 2026-10-26
```

`report` runs on a record whose only errors are gaps not yet explained, listing those errors on
stderr; any other error refuses the record. An unbounded gap appears as `null` in the numeric
field and sets `gap_unbounded` or `group_gap_unbounded` in the JSON output.
