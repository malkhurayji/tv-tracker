from fastapi import APIRouter

from app.db import db_session
from app.refresh import refresh_all_followed_shows

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


@router.get("")
def get_calendar(days_ahead: int = 30, days_behind: int = 7):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT s.id AS show_id, s.title, s.poster_path,
                   e.id AS episode_id, e.season_number, e.episode_number,
                   e.title AS episode_title, e.air_date
            FROM episode e
            JOIN show s ON s.id = e.show_id
            JOIN follow f ON f.show_id = s.id AND f.is_archived = 0
            WHERE e.is_special = 0
              AND e.air_date IS NOT NULL
              AND e.air_date BETWEEN date('now', ? || ' days') AND date('now', ? || ' days')
            ORDER BY e.air_date ASC
            """,
            (f"-{days_behind}", f"+{days_ahead}"),
        ).fetchall()
    return {"count": len(rows), "items": [dict(r) for r in rows]}


@router.post("/refresh")
async def trigger_refresh():
    return await refresh_all_followed_shows()
