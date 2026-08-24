from fastapi import APIRouter

from app.db import db_session

router = APIRouter(prefix="/api/up-next", tags=["up-next"])


@router.get("")
def get_up_next():
    """Next unwatched, already-aired episode per followed (non-archived) show,
    ordered by that episode's air date -- oldest first."""
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT s.id AS show_id, s.title, s.poster_path,
                   e.id AS episode_id, e.season_number, e.episode_number,
                   e.title AS episode_title, e.air_date
            FROM show s
            JOIN follow f ON f.show_id = s.id AND f.is_archived = 0
            JOIN episode e ON e.show_id = s.id
            WHERE e.is_special = 0
              AND e.air_date IS NOT NULL AND e.air_date <= date('now')
              AND NOT EXISTS (SELECT 1 FROM watch w WHERE w.episode_id = e.id)
              AND e.id = (
                  SELECT e2.id FROM episode e2
                  WHERE e2.show_id = s.id AND e2.is_special = 0
                    AND e2.air_date IS NOT NULL AND e2.air_date <= date('now')
                    AND NOT EXISTS (SELECT 1 FROM watch w2 WHERE w2.episode_id = e2.id)
                  ORDER BY e2.season_number, e2.episode_number
                  LIMIT 1
              )
            ORDER BY e.air_date ASC
            """
        ).fetchall()
    return {"count": len(rows), "items": [dict(r) for r in rows]}
