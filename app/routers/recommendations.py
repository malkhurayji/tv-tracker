import asyncio
from collections import Counter

from fastapi import APIRouter

from app import tmdb
from app.db import db_session

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])

TOP_N_SOURCE_SHOWS = 15
MAX_RESULTS = 20


@router.get("")
async def get_recommendations():
    with db_session() as conn:
        top_shows = conn.execute(
            """
            SELECT s.tmdb_id, COUNT(*) AS watched
            FROM watch w JOIN episode e ON w.episode_id = e.id JOIN show s ON e.show_id = s.id
            WHERE s.tmdb_id IS NOT NULL
            GROUP BY s.id ORDER BY watched DESC LIMIT ?
            """,
            (TOP_N_SOURCE_SHOWS,),
        ).fetchall()
        known_tmdb_ids = {
            r[0] for r in conn.execute("SELECT tmdb_id FROM show WHERE tmdb_id IS NOT NULL")
        }

    calls = []
    for row in top_shows:
        calls.append(tmdb.get_recommendations(row["tmdb_id"], "tv"))
        calls.append(tmdb.get_similar(row["tmdb_id"], "tv"))
    results_per_call = await asyncio.gather(*calls, return_exceptions=True)

    frequency = Counter()
    details_by_id = {}
    for results in results_per_call:
        if isinstance(results, Exception):
            continue
        for r in results:
            tmdb_id = r["id"]
            if tmdb_id in known_tmdb_ids:
                continue
            frequency[tmdb_id] += 1
            details_by_id.setdefault(tmdb_id, r)

    ranked = frequency.most_common(MAX_RESULTS)
    items = []
    for tmdb_id, count in ranked:
        r = details_by_id[tmdb_id]
        items.append({
            "tmdb_id": tmdb_id,
            "title": r.get("name"),
            "poster_path": r.get("poster_path"),
            "first_air_date": r.get("first_air_date"),
            "overview": r.get("overview"),
            "appearance_count": count,
        })

    return {"count": len(items), "items": items}
