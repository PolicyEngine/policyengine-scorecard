import type { ReleaseResult } from "./types";

/** Short label and explanation for a result's non-national dataset. */
export const DATASET_LABELS: Record<
  NonNullable<ReleaseResult["dataset"]>,
  { label: string; title: string }
> = {
  acs_local: {
    label: "state slice of ACS-local",
    title:
      "Scored on this state's households in the ACS local-area release, the dataset a PolicyEngine state report runs on, not on the release's national dataset. A state claim's latest value is its newest result of this kind.",
  },
};

export function datasetLabel(
  res: Pick<ReleaseResult, "dataset">,
): { label: string; title: string } | null {
  return res.dataset ? DATASET_LABELS[res.dataset] : null;
}
