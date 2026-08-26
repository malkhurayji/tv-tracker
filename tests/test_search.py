"""Search & add -- TMDB calls are mocked so this suite runs with no network
and no API key, matching CI. See test_common.py for the one thing that
genuinely needs real TMDB responses (not covered here, needs a live key)."""


async def fake_search_multi(query):
    return [
        {"tmdb_id": 555, "media_type": "tv", "title": "Mock Show",
         "date": "2020-01-01", "poster_path": None, "overview": "..."},
        {"tmdb_id": 666, "media_type": "movie", "title": "Mock Movie",
         "date": "2019-01-01", "poster_path": None, "overview": "..."},
    ]


async def fake_get_tv_details(tmdb_id):
    return {
        "name": "Mock Show", "status": "Ended", "first_air_date": "2020-01-01",
        "poster_path": None, "episode_run_time": [24], "genres": [{"id": 18, "name": "Drama"}],
        "origin_country": [], "original_language": "en",
        "seasons": [{"season_number": 1, "episode_count": 2}],
    }


async def fake_get_tv_season(tmdb_id, season_number):
    return {"episodes": [
        {"episode_number": 1, "name": "Ep 1", "air_date": "2020-01-01", "runtime": 24},
        {"episode_number": 2, "name": "Ep 2", "air_date": "2020-01-08", "runtime": 24},
    ]}


async def fake_get_movie_details(tmdb_id):
    return {"title": "Mock Movie", "release_date": "2019-01-01", "runtime": 100, "poster_path": None}


def test_search_returns_mocked_results(authed_client, monkeypatch):
    import app.tmdb
    monkeypatch.setattr(app.tmdb, "search_multi", fake_search_multi)

    resp = authed_client.get("/api/search?q=mock")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 2
    assert {i["title"] for i in data["items"]} == {"Mock Show", "Mock Movie"}
    assert all(i["already_added"] is False for i in data["items"])


def test_follow_show_creates_show_episodes_and_follow(authed_client, monkeypatch):
    import app.tmdb
    monkeypatch.setattr(app.tmdb, "get_tv_details", fake_get_tv_details)
    monkeypatch.setattr(app.tmdb, "get_tv_season", fake_get_tv_season)

    resp = authed_client.post("/api/search/shows/555/follow")
    assert resp.status_code == 200
    assert resp.json()["episodes_added"] == 2

    lib = authed_client.get("/api/library").json()
    assert lib["items"][0]["title"] == "Mock Show"
    assert lib["items"][0]["total_aired"] == 2


def test_follow_show_twice_is_idempotent(authed_client, monkeypatch):
    import app.tmdb
    monkeypatch.setattr(app.tmdb, "get_tv_details", fake_get_tv_details)
    monkeypatch.setattr(app.tmdb, "get_tv_season", fake_get_tv_season)

    authed_client.post("/api/search/shows/555/follow")
    resp = authed_client.post("/api/search/shows/555/follow")
    assert resp.json()["already_existed"] is True

    lib = authed_client.get("/api/library").json()
    assert lib["count"] == 1


def test_add_movie_without_marking_watched(authed_client, monkeypatch):
    import app.tmdb
    monkeypatch.setattr(app.tmdb, "get_movie_details", fake_get_movie_details)

    resp = authed_client.post("/api/search/movies/666/add?mark_watched=false")
    assert resp.status_code == 200
    assert resp.json()["marked_watched"] is False

    stats = authed_client.get("/api/stats/overview").json()
    assert stats["movies_watched"] == 0


def test_add_movie_and_mark_watched(authed_client, monkeypatch):
    import app.tmdb
    monkeypatch.setattr(app.tmdb, "get_movie_details", fake_get_movie_details)

    authed_client.post("/api/search/movies/666/add?mark_watched=true")
    stats = authed_client.get("/api/stats/overview").json()
    assert stats["movies_watched"] == 1
