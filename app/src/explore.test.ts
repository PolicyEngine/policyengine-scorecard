import { describe, expect, test } from "bun:test";
import {
  fmtDifference,
  fmtExplore,
  measureHref,
  medianRatio,
  shareWithin,
  type ExploreRow,
} from "./explore";

const row = (over: Partial<ExploreRow>): ExploreRow => ({
  geography: "US",
  level: "nation",
  outside: 100,
  model: 110,
  difference: 10,
  ratio: 1.1,
  period: "2024",
  claim_ids: ["abc"],
  in_sample: false,
  ...over,
});

describe("fmtExplore", () => {
  test("rates, indexes, counts and money", () => {
    expect(fmtExplore(0.1386, "percent")).toBe("13.9%");
    expect(fmtExplore(0.4746, "index")).toBe("0.475");
    expect(fmtExplore(22196344, "count", "recipients")).toBe("22.20M");
    expect(fmtExplore(46441464735, "count", "total")).toBe("$46.4B");
    expect(fmtExplore(352.84, "count", "per_recipient")).toBe("$353");
    expect(fmtExplore(93151, "dollars")).toBe("$93.2k");
    expect(fmtExplore(null, "count")).toBe("—");
  });
});

describe("fmtDifference", () => {
  test("points for rates, per cent otherwise", () => {
    expect(fmtDifference(row({ outside: 0.129, model: 0.1386 }), "percent")).toBe(
      "+1.0 pp",
    );
    expect(fmtDifference(row({ outside: 200, model: 100 }), "count")).toBe("−50%");
    expect(fmtDifference(row({ outside: 0 }), "count")).toBe("—");
  });
});

describe("summaries", () => {
  const rows = [
    row({ level: "state", ratio: 0.8 }),
    row({ level: "state", ratio: 1.05 }),
    row({ level: "state", ratio: 1.2 }),
    row({ level: "district", ratio: null }),
  ];
  test("median ratio by level", () => {
    expect(medianRatio(rows, "state")).toBe(1.05);
    expect(medianRatio(rows, "district")).toBeNull();
  });
  test("share within ten per cent", () => {
    expect(shareWithin(rows, "state")).toBeCloseTo(1 / 3);
    expect(shareWithin(rows, "nation")).toBeNull();
  });
});

test("measure links are stable", () => {
  expect(measureHref("https://www.policyengine.org", "gini")).toBe(
    "https://www.policyengine.org/scorecard?view=explore&measure=gini",
  );
});
