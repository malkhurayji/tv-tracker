"""Notification badge count and dismiss."""
from conftest import seed_show


def test_badge_count_zero_with_no_shows(authed_client):
    resp = authed_client.get("/api/notifications/badge-count")
    assert resp.json()["count"] == 0


def test_badge_counts_recently_aired_episodes(authed_client, db_path):
    seed_show(db_path, episodes=((1, 1), (1, 2), (1, 3)))
    resp = authed_client.get("/api/notifications/badge-count")
    assert resp.json()["count"] == 3


def test_dismiss_resets_badge_to_zero(authed_client, db_path):
    seed_show(db_path, episodes=((1, 1), (1, 2)))
    assert authed_client.get("/api/notifications/badge-count").json()["count"] == 2

    resp = authed_client.post("/api/notifications/dismiss")
    assert resp.status_code == 200

    assert authed_client.get("/api/notifications/badge-count").json()["count"] == 0


def test_badge_ignores_archived_shows(authed_client, db_path):
    seed_show(db_path, episodes=((1, 1),), archived=True)
    resp = authed_client.get("/api/notifications/badge-count")
    assert resp.json()["count"] == 0
