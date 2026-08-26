"""Library listing, show detail, and the mark-watched/rewatch/bulk-mark actions."""
from conftest import seed_show


def test_library_lists_followed_show_with_zero_progress(authed_client, db_path):
    seed_show(db_path)
    resp = authed_client.get("/api/library")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    item = data["items"][0]
    assert item["title"] == "Test Show"
    assert item["total_aired"] == 3
    assert item["watched_count"] == 0
    assert item["progress_ratio"] == 0.0


def test_library_hides_archived_by_default(authed_client, db_path):
    seed_show(db_path, show_id=1, title="Active", archived=False)
    seed_show(db_path, show_id=2, tmdb_id=101, tvdb_id=201, title="Archived", archived=True)

    resp = authed_client.get("/api/library")
    titles = [i["title"] for i in resp.json()["items"]]
    assert titles == ["Active"]

    resp2 = authed_client.get("/api/library?include_archived=true")
    titles2 = {i["title"] for i in resp2.json()["items"]}
    assert titles2 == {"Active", "Archived"}


def test_library_search_filters_by_title(authed_client, db_path):
    seed_show(db_path, show_id=1, title="Fairy Tail")
    seed_show(db_path, show_id=2, tmdb_id=101, tvdb_id=201, title="Bleach")

    resp = authed_client.get("/api/library?q=fairy")
    titles = [i["title"] for i in resp.json()["items"]]
    assert titles == ["Fairy Tail"]


def test_show_detail_returns_seasons_and_episodes(authed_client, db_path):
    seed_show(db_path, episodes=((1, 1), (1, 2), (2, 1)))
    resp = authed_client.get("/api/shows/1")
    assert resp.status_code == 200
    data = resp.json()
    assert data["show"]["title"] == "Test Show"
    season_numbers = [s["season_number"] for s in data["seasons"]]
    assert season_numbers == [1, 2]
    assert len(data["seasons"][0]["episodes"]) == 2


def test_show_detail_404_for_unknown_show(authed_client):
    assert authed_client.get("/api/shows/999").status_code == 404


def test_mark_episode_watched_then_idempotent(authed_client, db_path):
    ep_ids = seed_show(db_path)
    ep_id = ep_ids[0]

    resp = authed_client.post(f"/api/episodes/{ep_id}/watch")
    assert resp.json() == {"watched": True}

    resp2 = authed_client.post(f"/api/episodes/{ep_id}/watch")
    assert resp2.json() == {"already_watched": True}

    lib = authed_client.get("/api/library").json()["items"][0]
    assert lib["watched_count"] == 1


def test_unmark_episode_removes_watch(authed_client, db_path):
    ep_ids = seed_show(db_path)
    ep_id = ep_ids[0]
    authed_client.post(f"/api/episodes/{ep_id}/watch")

    resp = authed_client.delete(f"/api/episodes/{ep_id}/watch")
    assert resp.json() == {"removed": 1}

    lib = authed_client.get("/api/library").json()["items"][0]
    assert lib["watched_count"] == 0


def test_rewatch_requires_prior_watch(authed_client, db_path):
    ep_ids = seed_show(db_path)
    resp = authed_client.post(f"/api/episodes/{ep_ids[0]}/rewatch")
    assert resp.status_code == 400


def test_rewatch_increments_index(authed_client, db_path):
    ep_ids = seed_show(db_path)
    ep_id = ep_ids[0]
    authed_client.post(f"/api/episodes/{ep_id}/watch")

    resp = authed_client.post(f"/api/episodes/{ep_id}/rewatch")
    assert resp.json() == {"rewatch_index": 1}

    resp2 = authed_client.post(f"/api/episodes/{ep_id}/rewatch")
    assert resp2.json() == {"rewatch_index": 2}


def test_mark_season_watched_is_bulk_and_skips_already_watched(authed_client, db_path):
    ep_ids = seed_show(db_path, episodes=((1, 1), (1, 2), (1, 3)))
    authed_client.post(f"/api/episodes/{ep_ids[0]}/watch")  # pre-watch one

    resp = authed_client.post("/api/shows/1/seasons/1/mark-watched")
    assert resp.json() == {"marked": 2}  # only the two not-yet-watched

    lib = authed_client.get("/api/library").json()["items"][0]
    assert lib["watched_count"] == 3


def test_mark_show_watched_covers_all_seasons(authed_client, db_path):
    seed_show(db_path, episodes=((1, 1), (1, 2), (2, 1)))
    resp = authed_client.post("/api/shows/1/mark-watched")
    assert resp.json() == {"marked": 3}


def test_follow_archive_toggle(authed_client, db_path):
    seed_show(db_path, archived=False)
    resp = authed_client.patch("/api/shows/1/follow", json={"is_archived": True})
    assert resp.json() == {"updated": True}

    lib = authed_client.get("/api/library?include_archived=true").json()["items"][0]
    assert lib["is_archived"] == 1
