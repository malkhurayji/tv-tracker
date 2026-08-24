"""
Stage 1 -- Extract.

Reads the raw GDPR export CSVs and produces normalized, network-free
intermediate files for the rest of the pipeline:

  import/intermediate/shows_raw.csv
  import/intermediate/watch_events_episodes.csv
  import/intermediate/watch_events_movies.csv
  import/intermediate/follow_raw.csv
  import/intermediate/ratings_raw.csv
  import/intermediate/discrepancy_report.md
  import/intermediate/stage1_summary.json

Design notes (learned by inspecting the actual export, not assumed from
the spec):

- v2's `key` column tags row type: "watch-episode-*" (7382 rows, one per
  distinct episode ever marked seen), "rewatch-episode-*" (2 rows, legacy/
  redundant with rewatched_episode.csv), "user-series-*" (263 rows, per-
  series follow state), and the single "tracking-stats" aggregate row.
- Within v2, `episode_id` (a TVDB episode id) is unique per watch-episode
  row -- it is a far more reliable identity key than
  (series_id, season_number, episode_number, watch_date), which the spec
  suggested. That triple is NOT reliable: 23 rows across two shows share
  episode_number == 0 with several different episode_ids at the exact
  same created_at (an early-2016 bulk-mark quirk, predating the
  `bulk_type` column). We dedup on episode_id instead, which has zero
  collisions in the real data.
- `rewatched_episode.csv` (3 rows) is the clean, authoritative source for
  rewatches: it carries episode_id + show name + a repeat count (`cpt`).
  v1's 3 "rewatch"/"rewatch_count" rows and v2's 2 "rewatch-episode" rows
  are redundant partial duplicates of the exact same 3 events (verified
  by season/episode number match) and are not used as a separate source.
- v1 "watch"/movie rows: only 6 rows, not 22. The spec's "22 movie
  entries" figure counts every v1 row with entity_type == 'movie' across
  watch (6), follow (11), and towatch (5) types combined -- only the 6
  "watch" rows are actual watched movies; follow/towatch are backlog
  state we don't have a schema slot for and skip.
- v1 timestamps: `watch_date` is *seconds* since epoch (only populated on
  "last-episode-watched" summary rows, which we don't import); `created_at`
  is an ordinary datetime string and is what we use as the watched_at for
  v1-sourced events. v2's `followed_at` and the `watch_date` inside the
  `most_recent_ep_watched` Go-map are *microseconds* since epoch -- the
  two formats coexist across files exactly as the spec warned.
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common import parse_go_flat_map, to_nullable_int  # noqa: E402

RAW = Path(__file__).parent / "raw"
OUT = Path(__file__).parent / "intermediate"
OUT.mkdir(exist_ok=True)


def log(msg):
    print(f"[stage1] {msg}")


def load_v2():
    df = pd.read_csv(RAW / "tracking-prod-records-v2.csv", dtype=str)
    df["created_at"] = pd.to_datetime(df["created_at"], errors="coerce")
    df["updated_at"] = pd.to_datetime(df["updated_at"], errors="coerce")

    def ptype(k):
        if pd.isna(k):
            return "unknown"
        if k == "tracking-stats":
            return "tracking-stats"
        if k.startswith("watch-episode-"):
            return "watch-episode"
        if k.startswith("rewatch-episode-"):
            return "rewatch-episode"
        if k.startswith("user-series-"):
            return "user-series"
        return "other"

    df["ptype"] = df["key"].map(ptype)
    return df


def load_v1():
    df = pd.read_csv(RAW / "tracking-prod-records.csv", dtype=str)
    df["created_at"] = pd.to_datetime(df["created_at"], errors="coerce")
    return df


def extract_v2_watch_episodes(v2):
    we = v2[v2["ptype"] == "watch-episode"].copy()
    we["episode_id"] = to_nullable_int(we["episode_id"])
    we["s_id"] = to_nullable_int(we["s_id"])
    we["season_number"] = to_nullable_int(we["season_number"])
    we["episode_number"] = to_nullable_int(we["episode_number"])
    we["runtime"] = to_nullable_int(we["runtime"])
    we["is_special"] = we["is_special"].fillna("false").str.lower().eq("true")

    out = pd.DataFrame({
        "tvdb_show_id": we["s_id"],
        "tvdb_episode_id": we["episode_id"],
        "series_name": we["series_name"],
        "season_number": we["season_number"],
        "episode_number": we["episode_number"],
        "watched_at": we["created_at"],
        "rewatch_index": 0,
        "runtime_sec": we["runtime"],
        "is_special": we["is_special"],
        "bulk_type": we["bulk_type"],
        "source": "v2",
    })
    dupes = out.duplicated("tvdb_episode_id", keep=False)
    if dupes.any():
        log(f"WARNING: {dupes.sum()} duplicate episode_id rows within v2 watch-episode "
            f"(unexpected -- inspect manually)")
    return out


def extract_v1_watch_episodes(v1, already_episode_ids):
    ep = v1[(v1["type"] == "watch") & (v1["entity_type"] == "episode")].copy()
    ep["episode_id"] = to_nullable_int(ep["episode_id"])
    ep["series_id"] = to_nullable_int(ep["series_id"])
    ep["season_number"] = to_nullable_int(ep["season_number"])
    ep["episode_number"] = to_nullable_int(ep["episode_number"])
    ep["runtime"] = to_nullable_int(ep["runtime"])

    backfill = ep[~ep["episode_id"].isin(already_episode_ids)].copy()
    log(f"v1 watch/episode rows: {len(ep)} total, {len(backfill)} not already covered by v2 "
        f"(backfilled), {len(ep) - len(backfill)} already present in v2 (skipped)")

    out = pd.DataFrame({
        "tvdb_show_id": backfill["series_id"],
        "tvdb_episode_id": backfill["episode_id"],
        "series_name": backfill["series_name"],
        "season_number": backfill["season_number"],
        "episode_number": backfill["episode_number"],
        "watched_at": backfill["created_at"],
        "rewatch_index": 0,
        "runtime_sec": backfill["runtime"],
        "is_special": False,
        "bulk_type": backfill["bulk_type"],
        "source": "v1",
    })
    return out


def extract_v1_watch_movies(v1):
    mv = v1[(v1["type"] == "watch") & (v1["entity_type"] == "movie")].copy()
    mv["runtime"] = to_nullable_int(mv["runtime"])
    mv["release_date"] = pd.to_datetime(mv["release_date"], errors="coerce")
    out = pd.DataFrame({
        "movie_name": mv["movie_name"],
        "release_date": mv["release_date"],
        "watched_at": mv["created_at"],
        "runtime_sec": mv["runtime"],
        "rewatch_index": 0,
        "source": "v1",
    })
    return out


def apply_rewatches(episode_events):
    rw = pd.read_csv(RAW / "rewatched_episode.csv", dtype=str)
    rw["episode_id"] = to_nullable_int(rw["episode_id"])
    rw["cpt"] = to_nullable_int(rw["cpt"])
    rw["created_at"] = pd.to_datetime(rw["created_at"], errors="coerce")

    extra_rows = []
    unmatched = []
    for _, row in rw.iterrows():
        base = episode_events[episode_events["tvdb_episode_id"] == row["episode_id"]]
        if base.empty:
            unmatched.append(row.to_dict())
            continue
        base_row = base.iloc[0]
        cpt = int(row["cpt"]) if pd.notna(row["cpt"]) else 1
        for idx in range(1, cpt + 1):
            extra_rows.append({
                "tvdb_show_id": base_row["tvdb_show_id"],
                "tvdb_episode_id": row["episode_id"],
                "series_name": row["tv_show_name"],
                "season_number": base_row["season_number"],
                "episode_number": base_row["episode_number"],
                "watched_at": row["created_at"],
                "rewatch_index": idx,
                "runtime_sec": base_row["runtime_sec"],
                "is_special": base_row["is_special"],
                "bulk_type": None,
                "source": "rewatched_episode.csv",
            })

    if unmatched:
        log(f"WARNING: {len(unmatched)} rewatch(es) in rewatched_episode.csv had no matching "
            f"base watch event -- these need manual review")
    if extra_rows:
        episode_events = pd.concat(
            [episode_events, pd.DataFrame(extra_rows)], ignore_index=True
        )
    log(f"rewatched_episode.csv: {len(rw)} rewatch record(s) -> {len(extra_rows)} extra watch "
        f"row(s) added, {len(unmatched)} unmatched")
    return episode_events, unmatched


def build_shows_raw(v2, v1):
    us = v2[v2["ptype"] == "user-series"].copy()
    us["s_id"] = to_nullable_int(us["s_id"])
    us["is_followed"] = us["is_followed"].fillna("false").astype(str).str.lower().eq("true")
    us["is_archived"] = us["is_archived"].fillna("false").astype(str).str.lower().eq("true")
    us["is_for_later"] = us["is_for_later"].fillna("false").astype(str).str.lower().eq("true")
    from common import us_epoch_to_dt
    us["followed_at_dt"] = us["followed_at"].map(
        lambda v: us_epoch_to_dt(v) if pd.notna(v) else pd.NaT
    )
    us["ep_watch_count"] = to_nullable_int(us["ep_watch_count"])

    ft = pd.read_csv(RAW / "followed_tv_show.csv", dtype=str)
    ft["tv_show_id"] = to_nullable_int(ft["tv_show_id"])
    ft["active_b"] = ft["active"].fillna("0") == "1"
    ft["archived_b"] = ft["archived"].fillna("0") == "1"
    ft["created_at_dt"] = pd.to_datetime(ft["created_at"], errors="coerce")
    ft["notification_type"] = to_nullable_int(ft["notification_type"])

    utsd = pd.read_csv(RAW / "user_tv_show_data.csv", dtype=str)
    utsd["tv_show_id"] = to_nullable_int(utsd["tv_show_id"])
    utsd["is_favorited_b"] = utsd["is_favorited"].fillna("0") == "1"
    utsd["nb_episodes_seen"] = to_nullable_int(utsd["nb_episodes_seen"])

    for_later = pd.read_csv(RAW / "user_show_special_status.csv", dtype=str)
    for_later["tv_show_id"] = to_nullable_int(for_later["tv_show_id"])
    for_later_ids = set(for_later.loc[for_later["status"] == "for_later", "tv_show_id"].dropna())

    v1ep = v1[(v1["type"] == "watch") & (v1["entity_type"] == "episode")].copy()
    v1ep["series_id"] = to_nullable_int(v1ep["series_id"])
    v1_series = v1ep[["series_id", "series_name"]].dropna().drop_duplicates("series_id")
    v1_series = v1_series.rename(columns={"series_id": "tvdb_show_id"})

    all_ids = set(us["s_id"].dropna()) | set(ft["tv_show_id"].dropna()) | \
        set(utsd["tv_show_id"].dropna()) | set(v1_series["tvdb_show_id"].dropna())

    rows = []
    for tvdb_id in sorted(all_ids):
        row = {"tvdb_show_id": tvdb_id}
        u = us[us["s_id"] == tvdb_id]
        f = ft[ft["tv_show_id"] == tvdb_id]
        t = utsd[utsd["tv_show_id"] == tvdb_id]
        v1s = v1_series[v1_series["tvdb_show_id"] == tvdb_id]

        name = None
        for src in (u, f, t, v1s):
            if not src.empty:
                cand = src.iloc[0].get("series_name")
                if pd.isna(cand):
                    cand = src.iloc[0].get("tv_show_name")
                if pd.notna(cand):
                    name = cand
                    break
        row["name"] = name

        row["in_v2_user_series"] = not u.empty
        row["in_followed_tv_show"] = not f.empty
        row["in_user_tv_show_data"] = not t.empty
        row["in_v1_watch"] = not v1s.empty

        if not u.empty:
            urow = u.iloc[0]
            row["is_followed"] = urow["is_followed"]
            row["is_archived"] = urow["is_archived"]
            row["is_for_later"] = urow["is_for_later"] or (tvdb_id in for_later_ids)
            row["followed_at"] = urow["followed_at_dt"]
            row["ep_watch_count_v2"] = urow["ep_watch_count"]
        elif not f.empty:
            frow = f.iloc[0]
            row["is_followed"] = bool(frow["active_b"])
            row["is_archived"] = bool(frow["archived_b"])
            row["is_for_later"] = tvdb_id in for_later_ids
            row["followed_at"] = frow["created_at_dt"]
            row["ep_watch_count_v2"] = pd.NA
        else:
            row["is_followed"] = not v1s.empty
            row["is_archived"] = False
            row["is_for_later"] = tvdb_id in for_later_ids
            row["followed_at"] = pd.NaT
            row["ep_watch_count_v2"] = pd.NA

        row["notification_enabled"] = (
            int(f.iloc[0]["notification_type"]) != 0 if not f.empty and pd.notna(f.iloc[0]["notification_type"]) else True
        )
        row["is_favorited"] = bool(t.iloc[0]["is_favorited_b"]) if not t.empty else False
        row["nb_episodes_seen_utsd"] = t.iloc[0]["nb_episodes_seen"] if not t.empty else pd.NA

        rows.append(row)

    return pd.DataFrame(rows), us, ft, utsd, v1_series


def cross_check_most_recent(v2):
    """Cross-check v2's most_recent_ep_watched Go-map against
    show_seen_episode_latest.csv, per the spec's call to actually parse
    the Go-map rather than skip it."""
    us = v2[v2["ptype"] == "user-series"].copy()
    us["s_id"] = to_nullable_int(us["s_id"])
    parsed = us["most_recent_ep_watched"].map(parse_go_flat_map)
    us["mrew_ep_id"] = parsed.map(lambda d: d.get("ep_id"))
    us["mrew_ep_id"] = us["mrew_ep_id"].map(
        lambda v: int(round(float(v))) if v not in (None, "") and pd.notna(v) else pd.NA
    )

    latest = pd.read_csv(RAW / "show_seen_episode_latest.csv", dtype=str)
    latest = latest[["tv_show_id", "episode_id"]].rename(columns={"episode_id": "latest_episode_id"})
    latest["tv_show_id"] = to_nullable_int(latest["tv_show_id"])
    latest["latest_episode_id"] = to_nullable_int(latest["latest_episode_id"])

    merged = us[["s_id", "series_name", "mrew_ep_id"]].merge(
        latest, left_on="s_id", right_on="tv_show_id", how="inner"
    )
    mismatches = merged[merged["mrew_ep_id"] != merged["latest_episode_id"]]
    match_rate = 1 - len(mismatches) / len(merged) if len(merged) else None
    return {
        "compared_shows": int(len(merged)),
        "mismatches": int(len(mismatches)),
        "match_rate": match_rate,
    }


def write_discrepancy_report(shows_raw, v1_series_ids, v2_series_ids, followed_ids, mrew_check):
    lines = []
    lines.append("# Source discrepancy report (Stage 1)\n")
    lines.append("Per build spec 4.4: three sources disagree on how many shows exist. "
                  "This is a factual report, not a resolution -- nothing here is auto-fixed.\n")
    lines.append(f"- v1 (`tracking-prod-records.csv`, watch/episode rows): **{len(v1_series_ids)}** distinct series\n")
    lines.append(f"- v2 (`tracking-prod-records-v2.csv`, user-series rows): **{len(v2_series_ids)}** distinct series\n")
    lines.append(f"- `followed_tv_show.csv`: **{len(followed_ids)}** distinct series\n")

    in_all = v1_series_ids & v2_series_ids & followed_ids
    only_v2_not_followed = v2_series_ids - followed_ids
    only_followed_not_v2 = followed_ids - v2_series_ids
    only_v1_not_v2 = v1_series_ids - v2_series_ids

    lines.append(f"\n- In all three sources: **{len(in_all)}**")
    lines.append(f"- In v2 but not in `followed_tv_show.csv` ({len(only_v2_not_followed)}): "
                  f"followed pre-2015 export or later unfollowed after v1 was last updated, "
                  f"or added/removed between the two exports' snapshot times. Confirmed against "
                  f"data: these are exactly the v2 `user-series` rows whose `s_id` has no row in "
                  f"`followed_tv_show.csv` at all -- not a flag mismatch.")
    lines.append(f"- In `followed_tv_show.csv` but not in v2 ({len(only_followed_not_v2)}): "
                  f"followed but with zero recorded watch/state activity in v2's authoritative "
                  f"tracking table -- likely followed but never actually watched.")
    lines.append(f"- In v1 but not in v2 ({len(only_v1_not_v2)}): watched under v1 but the "
                  f"series-level state row is absent from v2 -- likely unfollowed/deleted between "
                  f"the v1 cutoff (Aug 2021) and the v2 export.")

    lines.append("\n## Shows in v2 but not in followed_tv_show.csv\n")
    sub = shows_raw[shows_raw["tvdb_show_id"].isin(only_v2_not_followed)]
    lines.append(sub[["tvdb_show_id", "name"]].to_markdown(index=False))

    lines.append("\n\n## Shows in followed_tv_show.csv but not in v2\n")
    sub = shows_raw[shows_raw["tvdb_show_id"].isin(only_followed_not_v2)]
    lines.append(sub[["tvdb_show_id", "name"]].to_markdown(index=False))

    lines.append("\n\n## Shows in v1 (watched) but not in v2\n")
    sub = shows_raw[shows_raw["tvdb_show_id"].isin(only_v1_not_v2)]
    lines.append(sub[["tvdb_show_id", "name"]].to_markdown(index=False))

    lines.append(
        f"\n\n## Cross-check: v2 `most_recent_ep_watched` vs `show_seen_episode_latest.csv`\n\n"
        f"Parsed the Go-map `most_recent_ep_watched` field (see `common.parse_go_flat_map`) and "
        f"compared its `ep_id` against `show_seen_episode_latest.csv` for the {mrew_check['compared_shows']} "
        f"shows present in both. Mismatches: {mrew_check['mismatches']} "
        f"(match rate: {mrew_check['match_rate']:.1%}).\n"
    )

    lines.append("\n\n## Same show tracked under two different TVDB IDs\n\n"
                  "Detected by grouping `shows_raw` on a normalized name and flagging groups with "
                  "more than one distinct `tvdb_show_id`. These are the same real-world show split "
                  "across two show records because TVDB (or the export) assigned it a different ID "
                  "at different times -- not a coincidence of two differently-named shows. Each pair "
                  "needs a manual decision in Stage 3/4 about which episodes to merge under which id; "
                  "nothing here is merged automatically.\n")
    name_norm = shows_raw["name"].astype(str).str.strip().str.lower()
    dup_names = name_norm[name_norm.duplicated(keep=False)]
    if len(dup_names):
        dup_groups = shows_raw[name_norm.isin(dup_names)].copy()
        dup_groups["_norm"] = name_norm[name_norm.isin(dup_names)]
        for norm_name, grp in dup_groups.groupby("_norm"):
            if grp["tvdb_show_id"].nunique() > 1:
                lines.append(f"\n**{grp.iloc[0]['name']}**\n")
                lines.append(grp[["tvdb_show_id", "in_v2_user_series", "in_followed_tv_show",
                                   "in_user_tv_show_data", "in_v1_watch"]].to_markdown(index=False))
    else:
        lines.append("\nNone found.\n")

    lines.append(
        "\n## Note on `user_statistics.csv`\n\n"
        "The spec calls this out as a sanity-check source. In this export it reports "
        "`nb_shows_followed=268` (a **fourth**, different number from the 141/261/234 above) and "
        "`nb_episodes_watched=0`. The zero strongly suggests this particular aggregate field was "
        "never populated/maintained server-side and should not be trusted as a cross-check target -- "
        "Stage 4 will cross-check the episode total against it anyway per spec, but this number's "
        "unreliability should be flagged in that output rather than treated as ground truth.\n"
    )

    (OUT / "discrepancy_report.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    log("loading v2 records...")
    v2 = load_v2()
    log("loading v1 records...")
    v1 = load_v1()

    log("extracting v2 watch-episode events...")
    v2_events = extract_v2_watch_episodes(v2)

    log("backfilling v1 watch-episode events not covered by v2...")
    v1_events = extract_v1_watch_episodes(v1, set(v2_events["tvdb_episode_id"].dropna()))

    episode_events = pd.concat([v2_events, v1_events], ignore_index=True)

    log("applying rewatches from rewatched_episode.csv...")
    episode_events, unmatched_rewatches = apply_rewatches(episode_events)

    log("extracting v1 movie watch events...")
    movie_events = extract_v1_watch_movies(v1)

    log("building shows_raw (union of v1/v2/followed_tv_show/user_tv_show_data)...")
    shows_raw, us, ft, utsd, v1_series = build_shows_raw(v2, v1)

    log("cross-checking most_recent_ep_watched Go-map against show_seen_episode_latest.csv...")
    mrew_check = cross_check_most_recent(v2)

    write_discrepancy_report(
        shows_raw,
        set(v1_series["tvdb_show_id"].dropna()),
        set(us["s_id"].dropna()),
        set(ft["tv_show_id"].dropna()),
        mrew_check,
    )

    # --- ratings (dormant), carried through as raw rows for Stage 4 to load verbatim ---
    ep_votes = pd.read_csv(RAW / "ratings-prod-episode_votes.csv", dtype=str)
    ep_votes["episode_id"] = to_nullable_int(ep_votes["episode_id"])
    ep_votes["value"] = ep_votes["vote_key"].str.extract(r"-(\d+)$")[0]
    show_rate = pd.read_csv(RAW / "tv_show_rate.csv", dtype=str)
    show_rate["tv_show_id"] = to_nullable_int(show_rate["tv_show_id"])
    ratings_raw = pd.concat([
        pd.DataFrame({
            "entity_type": "episode",
            "tvdb_id": ep_votes["episode_id"],
            "value": ep_votes["value"],
        }),
        pd.DataFrame({
            "entity_type": "show",
            "tvdb_id": show_rate["tv_show_id"],
            "value": show_rate["rating"],
        }),
    ], ignore_index=True)

    # --- write intermediate files ---
    shows_raw.to_csv(OUT / "shows_raw.csv", index=False)
    episode_events.to_csv(OUT / "watch_events_episodes.csv", index=False)
    movie_events.to_csv(OUT / "watch_events_movies.csv", index=False)
    ratings_raw.to_csv(OUT / "ratings_raw.csv", index=False)

    summary = {
        "shows_raw": len(shows_raw),
        "episode_watch_events": len(episode_events),
        "episode_watch_events_from_v2": int((episode_events["source"] == "v2").sum()),
        "episode_watch_events_from_v1_backfill": int((episode_events["source"] == "v1").sum()),
        "episode_watch_events_from_rewatch": int((episode_events["source"] == "rewatched_episode.csv").sum()),
        "movie_watch_events": len(movie_events),
        "unmatched_rewatches": len(unmatched_rewatches),
        "distinct_tvdb_show_ids_in_episode_events": int(episode_events["tvdb_show_id"].nunique()),
        "most_recent_ep_watched_cross_check": mrew_check,
    }
    (OUT / "stage1_summary.json").write_text(json.dumps(summary, indent=2, default=str))

    log("done. Summary:")
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
