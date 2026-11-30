from typing import Any

import httpx

from player_stats.config import settings
from player_stats.models.competitions import CompetitionInfo
from player_stats.models.positions import normalize_position
from player_stats.models.stats import MatchInfo, RawPlayerMatchStats
from player_stats.sources.base import (
    DataSourceAdapter,
    DataSourceError,
    MatchQuery,
    SourceResult,
    names_match,
)


def _num(val: Any, default: float = 0.0) -> float:
    if val is None:
        return default
    if isinstance(val, str):
        val = val.strip().rstrip("%")
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


class APIFootballAdapter(DataSourceAdapter):
    """Optional API-Football v3 adapter (active when PLAYER_STATS_API_FOOTBALL_KEY is set)."""

    name = "api_football"
    priority = 50
    BASE_URL = "https://v3.football.api-sports.io"

    def __init__(self) -> None:
        super().__init__(rpm=settings.api_football_rpm)

    def is_configured(self) -> bool:
        return bool(settings.api_football_key)

    def supports_competition(self, comp: CompetitionInfo) -> bool:
        return comp.api_football_id is not None

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        if not self.is_configured():
            raise DataSourceError("API-Football key not configured")
        if not query.competition.api_football_id:
            raise DataSourceError(f"API-Football does not support {query.competition.code.value}")

        headers = {"x-apisports-key": settings.api_football_key or ""}
        async with httpx.AsyncClient() as client:
            fixture = await self._find_fixture(client, query, headers)
            fixture_id = str(fixture["fixture"]["id"])
            resp = await self._request_with_retry(
                client,
                "GET",
                f"{self.BASE_URL}/fixtures/players",
                headers=headers,
                params={"fixture": fixture_id},
            )
            return self._parse_players(fixture, resp.json().get("response") or [], query, fixture_id)

    async def _find_fixture(
        self, client: httpx.AsyncClient, query: MatchQuery, headers: dict[str, str]
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "league": query.competition.api_football_id,
            "season": query.season_start_year,
        }
        if query.match_date:
            params["date"] = query.match_date.isoformat()

        resp = await self._request_with_retry(
            client, "GET", f"{self.BASE_URL}/fixtures", headers=headers, params=params
        )
        for item in resp.json().get("response") or []:
            teams = item.get("teams") or {}
            home = (teams.get("home") or {}).get("name", "")
            away = (teams.get("away") or {}).get("name", "")
            if names_match(home, query.home_team) and names_match(away, query.away_team):
                return item
        raise DataSourceError(
            f"API-Football: fixture {query.home_team} vs {query.away_team} not found"
        )

    def _parse_players(
        self,
        fixture: dict[str, Any],
        teams_data: list[dict[str, Any]],
        query: MatchQuery,
        fixture_id: str,
    ) -> SourceResult:
        teams = fixture.get("teams") or {}
        goals = fixture.get("goals") or {}
        home_team = (teams.get("home") or {}).get("name", query.home_team)
        away_team = (teams.get("away") or {}).get("name", query.away_team)

        match_info = MatchInfo(
            match_id=fixture_id,
            competition=query.competition.code,
            competition_name=query.competition.name,
            season=query.season,
            match_date=query.match_date,
            home_team=home_team,
            away_team=away_team,
            home_score=goals.get("home"),
            away_score=goals.get("away"),
            status="finished",
        )

        players: list[RawPlayerMatchStats] = []
        for idx, team_block in enumerate(teams_data):
            t_name = (team_block.get("team") or {}).get("name", home_team if idx == 0 else away_team)
            is_home = names_match(t_name, home_team)
            for p_entry in team_block.get("players") or []:
                p_info = p_entry.get("player") or {}
                stats_list = p_entry.get("statistics") or []
                if not stats_list:
                    continue
                st = stats_list[0]
                games = st.get("games") or {}
                minutes = _num(games.get("minutes"))
                if minutes <= 0:
                    continue

                raw_pos = games.get("position")
                shots = st.get("shots") or {}
                passes = st.get("passes") or {}
                tackles = st.get("tackles") or {}
                duels = st.get("duels") or {}
                dribbles = st.get("dribbles") or {}
                fouls = st.get("fouls") or {}
                gk_goals = st.get("goals") or {}

                passes_total = _num(passes.get("total"))
                pass_acc_pct = _num(passes.get("accuracy"))
                passes_comp = (
                    round((passes_total * pass_acc_pct) / 100.0, 2)
                    if passes_total > 0 and pass_acc_pct > 0
                    else 0.0
                )

                players.append(
                    RawPlayerMatchStats(
                        player_id=str(p_info.get("id")) if p_info.get("id") else None,
                        player_name=p_info.get("name", "Unknown"),
                        team=t_name,
                        is_home=is_home,
                        raw_position=raw_pos,
                        position=normalize_position(raw_pos),
                        minutes_played=minutes,
                        rating=_num(games.get("rating"), default=0.0) or None,
                        goals=_num(gk_goals.get("total")),
                        assists=_num(gk_goals.get("assists")),
                        shots=_num(shots.get("total")),
                        shots_on_target=_num(shots.get("on")),
                        key_passes=_num(passes.get("key")),
                        passes_completed=passes_comp,
                        passes_attempted=passes_total,
                        pass_accuracy_pct_override=pass_acc_pct if pass_acc_pct > 0 else None,
                        dribbles_completed=_num(dribbles.get("success")),
                        fouls_won=_num(fouls.get("drawn")),
                        tackles=_num(tackles.get("total")),
                        interceptions=_num(tackles.get("interceptions")),
                        blocks=_num(tackles.get("blocks")),
                        ground_duels_won=_num(duels.get("won")),
                        ground_duels_total=_num(duels.get("total")),
                        goals_conceded=_num(gk_goals.get("conceded")),
                        saves=_num(gk_goals.get("saves")),
                        sources=[self.name],
                    )
                )

        if not players:
            raise DataSourceError("API-Football: no player stats found")
        return SourceResult(source_name=self.name, match_info=match_info, players=players)
