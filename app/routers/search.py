from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app import tmdb
from app.db import db_session

router = APIRouter(prefix="/api/search", tags=["search"])


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@router.get("")
async def search(q: str):
    results = await tmdb.search_multi(q)
    with db_session() as conn:
        known_show_ids = {
            r[0] for r in conn.execute("SELECT tmdb_id FROM show WHERE tmdb_id IS NOT NULL")
        }
        known_movie_ids = {
            r[0] for r in conn.execute("SELECT tmdb_id FROM movie WHERE tmdb_id IS NOT NULL")
        }
    for r in results:
        if r["media_type"] == "tv":
            r["already_added"] = r["tmdb_id"] in known_show_ids
        else:
            r["already_added"] = r["tmdb_id"] in known_movie_ids
    return {"count": len(results), "items": results}


@router.post("/shows/{tmdb_id}/follow")
async def follow_show(tmdb_id: int):
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM show WHERE tmdb_id = ?", (tmdb_id,)).fetchone()
        if existing:
            conn.execute(
                "UPDATE follow SET is_archived = 0 WHERE show_id = ?", (existing["id"],)
            )
            return {"show_id": existing["id"], "already_existed": True}

    details = await tmdb.get_tv_details(tmdb_id)
    if details.get("success") is False:
        raise HTTPException(404, "show not found on TMDB")

    genre_ids = {g["id"] for g in details.get("genres", [])}
    origin = details.get("origin_country", [])
    is_anime = (16 in genre_ids) and ("JP" in origin or details.get("original_language") == "ja")
    genre_names = ", ".join(g["name"] for g in details.get("genres", []))

    episodes = []
    for s in details.get("seasons", []):
        sn = s["season_number"]
        sdata = await tmdb.get_tv_season(tmdb_id, sn)
        for e in sdata.get("episodes", []):
            episodes.append({
                "season_number": sn, "episode_number": e["episode_number"],
                "title": e.get("name"), "air_date": e.get("air_date"),
                "runtime": e.get("runtime"), "is_special": sn == 0,
            })

    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO show (tmdb_id, tvdb_id, title, status, first_aired, poster_path, "
            "runtime, is_anime, genres, resolution_status) VALUES (?,NULL,?,?,?,?,?,?,?,'resolved')",
            (tmdb_id, details.get("name"), details.get("status"), details.get("first_air_date"),
             details.get("poster_path"), (details.get("episode_run_time") or [None])[0],
             int(is_anime), genre_names)
        )
        show_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO episode (show_id, season_number, episode_number, title, air_date, "
            "runtime, is_special) VALUES (?,?,?,?,?,?,?)",
            [(show_id, e["season_number"], e["episode_number"], e["title"], e["air_date"],
              e["runtime"], int(e["is_special"])) for e in episodes]
        )
        conn.execute(
            "INSERT INTO follow (show_id, followed_at, is_archived, is_for_later, "
            "notification_enabled) VALUES (?,?,0,0,1)",
            (show_id, now_iso())
        )

    return {"show_id": show_id, "episodes_added": len(episodes)}


@router.post("/movies/{tmdb_id}/add")
async def add_movie(tmdb_id: int, mark_watched: bool = True):
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM movie WHERE tmdb_id = ?", (tmdb_id,)).fetchone()
        movie_id = existing["id"] if existing else None

    if movie_id is None:
        details = await tmdb.get_movie_details(tmdb_id)
        if details.get("success") is False:
            raise HTTPException(404, "movie not found on TMDB")
        genre_names = ", ".join(g["name"] for g in details.get("genres", []))
        with db_session() as conn:
            cur = conn.execute(
                "INSERT INTO movie (tmdb_id, title, release_date, runtime, poster_path, genres) "
                "VALUES (?,?,?,?,?,?)",
                (tmdb_id, details.get("title"), details.get("release_date"),
                 details.get("runtime"), details.get("poster_path"), genre_names)
            )
            movie_id = cur.lastrowid

    if mark_watched:
        with db_session() as conn:
            conn.execute(
                "INSERT INTO watch (movie_id, watched_at, rewatch_index, source) VALUES (?,?,0,'manual')",
                (movie_id, now_iso())
            )

    return {"movie_id": movie_id, "marked_watched": mark_watched}
