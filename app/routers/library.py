from datetime import date, datetime
from typing import Literal, Optional

from fastapi import APIRouter, Query

from app.db import db_session

router = APIRouter(prefix="/api/library", tags=["library"])


@router.get("")
def get_library(
    include_archived: bool = False,
    q: Optional[str] = Query(None, description="filter by title substring"),
    sort: Literal["title", "recently_watched", "progress", "next_air_date"] = "recently_watched",
):
    today = date.today().isoformat()
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT
                s.id, s.tmdb_id, s.tvdb_id, s.title, s.status, s.first_aired,
                s.poster_path, s.is_anime,
                f.is_archived, f.is_for_later, f.followed_at,
                (SELECT COUNT(*) FROM episode e
                    WHERE e.show_id = s.id AND e.is_special = 0
                      AND e.air_date IS NOT NULL AND e.air_date <= :today) AS total_aired,
                (SELECT COUNT(DISTINCT e.id) FROM watch w
                    JOIN episode e ON w.episode_id = e.id
                    WHERE e.show_id = s.id AND e.is_special = 0) AS watched_count,
                (SELECT MAX(w.watched_at) FROM watch w
                    JOIN episode e ON w.episode_id = e.id
                    WHERE e.show_id = s.id) AS last_watched_at,
                (SELECT MIN(e.air_date) FROM episode e
                    WHERE e.show_id = s.id AND e.is_special = 0
                      AND e.air_date IS NOT NULL AND e.air_date > :today) AS next_air_date
            FROM show s
            JOIN follow f ON f.show_id = s.id
            """,
            {"today": today},
        ).fetchall()

    items = []
    for r in rows:
        d = dict(r)
        if not include_archived and d["is_archived"]:
            continue
        if q and q.lower() not in d["title"].lower():
            continue
        total_aired = d["total_aired"] or 0
        watched = min(d["watched_count"] or 0, total_aired) if total_aired else (d["watched_count"] or 0)
        d["progress_ratio"] = (watched / total_aired) if total_aired else 0.0
        d["watched_count"] = d["watched_count"] or 0
        d["total_aired"] = total_aired
        items.append(d)

    if sort == "title":
        items.sort(key=lambda x: x["title"].lower())
    elif sort == "progress":
        items.sort(key=lambda x: x["progress_ratio"], reverse=True)
    elif sort == "next_air_date":
        items.sort(key=lambda x: (x["next_air_date"] is None, x["next_air_date"]))
    else:  # recently_watched: most-recent first; "" sorts last under reverse=True since it's the smallest string
        items.sort(key=lambda x: x["last_watched_at"] or "", reverse=True)

    return {"count": len(items), "items": items}
