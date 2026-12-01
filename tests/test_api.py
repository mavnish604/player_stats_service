from fastapi.testclient import TestClient

from player_stats.main import create_app
from player_stats.models.positions import PositionGroup
from player_stats.models.stats import MatchInfo, RawPlayerMatchStats
from player_stats.resilience.cache import MatchCache
from player_stats.sources.base import DataSourceAdapter, MatchQuery, SourceResult
from player_stats.sources.orchestrator import SourceOrchestrator


class MockAdapter(DataSourceAdapter):
    name = "mock_primary"
    priority = 10

    def __init__(self) -> None:
        super().__init__(rpm=60)

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        players = [
            RawPlayerMatchStats(
                player_name="Erling Haaland",
                team=query.home_team,
                is_home=True,
                position=PositionGroup.ST,
                minutes_played=90,
                rating=8.7,
                goals=2,
                shots=6,
                shots_on_target=4,
                npxg=1.45,
                touches_in_box=9,
                aerial_duels_won=4,
                aerial_duels_total=5,
                sources=[self.name],
            ),
            RawPlayerMatchStats(
                player_name="Rodri",
                team=query.home_team,
                is_home=True,
                position=PositionGroup.DM,
                minutes_played=90,
                rating=8.2,
                tackles=4,
                interceptions=3,
                ground_duels_won=7,
                ground_duels_total=9,
                passes_completed=81,
                passes_attempted=85,
                ball_recoveries=11,
                xg_buildup=0.68,
                sources=[self.name],
            ),
        ]
        return SourceResult(
            source_name=self.name,
            match_info=MatchInfo(
                match_id="12345",
                competition=query.competition.code,
                competition_name=query.competition.name,
                season=query.season,
                home_team=query.home_team,
                away_team=query.away_team,
                home_score=3,
                away_score=1,
                status="finished",
            ),
            players=players,
        )


def _make_client(tmp_path) -> TestClient:
    app = create_app()
    client = TestClient(app)
    app.state.orchestrator = SourceOrchestrator(
        adapters=[MockAdapter()],
        cache=MatchCache(db_path=str(tmp_path / "api_test.db")),
    )
    return client


def test_metadata_and_health_endpoints(tmp_path, monkeypatch):
    from player_stats.config import settings

    monkeypatch.setattr(settings, "api_keys", "")
    client = _make_client(tmp_path)

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_comps = client.get("/api/v1/competitions")
    assert r_comps.status_code == 200
    codes = {c["code"] for c in r_comps.json()}
    assert {"EPL", "LA_LIGA", "BUNDESLIGA", "SERIE_A", "LIGUE_1", "UCL", "FA_CUP", "COPA_DEL_REY"} <= codes

    r_pos = client.get("/api/v1/positions")
    assert r_pos.status_code == 200
    assert len(r_pos.json()) == 9

    r_src = client.get("/api/v1/sources/status")
    assert r_src.status_code == 200
    assert r_src.json()["sources"][0]["source"] == "mock_primary"


def test_match_player_stats_and_analytics_endpoints(tmp_path, monkeypatch):
    from player_stats.config import settings

    monkeypatch.setattr(settings, "api_keys", "")
    client = _make_client(tmp_path)

    r_match = client.get(
        "/api/v1/matches/player-stats",
        params={
            "competition": "UCL",
            "home_team": "Manchester City",
            "away_team": "Inter Milan",
            "season": "2024-2025",
        },
    )
    assert r_match.status_code == 200
    body = r_match.json()
    assert body["total_players"] == 2
    assert body["sources_used"] == ["mock_primary"]

    # Single player endpoint
    r_player = client.get(
        "/api/v1/matches/player-stats/Haaland",
        params={
            "competition": "UCL",
            "home_team": "Manchester City",
            "away_team": "Inter Milan",
        },
    )
    assert r_player.status_code == 200
    pdata = r_player.json()["player"]
    assert pdata["player_name"] == "Erling Haaland"
    assert pdata["goals"] == 2.0
    assert pdata["assists"] == 0.0
    assert pdata["position_metrics"]["npxg_p90"] == 1.45
    assert pdata["position_metrics"]["aerial_duel_won_pct"] == 80.0

    # Top performers & compare
    r_top = client.get(
        "/api/v1/matches/top-performers",
        params={
            "competition": "UCL",
            "home_team": "Manchester City",
            "away_team": "Inter Milan",
        },
    )
    assert r_top.status_code == 200
    assert len(r_top.json()["top_performers"]) == 2

    r_cmp = client.get(
        "/api/v1/matches/compare",
        params=[
            ("players", "Erling Haaland"),
            ("players", "Rodri"),
            ("competition", "UCL"),
            ("home_team", "Manchester City"),
            ("away_team", "Inter Milan"),
        ],
    )
    assert r_cmp.status_code == 200
    assert len(r_cmp.json()["compared_players"]) == 2


def test_api_key_security_enforced_when_configured(tmp_path, monkeypatch):
    from player_stats.config import settings

    monkeypatch.setattr(settings, "api_keys", "secret-key-1,secret-key-2")
    client = _make_client(tmp_path)

    # /health stays public for load balancers
    assert client.get("/health").status_code == 200

    # Protected routes reject missing/invalid keys
    assert client.get("/api/v1/competitions").status_code == 401
    assert (
        client.get("/api/v1/competitions", headers={"X-API-Key": "wrong"}).status_code == 403
    )

    # Valid key succeeds
    assert (
        client.get("/api/v1/competitions", headers={"X-API-Key": "secret-key-2"}).status_code
        == 200
    )
