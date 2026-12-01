import { useMemo, useState } from "react";
import {
  EXPLORE_STATUS_LABELS,
  fmtDifference,
  fmtExplore,
  medianRatio,
  nationRow,
  shareWithin,
  type ExploreComparison,
  type ExploreFeed,
  type ExploreLevel,
  type ExploreMeasure,
} from "../explore";
import { LabeledSelect, LinkButton, Panel, Provenance, Summary, Tag } from "./ui";

const LEVEL_LABELS: Record<ExploreLevel, string> = {
  nation: "Nation",
  state: "States",
  district: "Districts",
};

const linkClass = "text-primary underline-offset-4 hover:underline";

function Links({ links }: { links: { label: string; href: string }[] }) {
  return (
    <>
      {links.map((l, i) => (
        <span key={l.href}>
          {i > 0 && ", "}
          <a className={linkClass} href={l.href} target="_blank" rel="noreferrer">
            {l.label}
          </a>
        </span>
      ))}
    </>
  );
}

/** Tracking links for a measure: its known gaps, else the scorecard issue. */
function Tracking({ m, issue }: { m: ExploreMeasure; issue: string }) {
  const links = m.gaps.flatMap((g) => g.links);
  if (links.length === 0)
    return (
      <a className={linkClass} href={issue} target="_blank" rel="noreferrer">
        scorecard#275
      </a>
    );
  const seen = new Set<string>();
  return <Links links={links.filter((l) => !seen.has(l.href) && seen.add(l.href))} />;
}

/** The overview: one line per comparison, at the nation where published. */
function MeasureTable({
  feed,
  onOpen,
}: {
  feed: ExploreFeed;
  onOpen: (id: string) => void;
}) {
  const th = "px-3 py-2 font-medium";
  const td = "px-3 py-2 align-top";
  return (
    <section className="overflow-x-auto rounded-lg border border-border bg-card">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-border bg-muted text-left text-xs text-muted-foreground">
            <th className={th}>Explore measure</th>
            <th className={th}>Outside figure</th>
            <th className={th + " text-right"}>PolicyEngine (2026)</th>
            <th className={th + " text-right"}>Outside</th>
            <th className={th + " text-right"}>Difference</th>
            <th className={th}>Status</th>
            <th className={th}>Tracking</th>
          </tr>
        </thead>
        <tbody>
          {feed.measures.map((m) => {
            const comps: (ExploreComparison | null)[] =
              m.comparisons.length > 0 ? m.comparisons : [null];
            return comps.map((c, i) => {
              const r = c ? (nationRow(c) ?? null) : null;
              const states = c ? c.rows.filter((x) => x.level === "state").length : 0;
              return (
                <tr
                  key={`${m.id}-${i}`}
                  className={
                    "border-b border-border " + (i === comps.length - 1 ? "" : "border-dashed")
                  }
                >
                  <td className={td + " whitespace-nowrap font-medium"}>
                    {i === 0 && (
                      <LinkButton className="text-left" onClick={() => onOpen(m.id)}>
                        {m.label}
                      </LinkButton>
                    )}
                  </td>
                  <td className={td + " text-muted-foreground"}>
                    {c ? (
                      <>
                        {c.name}
                        {!r && states > 0 && (
                          <span className="block text-[11px]">
                            no national figure; {states} States
                          </span>
                        )}
                      </>
                    ) : (
                      <span title={m.none_because}>None staged</span>
                    )}
                  </td>
                  <td className={td + " fig text-right"}>
                    {r ? fmtExplore(r.model, m.format, c?.kind) : ""}
                  </td>
                  <td className={td + " fig text-right"}>
                    {r ? fmtExplore(r.outside, m.format, c?.kind) : ""}
                    {r && (
                      <span className="block text-[11px] text-muted-foreground">
                        {r.period}
                      </span>
                    )}
                  </td>
                  <td className={td + " fig text-right"}>
                    {r ? fmtDifference(r, m.format) : ""}
                  </td>
                  <td className={td + " whitespace-nowrap"}>
                    {c ? (
                      <Tag tone={c.status === "concept_mismatch" ? "dashed" : "outline"}>
                        {EXPLORE_STATUS_LABELS[c.status]}
                      </Tag>
                    ) : (
                      <Tag tone="solid">No outside figure</Tag>
                    )}
                    {r?.in_sample && (
                      <Tag tone="dashed" className="ml-1" title="The series and year is a calibration target">
                        in sample
                      </Tag>
                    )}
                  </td>
                  <td className={td + " text-xs"}>
                    {i === 0 && <Tracking m={m} issue={feed.issue} />}
                  </td>
                </tr>
              );
            });
          })}
        </tbody>
      </table>
    </section>
  );
}

function ComparisonPanel({ m, c }: { m: ExploreMeasure; c: ExploreComparison }) {
  const levels = (["nation", "state", "district"] as ExploreLevel[]).filter((l) =>
    c.rows.some((r) => r.level === l),
  );
  const [level, setLevel] = useState<ExploreLevel>(
    levels.includes("state") ? "state" : levels[0],
  );
  const rows = c.rows.filter((r) => r.level === level);
  const median = medianRatio(c.rows, level);
  const within = shareWithin(c.rows, level);
  const th = "px-3 py-1.5 font-medium";
  const td = "px-3 py-1";
  return (
    <Panel
      title={c.name}
      description={
        <>
          <Tag tone={c.status === "concept_mismatch" ? "dashed" : "outline"}>
            {EXPLORE_STATUS_LABELS[c.status]}
          </Tag>{" "}
          {c.status_note}.{" "}
          {c.source.url ? (
            <a className={linkClass} href={c.source.url} target="_blank" rel="noreferrer">
              {c.source.title}
            </a>
          ) : (
            c.source.title
          )}
          {c.source.derived && ` (derived: ${c.source.derived} of two published figures)`}
          {!c.attached && " · formed in this view, not a stored PE result"}
        </>
      }
      action={
        levels.length > 1 ? (
          <LabeledSelect
            label="Level"
            value={level}
            onChange={(v) => setLevel(v as ExploreLevel)}
            options={levels.map((l) => ({ value: l, label: LEVEL_LABELS[l] }))}
          />
        ) : undefined
      }
    >
      {level !== "nation" && median !== null && (
        <p className="mb-2 text-xs text-muted-foreground">
          {LEVEL_LABELS[level]}: median ratio {median.toFixed(2)} · within ±10%:{" "}
          {within === null ? "—" : `${Math.round(within * 100)}%`} of {rows.length}
        </p>
      )}
      <div className="max-h-[28rem] overflow-auto rounded-md border border-border">
        <table className="w-full border-collapse text-sm">
          <thead className="sticky top-0">
            <tr className="border-b border-border bg-muted text-left text-xs text-muted-foreground">
              <th className={th}>Geography</th>
              <th className={th + " text-right"}>PolicyEngine (2026)</th>
              <th className={th + " text-right"}>Outside</th>
              <th className={th + " text-right"}>Difference</th>
              <th className={th}>Outside period</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.geography}-${r.period}`} className="border-b border-border">
                <td className={td + " fig"}>
                  {r.geography}
                  {r.in_sample && (
                    <Tag tone="dashed" className="ml-1" title="The series and year is a calibration target">
                      in sample
                    </Tag>
                  )}
                </td>
                <td className={td + " fig text-right"}>{fmtExplore(r.model, m.format, c.kind)}</td>
                <td className={td + " fig text-right"}>{fmtExplore(r.outside, m.format, c.kind)}</td>
                <td className={td + " fig text-right"}>{fmtDifference(r, m.format)}</td>
                <td className={td + " text-xs text-muted-foreground"}>
                  {r.period}
                  {r.other_result && (
                    <span className="block">
                      claim's own PE result: {fmtExplore(r.other_result.value, m.format, c.kind)} (
                      {r.other_result.bundle})
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function MeasureDetail({
  m,
  issue,
  onBack,
}: {
  m: ExploreMeasure;
  issue: string;
  onBack: () => void;
}) {
  return (
    <div className="space-y-4">
      <LinkButton onClick={onBack}>← All Explore measures</LinkButton>
      <Summary
        intro={
          <>
            <span className="font-medium text-foreground">{m.label}</span>.{" "}
            {m.comparisons.length === 0
              ? `No outside figure is staged: ${m.none_because}`
              : `${m.comparisons.length} outside figure${m.comparisons.length > 1 ? "s" : ""}, by geography.`}{" "}
            {m.unattached_claims}
          </>
        }
      >
        <div className="space-y-2 text-sm">
          <p className="font-medium">Known gaps</p>
          {m.gaps.length === 0 ? (
            <p className="text-muted-foreground">
              None recorded on the Explore page. Tracking:{" "}
              <a className={linkClass} href={issue} target="_blank" rel="noreferrer">
                scorecard#275
              </a>
              .
            </p>
          ) : (
            <ul className="list-disc space-y-1 pl-5 text-muted-foreground">
              {m.gaps.map((g) => (
                <li key={g.text}>
                  {g.text} <Links links={g.links} />
                </li>
              ))}
            </ul>
          )}
          {m.related && (
            <p className="text-muted-foreground">
              Related: <Links links={m.related} />
            </p>
          )}
        </div>
      </Summary>
      {m.comparisons.map((c) => (
        <ComparisonPanel key={c.name} m={m} c={c} />
      ))}
    </div>
  );
}

/** Only the Explore page's measures: model value, outside value, difference,
 *  status and tracking link, by nation, State and district. */
export function ExploreView({
  feed,
  measure,
  onMeasureChange,
}: {
  feed: ExploreFeed;
  measure: string | null;
  onMeasureChange: (id: string | null) => void;
}) {
  const open = useMemo(
    () => feed.measures.find((m) => m.id === measure) ?? null,
    [feed, measure],
  );
  const covered = feed.measures.filter((m) => m.comparisons.length > 0).length;
  const rows = feed.measures.reduce(
    (n, m) => n + m.comparisons.reduce((k, c) => k + c.rows.length, 0),
    0,
  );
  const r = feed.receipt;
  return (
    <div className="space-y-4">
      {open ? (
        <MeasureDetail m={open} issue={feed.issue} onBack={() => onMeasureChange(null)} />
      ) : (
        <>
          <Summary
            intro={
              <>
                The figures on PolicyEngine's{" "}
                <a className={linkClass} href="https://www.policyengine.org/us/explore">
                  Explore page
                </a>{" "}
                (2026, current law) beside outside estimates. Official numbers are
                comparators, not truth: a model that corrects survey underreporting
                should differ from survey-based figures. Each measure has a stable
                link: <span className="fig">?view=explore&amp;measure=&lt;id&gt;</span>.
              </>
            }
            figures={[
              {
                label: "Explore measures with an outside figure",
                value: `${covered} of ${feed.measures.length}`,
              },
              { label: "Geography rows compared", value: rows.toLocaleString() },
              {
                label: "PolicyEngine release",
                value: r.bundle,
                sub: r.model,
              },
            ]}
          />
          <MeasureTable feed={feed} onOpen={(id) => onMeasureChange(id)} />
        </>
      )}
      <Provenance
        items={[
          `data ${r.data}`,
          <a key="pr" className={linkClass} href={r.app_pull_request}>
            app PR
          </a>,
          `file sha256 ${r.file_sha256.slice(0, 12)}`,
          `app commit ${r.app_commit.slice(0, 7)}`,
          `updated ${feed.updated}`,
        ]}
      />
    </div>
  );
}
