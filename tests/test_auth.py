"""Auth flow: PIN setup/login/logout and the middleware gate on everything else."""


def test_status_reports_no_pin_set_initially(client):
    resp = client.get("/api/auth/status")
    assert resp.status_code == 200
    assert resp.json() == {"pin_set": False}


def test_protected_api_route_401s_without_a_session(client):
    resp = client.get("/api/library")
    assert resp.status_code == 401


def test_root_redirects_to_login_without_a_session(client):
    resp = client.get("/", follow_redirects=False)
    assert resp.status_code == 307
    assert resp.headers["location"].startswith("/login.html")


def test_health_and_login_page_are_public(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/login.html", follow_redirects=False).status_code == 200


def test_setup_rejects_short_pin(client):
    resp = client.post("/api/auth/setup", json={"pin": "12"})
    assert resp.status_code == 400


def test_setup_then_authenticated_access(client):
    resp = client.post("/api/auth/setup", json={"pin": "1234"})
    assert resp.status_code == 200
    assert client.get("/api/auth/status").json() == {"pin_set": True}

    lib = client.get("/api/library")
    assert lib.status_code == 200


def test_setup_twice_fails(authed_client):
    resp = authed_client.post("/api/auth/setup", json={"pin": "5678"})
    assert resp.status_code == 409


def test_login_with_wrong_pin_rejected(authed_client):
    authed_client.post("/api/auth/logout")
    resp = authed_client.post("/api/auth/login", json={"pin": "0000"})
    assert resp.status_code == 401


def test_login_with_correct_pin_succeeds(authed_client):
    authed_client.post("/api/auth/logout")
    resp = authed_client.post("/api/auth/login", json={"pin": "1234"})
    assert resp.status_code == 200
    assert authed_client.get("/api/library").status_code == 200


def test_logout_revokes_access(authed_client):
    assert authed_client.get("/api/library").status_code == 200
    authed_client.post("/api/auth/logout")
    assert authed_client.get("/api/library").status_code == 401
