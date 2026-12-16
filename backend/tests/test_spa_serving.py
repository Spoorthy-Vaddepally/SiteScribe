"""Verify production static SPA serving from FastAPI without breaking /api routes."""

from fastapi.testclient import TestClient

from app.main import create_app


def test_fastapi_serves_built_spa_and_preserves_api_404(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>SiteScribe SPA</body></html>", encoding="utf-8")
    (assets / "app.js").write_text("console.log('ok');", encoding="utf-8")

    monkeypatch.setenv("SITESCRIBE_STATIC_DIR", str(dist))
    app = create_app()
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert "SiteScribe SPA" in client.get("/voice").text
    assert "SiteScribe SPA" in client.get("/customers").text
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/api/v1/health").status_code == 200

    api_missing = client.get("/api/v1/does-not-exist")
    assert api_missing.status_code == 404
    assert "error" in api_missing.json()
