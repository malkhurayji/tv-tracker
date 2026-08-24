from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.db import db_session

router = APIRouter(prefix="/api/shows", tags=["shows"])


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@router.get("/{show_id}")
def get_show(show_id: int):
    with db_session() as conn:
        show = conn.execute(
            """
            SELECT s.*, f.is_archived, f.is_for_later, f.followed_at, f.notification_enabled
            FROM show s JOIN follow f ON f.show_id = s.id
            WHERE s.id = ?
            """,
            (show_id,),
        ).fetchone()
        if not show:
            raise HTTPException(404, "show not found")

        episodes = conn.execute(
            """
            SELECT
                e.id, e.season_number, e.episode_number, e.title, e.air_date,
                e.runtime, e.is_special,
                (SELECT COUNT(*) FROM watch w WHERE w.episode_id = e.id) AS watch_count,
                (SELECT MAX(w.watched_at) FROM watch w WHERE w.episode_id = e.id) AS last_watched_at
            FROM episode e
            WHERE e.show_id = ?
            ORDER BY e.season_number, e.episode_number
            """,
            (show_id,),
        ).fetchall()

    seasons = {}
    for e in episodes:
        d = dict(e)
        seasons.setdefault(e["season_number"], []).append(d)

    return {
        "show": dict(show),
        "seasons": [
            {"season_number": sn, "episodes": eps}
            for sn, eps in sorted(seasons.items())
        ],
    }


@router.post("/{show_id}/seasons/{season_number}/mark-watched")
def mark_season_watched(show_id: int, season_number: int):
    with db_session() as conn:
        ep_ids = [
            r[0] for r in conn.execute(
                """
                SELECT e.id FROM episode e
                WHERE e.show_id = ? AND e.season_number = ?
                  AND NOT EXISTS (SELECT 1 FROM watch w WHERE w.episode_id = e.id)
                """,
                (show_id, season_number),
            ).fetchall()
        ]
        ts = now_iso()
        conn.executemany(
            "INSERT INTO watch (episode_id, watched_at, rewatch_index, source) VALUES (?,?,0,'manual')",
            [(eid, ts) for eid in ep_ids],
        )
    return {"marked": len(ep_ids)}


@router.post("/{show_id}/mark-watched")
def mark_show_watched(show_id: int):
    with db_session() as conn:
        ep_ids = [
            r[0] for r in conn.execute(
                """
                SELECT e.id FROM episode e
                WHERE e.show_id = ?
                  AND NOT EXISTS (SELECT 1 FROM watch w WHERE w.episode_id = e.id)
                """,
                (show_id,),
            ).fetchall()
        ]
        ts = now_iso()
        conn.executemany(
            "INSERT INTO watch (episode_id, watched_at, rewatch_index, source) VALUES (?,?,0,'manual')",
            [(eid, ts) for eid in ep_ids],
        )
    return {"marked": len(ep_ids)}


class ArchiveUpdate(BaseModel):
    is_archived: Optional[bool] = None
    is_for_later: Optional[bool] = None


@router.patch("/{show_id}/follow")
def update_follow(show_id: int, body: ArchiveUpdate):
    fields, values = [], []
    if body.is_archived is not None:
        fields.append("is_archived = ?")
        values.append(int(body.is_archived))
    if body.is_for_later is not None:
        fields.append("is_for_later = ?")
        values.append(int(body.is_for_later))
    if not fields:
        return {"updated": False}
    values.append(show_id)
    with db_session() as conn:
        conn.execute(f"UPDATE follow SET {', '.join(fields)} WHERE show_id = ?", values)
    return {"updated": True}


episode_router = APIRouter(prefix="/api/episodes", tags=["episodes"])


@episode_router.post("/{episode_id}/watch")
def mark_episode_watched(episode_id: int):
    with db_session() as conn:
        existing = conn.execute(
            "SELECT COUNT(*) FROM watch WHERE episode_id = ?", (episode_id,)
        ).fetchone()[0]
        if existing > 0:
            return {"already_watched": True}
        conn.execute(
            "INSERT INTO watch (episode_id, watched_at, rewatch_index, source) VALUES (?,?,0,'manual')",
            (episode_id, now_iso()),
        )
    return {"watched": True}


@episode_router.delete("/{episode_id}/watch")
def unmark_episode_watched(episode_id: int):
    with db_session() as conn:
        cur = conn.execute("DELETE FROM watch WHERE episode_id = ?", (episode_id,))
    return {"removed": cur.rowcount}


@episode_router.post("/{episode_id}/rewatch")
def rewatch_episode(episode_id: int):
    with db_session() as conn:
        max_idx = conn.execute(
            "SELECT MAX(rewatch_index) FROM watch WHERE episode_id = ?", (episode_id,)
        ).fetchone()[0]
        if max_idx is None:
            raise HTTPException(400, "episode has not been watched yet")
        conn.execute(
            "INSERT INTO watch (episode_id, watched_at, rewatch_index, source) VALUES (?,?,?,'manual')",
            (episode_id, now_iso(), max_idx + 1),
        )
    return {"rewatch_index": max_idx + 1}
