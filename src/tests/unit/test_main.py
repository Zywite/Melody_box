def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_root_endpoint_returns_200(client):
    response = client.get("/")
    assert response.status_code == 200


def test_spa_fallback_returns_json_for_excluded_path(client):
    response = client.get("/music/somefile.mp3")
    assert response.status_code == 404


def test_spa_fallback_serves_index_when_built(client, tmp_path, monkeypatch):
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html><body>SPA</body></html>", encoding="utf-8")
    monkeypatch.setattr("app.main.FRONTEND_DIR", dist_dir)

    response = client.get("/library")
    assert response.status_code == 200
    assert "SPA" in response.text


def test_spa_fallback_returns_404_when_frontend_not_built(client, tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.FRONTEND_DIR", tmp_path / "missing-dist")

    response = client.get("/api/nonexistent")
    assert response.status_code == 404
    assert response.json() == {"error": "Not found"}
