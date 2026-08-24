from collections import defaultdict

from fastapi import APIRouter

from app.db import db_session

router = APIRouter(prefix="/api/stats", tags=["stats"])


@router.get("/overview")
def overview():
    with db_session() as conn:
        episodes_watched = conn.execute(
            "SELECT COUNT(DISTINCT episode_id) FROM watch WHERE episode_id IS NOT NULL"
        ).fetchone()[0]
        movies_watched = conn.execute(
            "SELECT COUNT(DISTINCT movie_id) FROM watch WHERE movie_id IS NOT NULL"
        ).fetchone()[0]
        total_watch_events = conn.execute("SELECT COUNT(*) FROM watch").fetchone()[0]
        rewatch_events = conn.execute(
            "SELECT COUNT(*) FROM watch WHERE rewatch_index > 0"
        ).fetchone()[0]

        minutes = conn.execute(
            """
            SELECT COALESCE(SUM(e.runtime), 0) FROM watch w
            JOIN episode e ON w.episode_id = e.id WHERE e.runtime IS NOT NULL
            """
        ).fetchone()[0]
        minutes += conn.execute(
            """
            SELECT COALESCE(SUM(m.runtime), 0) FROM watch w
            JOIN movie m ON w.movie_id = m.id WHERE m.runtime IS NOT NULL
            """
        ).fetchone()[0]

        missing_runtime_events = conn.execute(
            """
            SELECT COUNT(*) FROM watch w
            LEFT JOIN episode e ON w.episode_id = e.id
            LEFT JOIN movie m ON w.movie_id = m.id
            WHERE (w.episode_id IS NOT NULL AND e.runtime IS NULL)
               OR (w.movie_id IS NOT NULL AND m.runtime IS NULL)
            """
        ).fetchone()[0]

    return {
        "episodes_watched": episodes_watched,
        "movies_watched": movies_watched,
        "total_watch_events": total_watch_events,
        "rewatch_events": rewatch_events,
        "hours_watched": round(minutes / 60, 1),
        "watch_events_missing_runtime_data": missing_runtime_events,
    }


@router.get("/by-year")
def by_year():
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT substr(w.watched_at, 1, 4) AS year,
                   w.episode_id IS NOT NULL AS is_episode,
                   e.runtime AS ep_runtime, m.runtime AS movie_runtime
            FROM watch w
            LEFT JOIN episode e ON w.episode_id = e.id
            LEFT JOIN movie m ON w.movie_id = m.id
            """
        ).fetchall()

    by_year = defaultdict(lambda: {"episodes_watched": 0, "movies_watched": 0, "minutes_watched": 0})
    for r in rows:
        year = r["year"] or "unknown"
        if r["is_episode"]:
            by_year[year]["episodes_watched"] += 1
            by_year[year]["minutes_watched"] += r["ep_runtime"] or 0
        else:
            by_year[year]["movies_watched"] += 1
            by_year[year]["minutes_watched"] += r["movie_runtime"] or 0

    return {
        "years": [
            {"year": y, **{**v, "hours_watched": round(v["minutes_watched"] / 60, 1)}}
            for y, v in sorted(by_year.items())
        ]
    }


@router.get("/by-genre")
def by_genre():
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT s.genres AS genres, e.runtime AS runtime, 1 AS count
            FROM watch w JOIN episode e ON w.episode_id = e.id JOIN show s ON e.show_id = s.id
            WHERE s.genres IS NOT NULL AND s.genres != ''
            UNION ALL
            SELECT m.genres AS genres, m.runtime AS runtime, 1 AS count
            FROM watch w JOIN movie m ON w.movie_id = m.id
            WHERE m.genres IS NOT NULL AND m.genres != ''
            """
        ).fetchall()

    by_genre = defaultdict(lambda: {"watch_events": 0, "minutes_watched": 0})
    for r in rows:
        for genre in (g.strip() for g in r["genres"].split(",")):
            if not genre:
                continue
            by_genre[genre]["watch_events"] += 1
            by_genre[genre]["minutes_watched"] += r["runtime"] or 0

    genres = [
        {"genre": g, **{**v, "hours_watched": round(v["minutes_watched"] / 60, 1)}}
        for g, v in by_genre.items()
    ]
    genres.sort(key=lambda x: x["watch_events"], reverse=True)
    return {"genres": genres}
