from fastapi.testclient import TestClient

from player_stats.config import settings
from player_stats.main import create_app


def test_sync_rankings_db_routes_auth_and_trigger(monkeypatch):
    monkeypatch.setattr(settings, "api_keys", "cron-secret")
    monkeypatch.setattr(settings, "ranking_database_url", None)

    app = create_app()
    client = TestClient(app)

    # Unauthenticated -> 401
    assert client.post("/api/v1/admin/sync-rankings-db").status_code == 401
    assert client.get("/api/v1/admin/sync-rankings-db/status").status_code == 401

    # Missing RANKING_DATABASE_URL -> 500
    r_missing = client.post(
        "/api/v1/admin/sync-rankings-db",
        headers={"X-API-Key": "cron-secret"},
    )
    assert r_missing.status_code == 500

    # Mock RANKING_DATABASE_URL + sync_season_to_rankings_db
    monkeypatch.setattr(settings, "ranking_database_url", "postgresql://user:pass@localhost/db")

    async def fake_sync(season: str = "2026-2027"):
        return {
            "season": season,
            "matches_total": 10,
            "matches_with_stats": 10,
            "counts": {"ST": 20},
            "duration_seconds": 0.1,
        }

    monkeypatch.setattr("player_stats.rankings.sync_service.sync_season_to_rankings_db", fake_sync)

    r_block = client.post(
        "/api/v1/admin/sync-rankings-db",
        params={"season": "2026-2027", "background": "false"},
        headers={"X-API-Key": "cron-secret"},
    )
    assert r_block.status_code == 202
    assert r_block.json()["status"] == "completed"
    assert r_block.json()["result"]["counts"]["ST"] == 20

    r_status = client.get(
        "/api/v1/admin/sync-rankings-db/status",
        headers={"X-API-Key": "cron-secret"},
    )
    assert r_status.status_code == 200
    assert r_status.json()["last_status"] == "success"
