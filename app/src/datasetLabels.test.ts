import { describe, expect, test } from "bun:test";
import { datasetLabel } from "./datasetLabels";

describe("result dataset labels", () => {
  test("a national result carries no dataset tag", () => {
    expect(datasetLabel({})).toBeNull();
  });

  test("an ACS-local result says it ran on a state's slice", () => {
    const label = datasetLabel({ dataset: "acs_local" });
    expect(label?.label).toBe("state slice of ACS-local");
    expect(label?.title).toContain("state report");
    expect(label?.title).toContain("not on the release's national dataset");
  });
});
