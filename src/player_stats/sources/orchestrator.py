import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Literal

from player_stats.config import settings
from player_stats.models.stats import MatchInfo, RawPlayerMatchStats
from player_stats.resilience.cache import MatchCache
from player_stats.sources.api_football import APIFootballAdapter
from player_stats.sources.base import (
    DataSourceAdapter,
    MatchQuery,
    SourceResult,
    names_match,
    normalize_name,
)
from player_stats.sources.espn import ESPNAdapter
from player_stats.sources.fbref import FBrefAdapter
from player_stats.sources.fotmob import FotMobAdapter
from player_stats.sources.sofascore import SofaScoreAdapter
from player_stats.sources.understat import UnderstatAdapter

logger = logging.getLogger(__name__)


class AllSourcesFailedError(Exception):
    """Raised only when every upstream source AND stale cache fail."""

    def __init__(self, message: str, errors: dict[str, str]) -> None:
        super().__init__(message)
        self.errors = errors


@dataclass
class OrchestratedResult:
    match_info: MatchInfo
    players: list[RawPlayerMatchStats]
    sources_used: list[str]
    cache_hit: bool = False
    stale_fallback: bool = False
    warnings: list[str] | None = None


def _merge_player_records(base: RawPlayerMatchStats, extra: RawPlayerMatchStats) -> RawPlayerMatchStats:
    """Enrich `base` player stats with non-null / non-zero fields from `extra`."""
    data = base.model_dump()
    extra_data = extra.model_dump()

    # Fields where None means missing and any float (including 0.0) is valid
    nullable_fields = {
        "rating",
        "xg_chain",
        "xg_buildup",
        "psxg",
        "psxg_minus_ga_override",
        "pass_accuracy_pct_override",
        "raw_position",
        "player_id",
    }
    for field in nullable_fields:
        if data.get(field) is None and extra_data.get(field) is not None:
            data[field] = extra_data[field]

    # Numeric count fields: fill if base is 0.0 and extra > 0.0
    skip = nullable_fields | {"player_name", "team", "is_home", "position", "sources"}
    for field, val in extra_data.items():
        if field in skip:
            continue
        if isinstance(val, (int, float)) and (data.get(field, 0.0) == 0.0) and val > 0.0:
            data[field] = val

    merged_sources = list(dict.fromkeys([*base.sources, *extra.sources]))
    data["sources"] = merged_sources
    return RawPlayerMatchStats(**data)


def merge_source_results(results: list[SourceResult]) -> tuple[MatchInfo, list[RawPlayerMatchStats], list[str]]:
    """Merge multiple SourceResults into a unified player list."""
    primary = results[0]
    merged_players: list[RawPlayerMatchStats] = [p.model_copy(deep=True) for p in primary.players]
    sources_used = [primary.source_name]

    for extra_res in results[1:]:
        sources_used.append(extra_res.source_name)
        for ep in extra_res.players:
            matched_idx: int | None = None
            for idx, bp in enumerate(merged_players):
                if names_match(bp.player_name, ep.player_name, threshold=0.78) and (
                    bp.is_home is None or ep.is_home is None or bp.is_home == ep.is_home
                ):
                    matched_idx = idx
                    break
            if matched_idx is not None:
                merged_players[matched_idx] = _merge_player_records(merged_players[matched_idx], ep)
            else:
                merged_players.append(ep.model_copy(deep=True))

    return primary.match_info, merged_players, list(dict.fromkeys(sources_used))


class SourceOrchestrator:
    """Coordinates multi-source fetching, circuit breaking, enrichment, and caching."""

    def __init__(
        self,
        adapters: list[DataSourceAdapter] | None = None,
        cache: MatchCache | None = None,
    ) -> None:
        self.adapters: list[DataSourceAdapter] = sorted(
            adapters
            or [
                FotMobAdapter(),
                ESPNAdapter(),
                SofaScoreAdapter(),
                FBrefAdapter(),
                UnderstatAdapter(),
                APIFootballAdapter(),
            ],
            key=lambda a: a.priority,
        )
        self.cache = cache or MatchCache(
            db_path=settings.cache_db_path,
            max_memory_items=settings.cache_memory_max_items,
        )

    @staticmethod
    def build_cache_key(query: MatchQuery) -> str:
        date_part = query.match_date.isoformat() if query.match_date else "any"
        return (
            f"{query.competition.code.value}:{query.season}:"
            f"{normalize_name(query.home_team)}:{normalize_name(query.away_team)}:{date_part}"
        )

    async def _call_adapter(self, adapter: DataSourceAdapter, query: MatchQuery) -> SourceResult:
        t0 = time.monotonic()
        try:
            res = await adapter.fetch_match_stats(query)
            latency_ms = (time.monotonic() - t0) * 1000.0
            adapter.circuit_breaker.record_success(latency_ms)
            return res
        except Exception as exc:
            latency_ms = (time.monotonic() - t0) * 1000.0
            adapter.circuit_breaker.record_failure(str(exc), latency_ms)
            raise

    async def fetch(
        self,
        query: MatchQuery,
        *,
        strategy: Literal["fallback", "merge"] = "fallback",
        enrich_xg_chain: bool = True,
        force_refresh: bool = False,
    ) -> OrchestratedResult:
        cache_key = self.build_cache_key(query)

        if not force_refresh:
            cached, is_stale = await self.cache.get(cache_key, allow_stale=False)
            if cached is not None and not is_stale:
                return OrchestratedResult(
                    match_info=MatchInfo(**cached["match_info"]),
                    players=[RawPlayerMatchStats(**p) for p in cached["players"]],
                    sources_used=cached.get("sources_used", ["cache"]),
                    cache_hit=True,
                    stale_fallback=False,
                    warnings=[],
                )

        eligible = [
            a
            for a in self.adapters
            if a.is_configured()
            and a.supports_competition(query.competition)
            and a.circuit_breaker.allow_request()
        ]

        errors: dict[str, str] = {}
        warnings: list[str] = []
        results: list[SourceResult] = []

        if strategy == "merge" and eligible:
            tasks = [self._call_adapter(a, query) for a in eligible]
            outcomes = await asyncio.gather(*tasks, return_exceptions=True)
            for adapter, outcome in zip(eligible, outcomes):
                if isinstance(outcome, Exception):
                    errors[adapter.name] = str(outcome)
                    warnings.append(f"{adapter.name} failed: {outcome}")
                else:
                    results.append(outcome)
        else:
            for adapter in eligible:
                try:
                    res = await self._call_adapter(adapter, query)
                    results.append(res)
                    break
                except Exception as exc:
                    errors[adapter.name] = str(exc)
                    warnings.append(f"{adapter.name} failed: {exc}")
                    logger.warning("Adapter %s failed: %s", adapter.name, exc)

            # Optional xGChain/xGBuildup enrichment from Understat if not already used
            if results and enrich_xg_chain and results[0].source_name != "understat":
                understat = next(
                    (
                        a
                        for a in eligible
                        if a.name == "understat" and a.circuit_breaker.allow_request()
                    ),
                    None,
                )
                if understat is not None:
                    try:
                        u_res = await self._call_adapter(understat, query)
                        results.append(u_res)
                    except Exception as exc:
                        warnings.append(f"understat enrichment skipped: {exc}")

        if results:
            match_info, players, sources_used = merge_source_results(results)
            ttl = (
                settings.cache_ttl_finished_seconds
                if match_info.status == "finished"
                else settings.cache_ttl_live_seconds
            )
            await self.cache.set(
                cache_key,
                {
                    "match_info": match_info.model_dump(mode="json"),
                    "players": [p.model_dump(mode="json") for p in players],
                    "sources_used": sources_used,
                },
                ttl_seconds=ttl,
            )
            return OrchestratedResult(
                match_info=match_info,
                players=players,
                sources_used=sources_used,
                cache_hit=False,
                stale_fallback=False,
                warnings=warnings,
            )

        # Ultimate fallback: serve stale cache if available
        stale_payload, _ = await self.cache.get(cache_key, allow_stale=True)
        if stale_payload is not None:
            warnings.append("All upstream sources failed; serving stale cached snapshot.")
            return OrchestratedResult(
                match_info=MatchInfo(**stale_payload["match_info"]),
                players=[RawPlayerMatchStats(**p) for p in stale_payload["players"]],
                sources_used=stale_payload.get("sources_used", ["stale_cache"]),
                cache_hit=True,
                stale_fallback=True,
                warnings=warnings,
            )

        raise AllSourcesFailedError(
            f"All data sources failed for {query.home_team} vs {query.away_team}",
            errors=errors,
        )

    def sources_status(self) -> list[dict]:
        statuses = []
        for a in self.adapters:
            st = a.circuit_breaker.status_dict()
            st["priority"] = a.priority
            st["configured"] = a.is_configured()
            statuses.append(st)
        return statuses
