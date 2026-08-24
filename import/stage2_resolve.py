"""
Stage 2 -- Resolve.

Maps every distinct TVDB show id from shows_raw.csv to a TMDB tv id via
TMDB's /find endpoint (external_source=tvdb_id). Network-only stage;
does no reconciliation of episode numbering (that's Stage 3).

Resumable by design: every response is cached to disk under
import/cache/tmdb_find/{tvdb_id}.json before being used, keyed only by
tvdb_id, so re-running costs nothing for ids already resolved (or
already known to have failed) in a prior run. Delete a specific cache
file to force a retry of just that id.

Rate limiting: TMDB's v3 API has no hard published per-second cap for a
standard key today, but we self-limit to ~35 req/s with a small sleep to
be polite and resilient to transient 429s, with exponential backoff on
429/5xx.

Output:
  import/intermediate/resolution_map.csv   -- tvdb_id, tmdb_id, name, tmdb_name, status
  import/intermediate/resolution_failures.md
"""
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).parent))

RAW = Path(__file__).parent / "raw"
INTER = Path(__file__).parent / "intermediate"
CACHE = Path(__file__).parent / "cache" / "tmdb_find"
CACHE.mkdir(parents=True, exist_ok=True)

TMDB_BASE = "https://api.themoviedb.org/3"
REQUEST_DELAY_SEC = 0.03  # ~33 req/s


def load_env():
    env_path = Path(__file__).parent.parent / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def log(msg):
    print(f"[stage2] {msg}")


def find_by_tvdb_id(session, api_key, tvdb_id):
    cache_file = CACHE / f"{tvdb_id}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text())

    url = f"{TMDB_BASE}/find/{tvdb_id}"
    params = {"api_key": api_key, "external_source": "tvdb_id"}

    backoff = 1.0
    for attempt in range(6):
        resp = session.get(url, params=params, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            cache_file.write_text(json.dumps(data))
            time.sleep(REQUEST_DELAY_SEC)
            return data
        if resp.status_code == 429 or resp.status_code >= 500:
            wait = float(resp.headers.get("Retry-After", backoff))
            log(f"  tvdb_id={tvdb_id} got {resp.status_code}, backing off {wait:.1f}s "
                f"(attempt {attempt + 1}/6)")
            time.sleep(wait)
            backoff *= 2
            continue
        # 4xx other than 429 -- not retryable, cache the failure shape
        data = {"error": True, "status_code": resp.status_code, "body": resp.text[:500]}
        cache_file.write_text(json.dumps(data))
        return data

    data = {"error": True, "status_code": "exhausted_retries"}
    cache_file.write_text(json.dumps(data))
    return data


def search_suggestions(session, api_key, name, cache_subdir):
    """Text-search TMDB tv + movie for a failed show, as manual-review aid only.
    Never auto-selected -- purely a suggestion list in the failure report."""
    cache_dir = CACHE.parent / cache_subdir
    cache_dir.mkdir(parents=True, exist_ok=True)
    safe_key = "".join(c if c.isalnum() else "_" for c in name)[:80]
    cache_file = cache_dir / f"{safe_key}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text())

    out = {"tv": [], "movie": []}
    for kind in ("tv", "movie"):
        resp = session.get(f"{TMDB_BASE}/search/{kind}",
                            params={"api_key": api_key, "query": name}, timeout=15)
        time.sleep(REQUEST_DELAY_SEC)
        if resp.status_code == 200:
            results = resp.json().get("results", [])[:3]
            key = "name" if kind == "tv" else "title"
            date_key = "first_air_date" if kind == "tv" else "release_date"
            out[kind] = [
                {"tmdb_id": r["id"], "title": r.get(key), "date": r.get(date_key)}
                for r in results
            ]
    cache_file.write_text(json.dumps(out))
    return out


def resolve_movies(session, api_key):
    """The 6 watched movies have no TVDB/any id in the export -- only title +
    release_date. Resolve by /search/movie, requiring the release year to match
    within 1 year for an auto-accept; otherwise leave for manual review, same
    'never guess' policy as the show resolution above."""
    movies = pd.read_csv(INTER / "watch_events_movies.csv")
    distinct = movies[["movie_name", "release_date"]].drop_duplicates()

    rows = []
    for _, m in distinct.iterrows():
        name = m["movie_name"]
        year = pd.to_datetime(m["release_date"]).year if pd.notna(m["release_date"]) else None
        cache_file = CACHE.parent / "tmdb_movie_search" / f"{name}.json"
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        if cache_file.exists():
            data = json.loads(cache_file.read_text())
        else:
            resp = session.get(f"{TMDB_BASE}/search/movie",
                                params={"api_key": api_key, "query": name}, timeout=15)
            time.sleep(REQUEST_DELAY_SEC)
            data = resp.json() if resp.status_code == 200 else {"results": []}
            cache_file.write_text(json.dumps(data))

        results = data.get("results", [])
        match = None
        for r in results:
            r_year = pd.to_datetime(r.get("release_date")).year if r.get("release_date") else None
            if year and r_year and abs(r_year - year) <= 1:
                match = r
                break
        rows.append({
            "movie_name": name, "export_release_date": m["release_date"],
            "tmdb_id": match["id"] if match else None,
            "tmdb_title": match["title"] if match else None,
            "status": "resolved" if match else "needs_manual_review",
            "top_candidates": "; ".join(
                f"{r['id']}:{r['title']}({r.get('release_date')})" for r in results[:3]
            ),
        })
    return pd.DataFrame(rows)


def main():
    load_env()
    api_key = os.environ.get("TMDB_API_KEY")
    if not api_key:
        log("ERROR: TMDB_API_KEY not set in .env")
        sys.exit(1)

    shows = pd.read_csv(INTER / "shows_raw.csv")
    tvdb_ids = shows["tvdb_show_id"].dropna().astype(int).unique()
    log(f"resolving {len(tvdb_ids)} distinct TVDB show ids "
        f"({sum(1 for i in tvdb_ids if (CACHE / f'{i}.json').exists())} already cached)")

    session = requests.Session()
    rows = []
    for i, tvdb_id in enumerate(sorted(tvdb_ids), 1):
        data = find_by_tvdb_id(session, api_key, int(tvdb_id))
        name = shows.loc[shows["tvdb_show_id"] == tvdb_id, "name"].iloc[0]

        if data.get("error"):
            rows.append({
                "tvdb_show_id": tvdb_id, "export_name": name,
                "tmdb_id": None, "tmdb_name": None, "tmdb_first_air_date": None,
                "status": f"error:{data.get('status_code')}",
            })
        else:
            tv_results = data.get("tv_results", [])
            if not tv_results:
                rows.append({
                    "tvdb_show_id": tvdb_id, "export_name": name,
                    "tmdb_id": None, "tmdb_name": None, "tmdb_first_air_date": None,
                    "status": "no_match",
                })
            else:
                if len(tv_results) > 1:
                    log(f"  tvdb_id={tvdb_id} ({name}): {len(tv_results)} tv_results, "
                        f"taking first")
                t = tv_results[0]
                rows.append({
                    "tvdb_show_id": tvdb_id, "export_name": name,
                    "tmdb_id": t["id"], "tmdb_name": t.get("name"),
                    "tmdb_first_air_date": t.get("first_air_date"),
                    "status": "resolved",
                })

        if i % 25 == 0 or i == len(tvdb_ids):
            log(f"  {i}/{len(tvdb_ids)} processed")

    result = pd.DataFrame(rows)
    result.to_csv(INTER / "resolution_map.csv", index=False)

    resolved = result[result["status"] == "resolved"]
    failed = result[result["status"] != "resolved"]

    log(f"resolved: {len(resolved)}/{len(result)} ({len(resolved) / len(result):.1%})")
    log(f"failed: {len(failed)}")

    lines = ["# Stage 2 resolution failures\n",
             f"{len(failed)} of {len(result)} TVDB show ids failed to resolve to a TMDB tv id.\n",
             "Per build spec section 5, nothing is guessed here -- these need manual lookup "
             "(or acceptance as unresolvable) before Stage 3/4.\n",
             "**Trap to avoid:** for several of these ids, TMDB's `/find` endpoint returns hits "
             "in `tv_episode_results` (not `tv_results`) that look plausible at a glance but are "
             "unrelated shows -- e.g. tvdb_id 265684 (\"Berserk - The Golden Age Arc\") comes back "
             "with an episode of the British sitcom *Last of the Summer Wine*. This happens because "
             "TVDB ids are not namespaced by entity type, and some of these old/legacy ids collide "
             "with an unrelated episode id in TMDB's external-id table. Never treat a "
             "`tv_episode_results` hit as a series match -- this importer ignores that field "
             "entirely and ids below must be resolved by title search + human judgement instead.\n"]
    if len(failed):
        log(f"fetching title-search suggestions for {len(failed)} failures...")
        session = requests.Session()
        for _, row in failed.iterrows():
            name = row["export_name"]
            lines.append(f"\n### tvdb_id {row['tvdb_show_id']} -- \"{name}\" ({row['status']})\n")
            if pd.isna(name):
                lines.append("_(no name available in any source file -- cannot text-search; "
                              "resolve by TVDB id lookup manually)_\n")
                continue
            sugg = search_suggestions(session, api_key, str(name), "cache/tmdb_search")
            if sugg["tv"]:
                lines.append("TV candidates:")
                for c in sugg["tv"]:
                    lines.append(f"- tmdb_id={c['tmdb_id']}  \"{c['title']}\"  ({c['date']})")
            if sugg["movie"]:
                lines.append("\nMovie candidates:")
                for c in sugg["movie"]:
                    lines.append(f"- tmdb_id={c['tmdb_id']}  \"{c['title']}\"  ({c['date']})")
            if not sugg["tv"] and not sugg["movie"]:
                lines.append("_(no title-search candidates either)_")
    else:
        lines.append("None.")
    (INTER / "resolution_failures.md").write_text("\n".join(lines), encoding="utf-8")

    log("resolving the 6 watched movies...")
    movie_resolution = resolve_movies(session, api_key)
    movie_resolution.to_csv(INTER / "movie_resolution.csv", index=False)
    log(f"movies resolved: {(movie_resolution['status'] == 'resolved').sum()}/{len(movie_resolution)}")
    print(movie_resolution.to_string())

    log("done.")


if __name__ == "__main__":
    main()
