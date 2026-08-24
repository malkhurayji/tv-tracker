"""Daily background refresh: re-fetches TMDB air-date/title data for every
followed (non-archived) show's episodes, and rolls the notification badge
forward. Runs once at startup and every 24h thereafter, in-process --
no separate cron/scheduler container, matching the single-container
deployment target (spec section 8/9)."""
import asyncio
import logging
from datetime import datetime, timezone

from app import tmdb
from app.db import db_session

logger = logging.getLogger("refresh")

REFRESH_INTERVAL_SECONDS = 24 * 60 * 60


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


async def refresh_all_followed_shows() -> dict:
    with db_session() as conn:
        shows = conn.execute(
            """
            SELECT s.id, s.tmdb_id FROM show s
            JOIN follow f ON f.show_id = s.id
            WHERE f.is_archived = 0 AND s.tmdb_id IS NOT NULL
            """
        ).fetchall()

    updated_episodes = 0
    new_episodes = 0
    failed_shows = 0

    for show in shows:
        try:
            details = await tmdb.get_tv_details(show["tmdb_id"])
        except Exception:
            failed_shows += 1
            continue

        with db_session() as conn:
            conn.execute(
                "UPDATE show SET status = ?, updated_at = ? WHERE id = ?",
                (details.get("status"), now_iso(), show["id"]),
            )

        for s in details.get("seasons", []):
            sn = s["season_number"]
            try:
                sdata = await tmdb.get_tv_season(show["tmdb_id"], sn)
            except Exception:
                continue
            with db_session() as conn:
                for e in sdata.get("episodes", []):
                    existing = conn.execute(
                        "SELECT id, air_date, title FROM episode WHERE show_id = ? "
                        "AND season_number = ? AND episode_number = ?",
                        (show["id"], sn, e["episode_number"]),
                    ).fetchone()
                    if existing:
                        if existing["air_date"] != e.get("air_date") or existing["title"] != e.get("name"):
                            conn.execute(
                                "UPDATE episode SET air_date = ?, title = ?, runtime = ? WHERE id = ?",
                                (e.get("air_date"), e.get("name"), e.get("runtime"), existing["id"]),
                            )
                            updated_episodes += 1
                    else:
                        conn.execute(
                            "INSERT INTO episode (show_id, season_number, episode_number, title, "
                            "air_date, runtime, is_special) VALUES (?,?,?,?,?,?,?)",
                            (show["id"], sn, e["episode_number"], e.get("name"), e.get("air_date"),
                             e.get("runtime"), int(sn == 0)),
                        )
                        new_episodes += 1

    with db_session() as conn:
        conn.execute(
            "INSERT INTO setting (key, value) VALUES ('last_refresh_at', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (now_iso(),),
        )

    result = {
        "shows_checked": len(shows), "failed_shows": failed_shows,
        "episodes_updated": updated_episodes, "episodes_added": new_episodes,
    }
    logger.info("refresh complete: %s", result)
    return result


async def refresh_loop():
    while True:
        try:
            await refresh_all_followed_shows()
        except Exception:
            logger.exception("refresh_all_followed_shows failed")
        await asyncio.sleep(REFRESH_INTERVAL_SECONDS)
