"""
Shared pytest fixtures.

Sets TVTRACKER_DB_PATH and TVTRACKER_DISABLE_REFRESH_LOOP *before* importing
anything under app/ -- app/db.py reads TVTRACKER_DB_PATH into a module-level
constant at import time, so setting it any later would silently do nothing
and tests would hit the real data/tvtime.db.
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

os.environ["TVTRACKER_DISABLE_REFRESH_LOOP"] = "1"

import pytest

ROOT = Path(__file__).parent.parent
SCHEMA_SQL = (ROOT / "db" / "schema.sql").read_text()


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    """A fresh SQLite file with the schema applied, wired up as the app's
    database before any app module is imported for this test."""
    path = tmp_path / "test.db"
    monkeypatch.setenv("TVTRACKER_DB_PATH", str(path))

    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA_SQL)
    conn.close()

    # app.db reads the env var at import time -- force a fresh import so
    # each test gets a module bound to *its* db_path, not a cached one from
    # an earlier test in the same process.
    for mod in list(sys.modules):
        if mod == "app" or mod.startswith("app."):
            del sys.modules[mod]

    yield path


@pytest.fixture
def client(db_path):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture
def authed_client(client):
    """A client that has set a PIN and is logged in."""
    resp = client.post("/api/auth/setup", json={"pin": "1234"})
    assert resp.status_code == 200
    return client


def seed_show(db_path, show_id=1, tmdb_id=100, tvdb_id=200, title="Test Show",
              episodes=((1, 1), (1, 2), (1, 3)), followed=True, archived=False):
    """Insert a show with the given (season, episode) pairs, all aired
    yesterday, plus a follow row. Returns the local episode ids in order."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO show (id, tmdb_id, tvdb_id, title, status, is_anime) "
        "VALUES (?,?,?,?,?,0)",
        (show_id, tmdb_id, tvdb_id, title, "Ended"),
    )
    ep_ids = []
    for season, episode in episodes:
        cur = conn.execute(
            "INSERT INTO episode (show_id, season_number, episode_number, title, "
            "air_date, runtime, is_special) VALUES (?,?,?,?,date('now','-1 day'),24,0)",
            (show_id, season, episode, f"Episode S{season}E{episode}"),
        )
        ep_ids.append(cur.lastrowid)
    if followed:
        conn.execute(
            "INSERT INTO follow (show_id, followed_at, is_archived, is_for_later, "
            "notification_enabled) VALUES (?, datetime('now'), ?, 0, 1)",
            (show_id, int(archived)),
        )
    conn.commit()
    conn.close()
    return ep_ids
