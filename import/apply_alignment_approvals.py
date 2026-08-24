"""
Applies the per-show decisions in alignment_proposal_summary.csv to
episode_mapping_review.csv: for every show whose 'decision' column reads
'accept', copies that row's proposed_season/proposed_episode into
approved_season/approved_episode wherever a proposal exists (rows with
no proposal -- e.g. episodes past the end of TMDB's episode count --
stay unapproved and need individual attention regardless).

Idempotent and safe to re-run after editing either CSV by hand; only
touches rows for shows marked 'accept', leaves everything else as-is.
"""
import sys
from pathlib import Path

import pandas as pd

INTER = Path(__file__).parent / "intermediate"


def main():
    summary = pd.read_csv(INTER / "alignment_proposal_summary.csv")
    review = pd.read_csv(INTER / "episode_mapping_review.csv")

    accepted_tmdb_ids = set(summary.loc[summary["decision"] == "accept", "tmdb_id"])
    print(f"[apply] {len(accepted_tmdb_ids)}/{len(summary)} shows marked 'accept'")

    mask = review["tmdb_id"].isin(accepted_tmdb_ids) & review["proposed_season"].notna()
    n_before = review["approved_season"].notna().sum()
    review.loc[mask, "approved_season"] = review.loc[mask, "proposed_season"]
    review.loc[mask, "approved_episode"] = review.loc[mask, "proposed_episode"]
    n_after = review["approved_season"].notna().sum()

    still_open = review[
        review["tmdb_id"].isin(accepted_tmdb_ids) & review["approved_season"].isna()
    ]
    if len(still_open):
        print(f"[apply] NOTE: {len(still_open)} rows in accepted shows still have no proposal "
              f"(e.g. watched past TMDB's known episode count) and remain unapproved:")
        print(still_open[["show_name", "export_season", "export_episode", "reason"]]
              .to_string(index=False))

    review.to_csv(INTER / "episode_mapping_review.csv", index=False)
    print(f"[apply] approved_season/approved_episode filled for {n_after - n_before} rows "
          f"(episode_mapping_review.csv updated in place)")


if __name__ == "__main__":
    main()
