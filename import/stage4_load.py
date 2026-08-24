"""
Stage 4 -- Load.

Runs only against the review file as it currently stands: rows in
episode_mapping_review.csv with approved_season/approved_episode filled
in (or skip=1) are honored; anything still blank is left out of the load
and reported, never guessed. Re-runnable -- always loads into a fresh
schema (existing DB file at the target path is overwritten after a
confirmation-free rebuild, since this is a one-user local import tool
driven from versioned intermediate files, not a migration).

Before writing to SQLite, fills out the episode table for every
canonical show with its *full* season/episode list from TMDB (Stage 3
only fetched the seasons the export's watch history touched, which is
enough for reconciliation but not enough for Up Next/Calendar over
unwatched future episodes) -- reuses Stage 3's TMDB caches.

Usage:
  python stage4_load.py [--db ../data/tvtime.db]
"""
import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).parent))

RAW = Path(__file__).parent / "raw"
INTER = Path(__file__).parent / "intermediate"
CACHE_TV = Path(__file__).parent / "cache" / "tmdb_tv"
CACHE_SEASON = Path(__file__).parent / "cache" / "tmdb_season"
CACHE_MOVIE = Path(__file__).parent / "cache" / "tmdb_movie"
CACHE_MOVIE.mkdir(parents=True, exist_ok=True)
SCHEMA = Path(__file__).parent.parent / "db" / "schema.sql"
TMDB_BASE = "https://api.themoviedb.org/3"
REQUEST_DELAY_SEC = 0.03


def log(msg):
    print(f"[stage4] {msg}")


def load_env():
    env_path = Path(__file__).parent.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def get_json(session, api_key, url, cache_file):
    if cache_file.exists():
        return json.loads(cache_file.read_text())
    backoff = 1.0
    for attempt in range(6):
        resp = session.get(url, params={"api_key": api_key}, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            cache_file.write_text(json.dumps(data))
            time.sleep(REQUEST_DELAY_SEC)
            return data
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(float(resp.headers.get("Retry-After", backoff)))
            backoff *= 2
            continue
        data = {"error": True, "status_code": resp.status_code}
        cache_file.write_text(json.dumps(data))
        return data
    return {"error": True, "status_code": "exhausted_retries"}


def fetch_full_episode_lists(session, api_key, show_metadata):
    """Extend Stage 3's per-season cache to every season TMDB lists for each
    show (not just seasons the export's watch history touched)."""
    log("fetching full season/episode lists for all canonical shows...")
    all_episodes = {}  # tmdb_id -> list of episode dicts
    for i, row in show_metadata.iterrows():
        tmdb_id = int(row["tmdb_id"])
        details = get_json(session, api_key, f"{TMDB_BASE}/tv/{tmdb_id}",
                            CACHE_TV / f"{tmdb_id}.json")
        if details.get("error"):
            continue
        eps = []
        for s in details.get("seasons", []):
            sn = s["season_number"]
            sdata = get_json(session, api_key, f"{TMDB_BASE}/tv/{tmdb_id}/season/{sn}",
                              CACHE_SEASON / f"{tmdb_id}_{sn}.json")
            if sdata.get("error"):
                continue
            for e in sdata.get("episodes", []):
                eps.append({
                    "season_number": sn,
                    "episode_number": e["episode_number"],
                    "title": e.get("name"),
                    "air_date": e.get("air_date"),
                    "runtime": e.get("runtime"),
                    "is_special": sn == 0,
                })
        all_episodes[tmdb_id] = eps
        if (i + 1) % 25 == 0:
            log(f"  {i + 1}/{len(show_metadata)} shows' full episode lists fetched")
    return all_episodes


def fetch_movie_details(session, api_key, movie_resolution):
    details_by_tmdb_id = {}
    for _, row in movie_resolution.iterrows():
        if row["status"] != "resolved":
            continue
        tmdb_id = int(row["tmdb_id"])
        d = get_json(session, api_key, f"{TMDB_BASE}/movie/{tmdb_id}",
                      CACHE_MOVIE / f"{tmdb_id}.json")
        if not d.get("error"):
            details_by_tmdb_id[tmdb_id] = d
    return details_by_tmdb_id


def pick_canonical_tvdb_id(member_ids, shows_raw):
    sub = shows_raw[shows_raw["tvdb_show_id"].isin(member_ids)]
    active = sub[sub["in_v2_user_series"] == True]  # noqa: E712
    if len(active):
        return int(active.iloc[0]["tvdb_show_id"])
    return int(member_ids[0])


def build_follow_row(member_ids, shows_raw):
    sub = shows_raw[shows_raw["tvdb_show_id"].isin(member_ids)]
    active = sub[sub["in_v2_user_series"] == True]  # noqa: E712
    best = active.iloc[0] if len(active) else sub.iloc[0]
    return {
        "followed_at": best.get("followed_at"),
        "is_archived": bool(best.get("is_archived")) if pd.notna(best.get("is_archived")) else False,
        "is_for_later": bool(best.get("is_for_later")) if pd.notna(best.get("is_for_later")) else False,
        "notification_enabled": bool(best.get("notification_enabled")) if pd.notna(best.get("notification_enabled")) else True,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(Path(__file__).parent.parent / "data" / "tvtime.db"))
    args = parser.parse_args()

    load_env()
    api_key = os.environ.get("TMDB_API_KEY")
    if not api_key:
        log("ERROR: TMDB_API_KEY not set")
        sys.exit(1)

    show_metadata = pd.read_csv(INTER / "show_metadata.csv")
    shows_raw = pd.read_csv(INTER / "shows_raw.csv")
    clean = pd.read_csv(INTER / "episode_mapping_clean.csv")
    review = pd.read_csv(INTER / "episode_mapping_review.csv")
    movie_events = pd.read_csv(INTER / "watch_events_movies.csv")
    movie_resolution = pd.read_csv(INTER / "movie_resolution.csv")
    ratings_raw = pd.read_csv(INTER / "ratings_raw.csv")
    merge_groups_text = (INTER / "merge_groups.md").read_text(encoding="utf-8")

    manual_overrides_path = Path(__file__).parent / "manual_overrides.csv"
    manual_overrides = pd.read_csv(manual_overrides_path) if manual_overrides_path.exists() else \
        pd.DataFrame(columns=["tvdb_show_id", "decision"])
    manually_dropped_ids = set(manual_overrides.loc[manual_overrides["decision"] == "drop", "tvdb_show_id"])

    movie_additions_path = Path(__file__).parent / "manual_movie_additions.csv"
    if movie_additions_path.exists():
        additions = pd.read_csv(movie_additions_path)
        movie_events = pd.concat([
            movie_events,
            pd.DataFrame({
                "movie_name": additions["movie_name"], "release_date": pd.NaT,
                "watched_at": additions["watched_at"], "runtime_sec": pd.NA,
                "rewatch_index": 0, "source": additions["source"],
            }),
        ], ignore_index=True)
        movie_resolution = pd.concat([
            movie_resolution,
            pd.DataFrame({
                "movie_name": additions["movie_name"], "export_release_date": pd.NaT,
                "tmdb_id": additions["tmdb_id"], "tmdb_title": additions["tmdb_title"],
                "status": "resolved", "top_candidates": "",
            }),
        ], ignore_index=True)
        log(f"manual_movie_additions.csv: {len(additions)} reclassified show->movie watch events added")

    session = requests.Session()
    full_episodes = fetch_full_episode_lists(session, api_key, show_metadata)
    movie_details = fetch_movie_details(session, api_key, movie_resolution)

    skipped_review = review[review["skip"] == 1]
    approved_review = review[
        (review["skip"] == 1) |
        (review["approved_season"].notna() & review["approved_episode"].notna())
    ]
    pending_review = review[~review.index.isin(approved_review.index)]
    log(f"episode_mapping_review.csv: {len(approved_review)} rows approved/skip-marked "
        f"({len(skipped_review)} explicitly skipped), {len(pending_review)} still pending "
        f"-- pending rows will NOT be loaded")

    db_path = Path(args.db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA.read_text())
    cur = conn.cursor()

    tvdb_to_show_id = {}
    show_id_to_tmdb = {}
    n_shows = 0
    for _, row in show_metadata.iterrows():
        tmdb_id = int(row["tmdb_id"])
        member_ids = [int(float(x)) for x in str(row["tvdb_ids"]).split(";")]
        canonical_tvdb = pick_canonical_tvdb_id(member_ids, shows_raw)
        cur.execute(
            "INSERT INTO show (tmdb_id, tvdb_id, title, status, first_aired, poster_path, "
            "runtime, is_anime, genres, resolution_status) VALUES (?,?,?,?,?,?,?,?,?,'resolved')",
            (tmdb_id, canonical_tvdb, row["title"], row["status"], row["first_aired"],
             row["poster_path"], row["runtime"] if pd.notna(row["runtime"]) else None,
             int(bool(row["is_anime"])), row.get("genres") if pd.notna(row.get("genres")) else None)
        )
        show_id = cur.lastrowid
        n_shows += 1
        for tvdb_id in member_ids:
            tvdb_to_show_id[tvdb_id] = show_id
        show_id_to_tmdb[show_id] = tmdb_id

        follow = build_follow_row(member_ids, shows_raw)
        cur.execute(
            "INSERT INTO follow (show_id, followed_at, is_archived, is_for_later, "
            "notification_enabled) VALUES (?,?,?,?,?)",
            (show_id, follow["followed_at"], int(follow["is_archived"]),
             int(follow["is_for_later"]), int(follow["notification_enabled"]))
        )

    log(f"inserted {n_shows} shows + follow rows")

    tvdb_ep_to_local = {}
    n_episodes = 0
    for show_id, tmdb_id in show_id_to_tmdb.items():
        for ep in full_episodes.get(tmdb_id, []):
            cur.execute(
                "INSERT OR IGNORE INTO episode (show_id, season_number, episode_number, "
                "title, air_date, runtime, is_special) VALUES (?,?,?,?,?,?,?)",
                (show_id, ep["season_number"], ep["episode_number"], ep["title"],
                 ep["air_date"], ep["runtime"], int(ep["is_special"]))
            )
            n_episodes += 1
    log(f"inserted {n_episodes} episodes")

    def local_episode_id(show_id, season_number, episode_number):
        cur.execute(
            "SELECT id FROM episode WHERE show_id=? AND season_number=? AND episode_number=?",
            (show_id, season_number, episode_number)
        )
        r = cur.fetchone()
        return r[0] if r else None

    n_watch, n_watch_skipped = 0, 0
    for _, ev in clean.iterrows():
        show_id = tvdb_to_show_id.get(int(ev["tvdb_show_id"]))
        if show_id is None:
            n_watch_skipped += 1
            continue
        ep_id = local_episode_id(show_id, int(ev["season_number"]), int(ev["episode_number"]))
        if ep_id is None:
            n_watch_skipped += 1
            continue
        if pd.notna(ev.get("tvdb_episode_id")):
            tvdb_ep_to_local[int(ev["tvdb_episode_id"])] = ep_id
        cur.execute(
            "INSERT INTO watch (episode_id, watched_at, rewatch_index, source) VALUES (?,?,?,?)",
            (ep_id, ev["watched_at"], int(ev["rewatch_index"]), ev["source"])
        )
        n_watch += 1

    for _, ev in approved_review.iterrows():
        if ev["skip"] == 1:
            continue
        show_id = tvdb_to_show_id.get(int(ev["tvdb_show_id"]))
        if show_id is None:
            n_watch_skipped += 1
            continue
        ep_id = local_episode_id(show_id, int(ev["approved_season"]), int(ev["approved_episode"]))
        if ep_id is None:
            n_watch_skipped += 1
            continue
        if pd.notna(ev.get("tvdb_episode_id")):
            tvdb_ep_to_local[int(ev["tvdb_episode_id"])] = ep_id
        cur.execute(
            "INSERT INTO watch (episode_id, watched_at, rewatch_index, source) VALUES (?,?,?,?)",
            (ep_id, ev["watched_at"], 0, "manual_review_approved")
        )
        n_watch += 1

    log(f"inserted {n_watch} episode watch rows, {n_watch_skipped} skipped "
        f"(show/episode not loadable)")

    n_movies, n_movie_watch = 0, 0
    for _, mv_res in movie_resolution.iterrows():
        if mv_res["status"] != "resolved":
            continue
        tmdb_id = int(mv_res["tmdb_id"])
        details = movie_details.get(tmdb_id, {})
        genre_names = ", ".join(g["name"] for g in details.get("genres", []))
        cur.execute(
            "INSERT OR IGNORE INTO movie (tmdb_id, title, release_date, runtime, poster_path, genres) "
            "VALUES (?,?,?,?,?,?)",
            (tmdb_id, details.get("title", mv_res["tmdb_title"]), details.get("release_date"),
             details.get("runtime"), details.get("poster_path"), genre_names)
        )
        cur.execute("SELECT id FROM movie WHERE tmdb_id=?", (tmdb_id,))
        movie_id = cur.fetchone()[0]
        n_movies += 1

        watches = movie_events[movie_events["movie_name"] == mv_res["movie_name"]]
        for _, w in watches.iterrows():
            cur.execute(
                "INSERT INTO watch (movie_id, watched_at, rewatch_index, source) VALUES (?,?,?,?)",
                (movie_id, w["watched_at"], int(w["rewatch_index"]), w["source"])
            )
            n_movie_watch += 1
    log(f"inserted {n_movies} movies, {n_movie_watch} movie watch rows")

    n_ratings, n_ratings_skipped = 0, 0
    for _, r in ratings_raw.iterrows():
        if pd.isna(r["tvdb_id"]) or pd.isna(r["value"]):
            continue
        if r["entity_type"] == "show":
            show_id = tvdb_to_show_id.get(int(r["tvdb_id"]))
            if show_id is None:
                n_ratings_skipped += 1
                continue
            cur.execute("INSERT INTO rating (entity_type, entity_id, value) VALUES ('show',?,?)",
                        (show_id, float(r["value"])))
            n_ratings += 1
        else:
            ep_local = tvdb_ep_to_local.get(int(r["tvdb_id"]))
            if ep_local is None:
                n_ratings_skipped += 1
                continue
            cur.execute("INSERT INTO rating (entity_type, entity_id, value) VALUES ('episode',?,?)",
                        (ep_local, float(r["value"])))
            n_ratings += 1
    log(f"inserted {n_ratings} ratings (dormant), {n_ratings_skipped} skipped (entity not loaded)")

    conn.commit()

    # --- cross-check against user_statistics.csv (spec 5, Stage 4) ---
    us = pd.read_csv(RAW / "user_statistics.csv")
    reported_episodes = int(us.iloc[0]["nb_episodes_watched"])
    cur.execute("SELECT COUNT(*) FROM watch WHERE episode_id IS NOT NULL")
    loaded_episode_watches = cur.fetchone()[0]
    stage1_episode_events = json.loads((INTER / "stage1_summary.json").read_text())["episode_watch_events"]

    resolution_map = pd.read_csv(INTER / "resolution_map.csv")
    all_events = pd.read_csv(INTER / "watch_events_episodes.csv")
    unresolved_show_ids = set(resolution_map[resolution_map["status"] != "resolved"]["tvdb_show_id"])
    still_loadable_via_merge = set(tvdb_to_show_id.keys())
    truly_unresolved_ids = unresolved_show_ids - still_loadable_via_merge
    events_dropped_by_decision = int(all_events["tvdb_show_id"].isin(
        truly_unresolved_ids & manually_dropped_ids
    ).sum())
    events_still_pending_no_decision = int(all_events["tvdb_show_id"].isin(
        truly_unresolved_ids - manually_dropped_ids
    ).sum())
    events_blocked_on_resolution = events_dropped_by_decision + events_still_pending_no_decision

    summary = [
        "# Stage 4 load summary\n",
        f"- shows loaded: {n_shows} (of {resolution_map_count(INTER)} total tvdb ids seen; "
        f"remainder blocked on Stage 2/3 manual resolution -- see resolution_failures.md, merge_groups.md)",
        f"- episodes loaded: {n_episodes}",
        f"- episode watch events loaded: {n_watch} ({n_watch_skipped} skipped: show/episode "
        f"not in loaded set)",
        f"- movies loaded: {n_movies}",
        f"- movie watch events loaded: {n_movie_watch}",
        f"- ratings loaded (dormant): {n_ratings} ({n_ratings_skipped} skipped)",
        f"- episode_mapping_review.csv rows still pending human approval (not loaded): "
        f"{len(pending_review)} across {pending_review['tvdb_show_id'].nunique() if len(pending_review) else 0} shows",
        f"- episode_mapping_review.csv rows explicitly skipped by decision (not loaded, not "
        f"pending -- a decision was made): {len(skipped_review)} across "
        f"{skipped_review['tvdb_show_id'].nunique() if len(skipped_review) else 0} shows",
        f"- episode watch events excluded because their show never resolved to a TMDB id "
        f"(not in review.csv either -- Stage 3 never processed them): {events_blocked_on_resolution} "
        f"across {len(truly_unresolved_ids)} shows, of which:",
        f"  - {events_dropped_by_decision} events across "
        f"{len(truly_unresolved_ids & manually_dropped_ids)} shows explicitly dropped by manual "
        f"review decision (manual_overrides.csv) -- expected, not an open question",
        f"  - {events_still_pending_no_decision} events across "
        f"{len(truly_unresolved_ids - manually_dropped_ids)} shows still awaiting a decision -- "
        f"see resolution_failures.md",
        "",
        f"## user_statistics.csv cross-check",
        f"user_statistics.csv reports nb_episodes_watched={reported_episodes}. Loaded "
        f"{loaded_episode_watches} episode-watch rows. As noted in Stage 1's discrepancy report, "
        f"this field appears unmaintained in the export (reports 0) and should not be treated as "
        f"ground truth; the meaningful cross-check is against Stage 1's extracted count: "
        f"{stage1_episode_events} extracted = {n_watch} loaded + {len(pending_review)} pending "
        f"review + {len(skipped_review)} explicitly skipped + {events_blocked_on_resolution} "
        f"blocked on show resolution "
        f"({n_watch + len(pending_review) + len(skipped_review) + events_blocked_on_resolution} "
        f"accounted for).",
    ]
    (INTER / "stage4_summary.md").write_text("\n".join(summary), encoding="utf-8")
    log("done. Wrote stage4_summary.md")
    print("\n".join(summary))

    conn.close()


def resolution_map_count(inter_dir):
    return len(pd.read_csv(inter_dir / "resolution_map.csv"))


if __name__ == "__main__":
    main()
