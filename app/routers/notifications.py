from datetime import datetime, timezone

from fastapi import APIRouter

from app.db import db_session

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@router.get("/badge-count")
def badge_count():
    with db_session() as conn:
        row = conn.execute("SELECT value FROM setting WHERE key = 'badge_last_seen_at'").fetchone()
        last_seen = row["value"] if row else "1970-01-01"
        count = conn.execute(
            """
            SELECT COUNT(*) FROM episode e
            JOIN show s ON s.id = e.show_id
            JOIN follow f ON f.show_id = s.id AND f.is_archived = 0
            WHERE e.is_special = 0
              AND e.air_date IS NOT NULL
              AND e.air_date <= date('now')
              AND e.air_date > ?
            """,
            (last_seen,),
        ).fetchone()[0]
    return {"count": count, "last_seen_at": last_seen}


@router.post("/dismiss")
def dismiss():
    with db_session() as conn:
        conn.execute(
            "INSERT INTO setting (key, value) VALUES ('badge_last_seen_at', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (now_iso(),),
        )
    return {"dismissed_at": now_iso()}
