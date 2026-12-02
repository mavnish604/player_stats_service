from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from player_stats.api.security import verify_api_key
from player_stats.config import settings
from player_stats.engine.stats_calculator import StatsCalculator
from player_stats.rankings.sync_service import RankingsSyncManager
from player_stats.models.competitions import (
    COMPETITIONS,
    CompetitionInfo,
    CompetitionType,
    resolve_competition,
)
from player_stats.models.positions import (
    POSITION_METRICS,
    PositionGroup,
    PositionProfile,
)
from player_stats.models.stats import (
    MatchStatsResponse,
    PlayerFilteredResponse,
    PlayerMatchStatsOut,
)
from player_stats.sources.base import MatchQuery, names_match
from player_stats.sources.orchestrator import AllSourcesFailedError, SourceOrchestrator

router = APIRouter()
protected = APIRouter(dependencies=[Depends(verify_api_key)])


def get_orchestrator(request: Request) -> SourceOrchestrator:
    return request.app.state.orchestrator


def get_sync_manager(request: Request) -> RankingsSyncManager:
    if not hasattr(request.app.state, "sync_manager"):
        request.app.state.sync_manager = RankingsSyncManager()
    return request.app.state.sync_manager


@router.get("/health", tags=["Operations"])
async def health_check(orchestrator: SourceOrchestrator = Depends(get_orchestrator)) -> dict:
    statuses = orchestrator.sources_status()
    healthy_sources = sum(1 for s in statuses if s["configured"] and s["state"] != "open")
    return {
        "status": "ok" if healthy_sources > 0 else "degraded",
        "healthy_sources": healthy_sources,
        "total_sources": len(statuses),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@protected.get("/api/v1/competitions", response_model=list[CompetitionInfo], tags=["Metadata"])
async def list_competitions(
    competition_type: CompetitionType | None = Query(default=None),
) -> list[CompetitionInfo]:
    comps = list(COMPETITIONS.values())
    if competition_type is not None:
        comps = [c for c in comps if c.competition_type == competition_type]
    return comps


@protected.get("/api/v1/positions", response_model=list[PositionProfile], tags=["Metadata"])
async def list_positions() -> list[PositionProfile]:
    return [
        PositionProfile(position=pos, metrics=metrics)
        for pos, metrics in POSITION_METRICS.items()
    ]


@protected.get("/api/v1/sources/status", tags=["Operations"])
async def get_sources_status(
    orchestrator: SourceOrchestrator = Depends(get_orchestrator),
) -> dict:
    return {"sources": orchestrator.sources_status()}


@protected.post("/api/v1/sources/{source_name}/reset", tags=["Operations"])
async def reset_source_circuit(
    source_name: str,
    orchestrator: SourceOrchestrator = Depends(get_orchestrator),
) -> dict:
    for adapter in orchestrator.adapters:
        if adapter.name == source_name:
            adapter.circuit_breaker.reset()
            return {"status": "reset", "source": source_name}
    raise HTTPException(status_code=404, detail=f"Unknown source: {source_name}")


def _resolve_comp_or_400(competition: str) -> CompetitionInfo:
    comp = resolve_competition(competition)
    if comp is None:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported competition '{competition}'. "
                "Use /api/v1/competitions to list supported leagues and cups."
            ),
        )
    return comp


@protected.get("/api/v1/matches/player-stats", response_model=MatchStatsResponse, tags=["Match Stats"])
async def get_match_player_stats(
    competition: str = Query(..., description="Competition code or name (e.g., EPL, UCL, FA_CUP)"),
    home_team: str = Query(..., description="Home team name"),
    away_team: str = Query(..., description="Away team name"),
    season: str = Query(default="2024-2025", description="Season (e.g., 2024-2025)"),
    match_date: date | None = Query(default=None, description="Optional match date YYYY-MM-DD"),
    match_id: str | None = Query(default=None, description="Optional provider match ID"),
    position: PositionGroup | None = Query(default=None, description="Filter by position group"),
    team: str | None = Query(default=None, description="Filter by team name"),
    min_minutes: float = Query(default=0.0, ge=0.0, description="Minimum minutes played"),
    strategy: Literal["fallback", "merge"] = Query(
        default="fallback",
        description="'fallback' stops at first healthy source; 'merge' combines multiple sources.",
    ),
    enrich_xg_chain: bool = Query(
        default=True,
        description="Enrich Top 5 league matches with xGChain/xGBuildup from Understat.",
    ),
    force_refresh: bool = Query(default=False, description="Bypass fresh cache."),
    orchestrator: SourceOrchestrator = Depends(get_orchestrator),
) -> MatchStatsResponse:
    comp = _resolve_comp_or_400(competition)
    query = MatchQuery(
        competition=comp,
        season=season,
        home_team=home_team,
        away_team=away_team,
        match_date=match_date,
        match_id=match_id,
    )

    try:
        res = await orchestrator.fetch(
            query,
            strategy=strategy,
            enrich_xg_chain=enrich_xg_chain,
            force_refresh=force_refresh,
        )
    except AllSourcesFailedError as exc:
        raise HTTPException(
            status_code=503,
            detail={"message": str(exc), "source_errors": exc.errors},
        ) from exc

    computed_players = StatsCalculator.compute(res.players)

    if position is not None:
        computed_players = [p for p in computed_players if p.position == position]
    if team is not None:
        computed_players = [p for p in computed_players if names_match(p.team, team)]
    if min_minutes > 0:
        computed_players = [p for p in computed_players if p.minutes_played >= min_minutes]

    return MatchStatsResponse(
        match=res.match_info,
        players=computed_players,
        total_players=len(computed_players),
        sources_used=res.sources_used,
        cache_hit=res.cache_hit,
        stale_fallback=res.stale_fallback,
        fetched_at=datetime.now(timezone.utc),
        warnings=res.warnings or [],
    )


@protected.get(
    "/api/v1/matches/player-stats/{player_name}",
    response_model=PlayerFilteredResponse,
    tags=["Match Stats"],
)
async def get_single_player_match_stats(
    player_name: str,
    competition: str = Query(...),
    home_team: str = Query(...),
    away_team: str = Query(...),
    season: str = Query(default="2024-2025"),
    match_date: date | None = Query(default=None),
    position_override: PositionGroup | None = Query(
        default=None,
        description="Optional override to view stats under a specific position profile.",
    ),
    strategy: Literal["fallback", "merge"] = Query(default="fallback"),
    orchestrator: SourceOrchestrator = Depends(get_orchestrator),
) -> PlayerFilteredResponse:
    comp = _resolve_comp_or_400(competition)
    query = MatchQuery(
        competition=comp,
        season=season,
        home_team=home_team,
        away_team=away_team,
        match_date=match_date,
    )

    try:
        res = await orchestrator.fetch(query, strategy=strategy)
    except AllSourcesFailedError as exc:
        raise HTTPException(
            status_code=503,
            detail={"message": str(exc), "source_errors": exc.errors},
        ) from exc

    raw_players = res.players
    if position_override is not None:
        for p in raw_players:
            if names_match(p.player_name, player_name, threshold=0.72):
                p.position = position_override

    computed_players = StatsCalculator.compute(raw_players)
    matched: PlayerMatchStatsOut | None = next(
        (p for p in computed_players if names_match(p.player_name, player_name, threshold=0.72)),
        None,
    )
    if matched is None:
        raise HTTPException(
            status_code=404,
            detail=f"Player '{player_name}' not found in {home_team} vs {away_team}.",
        )

    return PlayerFilteredResponse(
        match=res.match_info,
        player=matched,
        sources_used=res.sources_used,
        cache_hit=res.cache_hit,
        stale_fallback=res.stale_fallback,
        fetched_at=datetime.now(timezone.utc),
        metadata={"warnings": res.warnings or []},
    )


@protected.get("/api/v1/matches/top-performers", tags=["Analytics"])
async def get_top_performers(
    competition: str = Query(...),
    home_team: str = Query(...),
    away_team: str = Query(...),
    season: str = Query(default="2024-2025"),
    match_date: date | None = Query(default=None),
    position: PositionGroup | None = Query(default=None),
    limit: int = Query(default=5, ge=1, le=30),
    orchestrator: SourceOrchestrator = Depends(get_orchestrator),
) -> dict:
    comp = _resolve_comp_or_400(competition)
    query = MatchQuery(
        competition=comp,
        season=season,
        home_team=home_team,
        away_team=away_team,
        match_date=match_date,
    )
    try:
        res = await orchestrator.fetch(query)
    except AllSourcesFailedError as exc:
        raise HTTPException(
            status_code=503,
            detail={"message": str(exc), "source_errors": exc.errors},
        ) from exc

    computed = StatsCalculator.compute(res.players)
    if position is not None:
        computed = [p for p in computed if p.position == position]

    ranked = sorted(
        computed,
        key=lambda p: (p.position_score or 0.0, p.rating or 0.0),
        reverse=True,
    )[:limit]

    return {
        "match": res.match_info,
        "top_performers": ranked,
        "sources_used": res.sources_used,
    }


@protected.get("/api/v1/matches/compare", tags=["Analytics"])
async def compare_players(
    players: list[str] = Query(..., min_length=2, description="Player names to compare"),
    competition: str = Query(...),
    home_team: str = Query(...),
    away_team: str = Query(...),
    season: str = Query(default="2024-2025"),
    match_date: date | None = Query(default=None),
    orchestrator: SourceOrchestrator = Depends(get_orchestrator),
) -> dict:
    comp = _resolve_comp_or_400(competition)
    query = MatchQuery(
        competition=comp,
        season=season,
        home_team=home_team,
        away_team=away_team,
        match_date=match_date,
    )
    try:
        res = await orchestrator.fetch(query)
    except AllSourcesFailedError as exc:
        raise HTTPException(
            status_code=503,
            detail={"message": str(exc), "source_errors": exc.errors},
        ) from exc

    computed = StatsCalculator.compute(res.players)
    selected: list[PlayerMatchStatsOut] = []
    missing: list[str] = []
    for target in players:
        found = next(
            (p for p in computed if names_match(p.player_name, target, threshold=0.72)),
            None,
        )
        if found:
            selected.append(found)
        else:
            missing.append(target)

    return {
        "match": res.match_info,
        "compared_players": selected,
        "missing_players": missing,
        "sources_used": res.sources_used,
    }


@protected.post(
    "/api/v1/admin/sync-rankings-db",
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Admin / Cron"],
)
async def trigger_rankings_db_sync(
    season: str = Query(
        default="2026-2027",
        pattern=r"^\d{4}-\d{4}$",
        description="Season in YYYY-YYYY format (e.g. 2026-2027)",
    ),
    background: bool = Query(
        default=True,
        description="Run sync in background (recommended for cron jobs to avoid HTTP timeouts).",
    ),
    sync_manager: RankingsSyncManager = Depends(get_sync_manager),
) -> dict:
    if not settings.ranking_database_url:
        raise HTTPException(
            status_code=500,
            detail="RANKING_DATABASE_URL is not configured on the server.",
        )

    if background:
        started = await sync_manager.trigger_background(season=season)
        if not started:
            return {
                "status": "already_running",
                "message": "A rankings DB sync is already in progress.",
                "details": sync_manager.status_dict(),
            }
        return {
            "status": "started",
            "season": season,
            "message": "Rankings DB sync started in background. Poll /api/v1/admin/sync-rankings-db/status for progress.",
        }

    result = await sync_manager.run_blocking(season=season)
    return {"status": "completed", "result": result}


@protected.get("/api/v1/admin/sync-rankings-db/status", tags=["Admin / Cron"])
async def get_rankings_db_sync_status(
    sync_manager: RankingsSyncManager = Depends(get_sync_manager),
) -> dict:
    return sync_manager.status_dict()


router.include_router(protected)
