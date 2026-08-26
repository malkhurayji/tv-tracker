"""Stats: overview totals, per-year breakdown, per-genre breakdown."""
import sqlite3
from datetime import date

from conftest import seed_show


def test_overview_counts_and_hours(authed_client, db_path):
    ep_ids = seed_show(db_path, episodes=((1, 1), (1, 2)))  # runtime=24 each
    authed_client.post(f"/api/episodes/{ep_ids[0]}/watch")
    authed_client.post(f"/api/episodes/{ep_ids[1]}/watch")
    authed_client.post(f"/api/episodes/{ep_ids[0]}/rewatch")  # 3rd watch event total

    resp = authed_client.get("/api/stats/overview")
    data = resp.json()
    assert data["episodes_watched"] == 2          # distinct episodes
    assert data["total_watch_events"] == 3         # includes the rewatch
    assert data["rewatch_events"] == 1
    assert data["hours_watched"] == round((24 * 3) / 60, 1)


def test_by_year_splits_watch_events_by_watched_at_year(authed_client, db_path):
    ep_ids = seed_show(db_path, episodes=((1, 1), (1, 2)))
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO watch (episode_id, watched_at, rewatch_index, source) "
        "VALUES (?, '2020-06-01 12:00:00', 0, 'test')",
        (ep_ids[0],),
    )
    conn.execute(
        "INSERT INTO watch (episode_id, watched_at, rewatch_index, source) "
        "VALUES (?, '2023-01-01 12:00:00', 0, 'test')",
        (ep_ids[1],),
    )
    conn.commit()
    conn.close()

    resp = authed_client.get("/api/stats/by-year")
    years = {y["year"]: y for y in resp.json()["years"]}
    assert years["2020"]["episodes_watched"] == 1
    assert years["2023"]["episodes_watched"] == 1
    assert years["2020"]["minutes_watched"] == 24


def test_by_genre_aggregates_across_shows(authed_client, db_path):
    ep_ids_a = seed_show(db_path, show_id=1, tmdb_id=100, tvdb_id=200,
                          title="Show A", episodes=((1, 1),))
    ep_ids_b = seed_show(db_path, show_id=2, tmdb_id=101, tvdb_id=201,
                          title="Show B", episodes=((1, 1),))
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE show SET genres = 'Drama, Comedy' WHERE id = 1")
    conn.execute("UPDATE show SET genres = 'Drama' WHERE id = 2")
    conn.commit()
    conn.close()

    authed_client.post(f"/api/episodes/{ep_ids_a[0]}/watch")
    authed_client.post(f"/api/episodes/{ep_ids_b[0]}/watch")

    resp = authed_client.get("/api/stats/by-genre")
    genres = {g["genre"]: g["watch_events"] for g in resp.json()["genres"]}
    assert genres["Drama"] == 2
    assert genres["Comedy"] == 1
