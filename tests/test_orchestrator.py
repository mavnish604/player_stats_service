import pytest

from player_stats.models.competitions import COMPETITIONS, CompetitionCode
from player_stats.models.positions import PositionGroup
from player_stats.models.stats import MatchInfo, RawPlayerMatchStats
from player_stats.resilience.cache import MatchCache
from player_stats.sources.base import DataSourceAdapter, DataSourceError, MatchQuery, SourceResult
from player_stats.sources.orchestrator import AllSourcesFailedError, SourceOrchestrator


class FailingAdapter(DataSourceAdapter):
    def __init__(self, name: str, priority: int) -> None:
        self.name = name
        self.priority = priority
        super().__init__(rpm=60)

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        raise DataSourceError(f"{self.name} is down")


class WorkingAdapter(DataSourceAdapter):
    def __init__(
        self,
        name: str,
        priority: int,
        players: list[RawPlayerMatchStats],
    ) -> None:
        self.name = name
        self.priority = priority
        self._players = players
        super().__init__(rpm=60)

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        return SourceResult(
            source_name=self.name,
            match_info=MatchInfo(
                match_id="m1",
                competition=query.competition.code,
                competition_name=query.competition.name,
                season=query.season,
                home_team=query.home_team,
                away_team=query.away_team,
                home_score=2,
                away_score=1,
                status="finished",
            ),
            players=self._players,
        )


@pytest.mark.asyncio
async def test_fallback_to_backup_and_stale_cache_safety_net(tmp_path):
    cache = MatchCache(db_path=str(tmp_path / "orch.db"))
    query = MatchQuery(
        competition=COMPETITIONS[CompetitionCode.UCL],
        season="2024-2025",
        home_team="Real Madrid",
        away_team="Bayern Munich",
    )

    p1 = RawPlayerMatchStats(
        player_name="Jude Bellingham",
        team="Real Madrid",
        is_home=True,
        position=PositionGroup.CAM,
        minutes_played=90,
        xa=0.4,
        key_passes=3,
        fouls_won=4,
        sources=["backup"],
    )

    orch = SourceOrchestrator(
        adapters=[FailingAdapter("primary", 10), WorkingAdapter("backup", 20, [p1])],
        cache=cache,
    )

    res = await orch.fetch(query)
    assert res.sources_used == ["backup"]
    assert res.cache_hit is False
    assert len(res.players) == 1
    assert res.players[0].player_name == "Jude Bellingham"

    # Now simulate total outage: expire cache and use only failing adapters
    cache_key = orch.build_cache_key(query)
    await cache.set(
        cache_key,
        {
            "match_info": res.match_info.model_dump(mode="json"),
            "players": [p1.model_dump(mode="json")],
            "sources_used": ["backup"],
        },
        ttl_seconds=-1,
    )

    outage_orch = SourceOrchestrator(
        adapters=[FailingAdapter("primary", 10), FailingAdapter("backup", 20)],
        cache=cache,
    )
    stale_res = await outage_orch.fetch(query)
    assert stale_res.stale_fallback is True
    assert stale_res.players[0].player_name == "Jude Bellingham"


@pytest.mark.asyncio
async def test_merge_strategy_combines_xg_chain(tmp_path):
    cache = MatchCache(db_path=str(tmp_path / "merge.db"))
    query = MatchQuery(
        competition=COMPETITIONS[CompetitionCode.EPL],
        season="2024-2025",
        home_team="Arsenal",
        away_team="Liverpool",
    )

    fotmob_p = RawPlayerMatchStats(
        player_name="Martin Odegaard",
        team="Arsenal",
        is_home=True,
        position=PositionGroup.CAM,
        minutes_played=90,
        xa=0.6,
        key_passes=5,
        fouls_won=2,
        sources=["fotmob"],
    )
    understat_p = RawPlayerMatchStats(
        player_name="Martin Odegaard",
        team="Arsenal",
        is_home=True,
        position=PositionGroup.CAM,
        minutes_played=90,
        xg_chain=1.35,
        xg_buildup=0.75,
        sources=["understat"],
    )

    orch = SourceOrchestrator(
        adapters=[
            WorkingAdapter("fotmob", 10, [fotmob_p]),
            WorkingAdapter("understat", 40, [understat_p]),
        ],
        cache=cache,
    )

    res = await orch.fetch(query, strategy="merge")
    assert set(res.sources_used) == {"fotmob", "understat"}
    assert len(res.players) == 1
    merged = res.players[0]
    assert merged.xa == 0.6
    assert merged.xg_chain == 1.35
    assert merged.xg_buildup == 0.75


@pytest.mark.asyncio
async def test_all_sources_failed_without_cache_raises(tmp_path):
    cache = MatchCache(db_path=str(tmp_path / "fail.db"))
    query = MatchQuery(
        competition=COMPETITIONS[CompetitionCode.FA_CUP],
        season="2024-2025",
        home_team="Chelsea",
        away_team="Manchester United",
    )
    orch = SourceOrchestrator(adapters=[FailingAdapter("s1", 10)], cache=cache)
    with pytest.raises(AllSourcesFailedError):
        await orch.fetch(query)
