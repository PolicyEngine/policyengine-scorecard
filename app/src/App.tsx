import { useEffect, useMemo, useRef, useState } from "react";
import {
  PolicyEngineShell,
  getPolicyEngineFooterLinks,
  getPolicyEngineNavItems,
  getPolicyEngineUrl,
} from "@policyengine/ui-kit/layout";
import {
  SegmentedControl,
  Tabs,
  TabsList,
  TabsTrigger,
} from "@policyengine/ui-kit/primitives";
import type {
  Comparison,
  Country,
  LanesFeed,
  PopulationsFeed,
  Row,
} from "./types";
import { COUNTRY_LABELS, countryOf } from "./types";
import { bucketOf, type SpineBucket } from "./spine";
import { defaultFilters, restoreFilters, type Filters } from "./filters";
import { NavContext } from "./navigation";
import { COUNTERPART } from "./copy";
import { ComparisonTable } from "./components/ComparisonTable";
import { DivergenceBoard } from "./components/DivergenceBoard";
import { GapsView } from "./components/GapsView";
import { AboutView } from "./components/AboutView";
import { Overview } from "./components/Overview";
import { CountryEmptyState } from "./components/CountryEmptyState";
import { ReformValidationView } from "./components/ReformValidationView";
import { ExploreView } from "./components/ExploreView";
import type { ExploreFeed } from "./explore";
import {
  TABS,
  buildUrlQuery,
  parseUrlState,
  type TabId,
  type UrlState,
} from "./urlState";
import { claimCountry } from "./populations";
import { withBasePath } from "./basePath";

function initialUrlState(): UrlState {
  return parseUrlState(window.location.search);
}

/** A history entry's filters: those saved with it, under the comparison
 *  filters its URL carries (a shared link arrives with nothing saved). */
function entryFilters(saved: unknown, url: UrlState): Filters {
  return { ...restoreFilters(saved, url.country), ...url.filters };
}

/**
 * Write the view into the address bar. A new view or country is a new
 * history entry, so the browser's back button returns to the previous view;
 * a filter change or an opened claim on the same view only updates the
 * current entry. Each entry carries its filters, so back/forward restores
 * the exact table; the comparison filters and the open claim are also in
 * the query, so a copied link opens the same table or claim.
 */
function writeUrlState(
  country: Country,
  tab: TabId,
  filters: Filters,
  claim: string | null,
  measure: string | null,
  mode: "push" | "replace",
) {
  const query = buildUrlQuery(window.location.search, country, tab, {
    claim,
    filters,
    measure,
  });
  const url =
    (query ? `${window.location.pathname}?${query}` : window.location.pathname) +
    window.location.hash;
  if (mode === "push") window.history.pushState({ filters }, "", url);
  else window.history.replaceState({ filters }, "", url);
}

const COUNTRIES = Object.keys(COUNTRY_LABELS) as Country[];

const FLAGS: Record<Country, string> = {
  US: "🇺🇸",
  UK: "🇬🇧",
  BE: "🇧🇪",
  NZ: "🇳🇿",
};

export default function App() {
  const [data, setData] = useState<Comparison | null>(null);
  const [lanes, setLanes] = useState<LanesFeed | null>(null);
  const [populations, setPopulations] = useState<PopulationsFeed | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>(() => initialUrlState().tab);
  const [filters, setFilters] = useState<Filters>(() =>
    entryFilters(window.history.state?.filters, initialUrlState()),
  );
  const country = filters.country;
  // The open reform-validation claim (?claim=); null on every other view.
  const [claim, setClaim] = useState<string | null>(
    () => initialUrlState().claim ?? null,
  );
  // The open Explore measure (?measure=); null on every other view.
  const [measure, setMeasure] = useState<string | null>(
    () => initialUrlState().measure ?? null,
  );
  const [explore, setExplore] = useState<ExploreFeed | null>(null);

  // The view last written to the address bar (null before the first write),
  // and whether the pending render must replace the current entry: a render
  // from the back/forward buttons must not push a new entry on top of the
  // one just restored, and a claim link moved to its claim's country
  // corrects the entry it landed on.
  const written = useRef<{
    country: Country;
    tab: TabId;
    measure: string | null;
  } | null>(null);
  const replaceNext = useRef(false);

  useEffect(() => {
    const prev = written.current;
    // Opening or leaving an Explore measure is a new entry too, so the
    // back button returns from a measure to the list of measures.
    const sameView =
      prev?.country === country && prev?.tab === tab && prev?.measure === measure;
    writeUrlState(
      country,
      tab,
      filters,
      claim,
      measure,
      prev === null || sameView || replaceNext.current ? "replace" : "push",
    );
    written.current = { country, tab, measure };
    replaceNext.current = false;
  }, [country, tab, filters, claim, measure]);

  useEffect(() => {
    const onPopState = (e: PopStateEvent) => {
      const next = parseUrlState(window.location.search);
      replaceNext.current = true;
      setFilters(entryFilters(e.state?.filters, next));
      setTab(next.tab);
      setClaim(next.claim ?? null);
      setMeasure(next.measure ?? null);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    fetch(withBasePath("data/comparison.json"))
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then(setData)
      .catch((e) => setError(String(e)));
    fetch(withBasePath("data/lanes.json"))
      .then((r) => (r.ok ? r.json() : null))
      .then(setLanes)
      .catch(() => setLanes(null));
    fetch(withBasePath("data/explore.json"))
      .then((r) => (r.ok ? r.json() : null))
      .then(setExplore)
      .catch(() => setExplore(null));
    fetch(withBasePath("data/populations.json"))
      .then((r) => (r.ok ? r.json() : null))
      .then(setPopulations)
      .catch(() => setPopulations(null));
  }, []);

  // A claim link names the claim, not always its country: once the feed is
  // in, move to the claim's own country so its row can open.
  useEffect(() => {
    if (!populations || tab !== "validation" || claim === null) return;
    const owner = claimCountry(populations.rows, claim);
    if (owner && owner !== country) {
      replaceNext.current = true;
      setFilters(defaultFilters(owner));
    }
  }, [populations, tab, claim, country]);

  const buckets = useMemo(() => {
    if (!data) return new Map<Row, SpineBucket>();
    return new Map(data.rows.map((r) => [r, bucketOf(r)] as const));
  }, [data]);

  // Country-scoped view of the comparison: rows without a country key are
  // US-era exports (countryOf defaults them), so nothing is ever dropped.
  const scoped = useMemo(() => {
    if (!data) return null;
    return {
      ...data,
      rows: data.rows.filter((r) => countryOf(r) === country),
    };
  }, [data, country]);

  // Switching country resets row filters: geography codes, buckets and
  // subgroups don't carry across countries. Nor do claims.
  const selectCountry = (c: Country) => {
    setFilters(defaultFilters(c));
    setClaim(null);
  };

  const nav = useMemo(
    () => ({
      go: (next: TabId, patch?: Partial<Filters>) => {
        if (patch) setFilters((f) => ({ ...f, ...patch }));
        setTab(next);
        setClaim(null);
        setMeasure(null);
        window.scrollTo({ top: 0 });
      },
    }),
    [],
  );

  // The shared PolicyEngine header/footer only know the site countries;
  // BE and NZ instances borrow the US site chrome.
  const siteCountry = country === "UK" ? "uk" : "us";
  const hasRows = (scoped?.rows.length ?? 0) > 0;

  return (
    <NavContext.Provider value={nav}>
      <PolicyEngineShell
        country={siteCountry}
        mainClassName="bg-muted"
        headerProps={{
          navItems: getPolicyEngineNavItems(siteCountry),
          logoHref: getPolicyEngineUrl(siteCountry),
          countries: COUNTRIES.map((c) => ({
            id: c.toLowerCase(),
            label: COUNTRY_LABELS[c],
            flagEmoji: FLAGS[c],
          })),
          onCountryChange: (id) => selectCountry(id.toUpperCase() as Country),
        }}
        footerProps={{ links: getPolicyEngineFooterLinks(siteCountry) }}
      >
        <div className="border-b border-border bg-background">
          <div className="mx-auto max-w-[75rem] px-4 pt-6 sm:px-6">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <div>
                <h1 className="text-3xl font-bold tracking-tight">Scorecard</h1>
                <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
                  {COUNTERPART[country]}
                </p>
              </div>
              <div className="max-w-full overflow-x-auto">
                <SegmentedControl
                  value={country}
                  onValueChange={(v) => selectCountry(v as Country)}
                  options={COUNTRIES.map((c) => ({
                    value: c,
                    label: COUNTRY_LABELS[c],
                  }))}
                />
              </div>
            </div>
            <Tabs
              value={tab}
              onValueChange={(v) => nav.go(v as TabId)}
              className="mt-5"
            >
              <TabsList
                variant="line"
                className="h-auto w-full justify-start gap-1 overflow-x-auto"
                aria-label="Views"
              >
                {TABS.map((t) => (
                  <TabsTrigger
                    key={t.id}
                    value={t.id}
                    title={t.blurb}
                    className="flex-none px-3 pb-2"
                  >
                    {t.label}
                  </TabsTrigger>
                ))}
              </TabsList>
            </Tabs>
          </div>
        </div>

        <div className="mx-auto max-w-[75rem] px-4 py-6 sm:px-6">
          {error ? (
            <p className="text-sm text-destructive">
              Could not load data/comparison.json ({error}). Run the pipeline,
              then copy data into app/public/data/.
            </p>
          ) : !data || !scoped ? (
            <p className="text-sm text-muted-foreground">
              Loading comparison data…
            </p>
          ) : (
            <>
              {tab === "overview" && (
                <Overview
                  data={data}
                  scoped={scoped}
                  buckets={buckets}
                  lanes={lanes}
                  populations={populations}
                  country={country}
                />
              )}
              {tab === "scorecard" &&
                (hasRows ? (
                  <ComparisonTable
                    data={scoped}
                    buckets={buckets}
                    filters={filters}
                    setFilters={setFilters}
                  />
                ) : (
                  <CountryEmptyState country={country} lanes={lanes} />
                ))}
              {tab === "divergences" &&
                (hasRows ? (
                  <DivergenceBoard
                    data={scoped}
                    buckets={buckets}
                    country={country}
                  />
                ) : (
                  <CountryEmptyState country={country} lanes={lanes} />
                ))}
              {tab === "validation" &&
                (populations ? (
                  <ReformValidationView
                    key={country}
                    feed={populations}
                    country={country}
                    claim={claim}
                    onClaimChange={setClaim}
                  />
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No populations feed — run scorecard_db.export_populations,
                    then copy data into app/public/data/.
                  </p>
                ))}
              {tab === "explore" &&
                (country !== "US" ? (
                  <p className="text-sm text-muted-foreground">
                    The Explore page is US only. Switch to the United States.
                  </p>
                ) : explore ? (
                  <ExploreView
                    feed={explore}
                    measure={measure}
                    onMeasureChange={(id) => {
                      setMeasure(id);
                      window.scrollTo({ top: 0 });
                    }}
                  />
                ) : (
                  <p className="text-sm text-muted-foreground">
                    No Explore feed — run scorecard_db.export_explore, then copy
                    data into app/public/data/.
                  </p>
                ))}
              {tab === "gaps" &&
                (hasRows ? (
                  <GapsView data={scoped} />
                ) : (
                  <CountryEmptyState country={country} lanes={lanes} />
                ))}
              {tab === "about" && <AboutView data={data} />}
            </>
          )}
        </div>
      </PolicyEngineShell>
    </NavContext.Provider>
  );
}
