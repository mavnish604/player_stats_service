from datetime import datetime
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
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


class SofaScoreAdapter(DataSourceAdapter):
    """SofaScore JSON API adapter covering Top 5 leagues, UCL, and domestic cups."""

    name = "sofascore"
    priority = 20
    BASE_URL = "https://api.sofascore.com/api/v1"

    def __init__(self) -> None:
        super().__init__(rpm=settings.sofascore_rpm)

    def supports_competition(self, comp: CompetitionInfo) -> bool:
        return comp.sofascore_id is not None

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        if not query.competition.sofascore_id:
            raise DataSourceError(f"SofaScore does not support {query.competition.code.value}")

        async with httpx.AsyncClient() as client:
            event = await self._resolve_event(client, query)
            event_id = str(event["id"])

            lineups_resp = await self._request_with_retry(
                client,
                "GET",
                f"{self.BASE_URL}/event/{event_id}/lineups",
            )
            lineups = lineups_resp.json()
            return self._parse_event_lineups(event, lineups, query, event_id)

    async def _resolve_event(self, client: httpx.AsyncClient, query: MatchQuery) -> dict[str, Any]:
        if query.match_id:
            resp = await self._request_with_retry(
                client, "GET", f"{self.BASE_URL}/event/{query.match_id}"
            )
            return resp.json().get("event", {})

        # If match_date is provided, scheduled-events/{date} is fast and reliable
        if query.match_date:
            date_str = query.match_date.isoformat()
            resp = await self._request_with_retry(
                client,
                "GET",
                f"{self.BASE_URL}/sport/football/scheduled-events/{date_str}",
            )
            events = resp.json().get("events") or []
            for ev in events:
                ut_id = ((ev.get("tournament") or {}).get("uniqueTournament") or {}).get("id")
                if ut_id and ut_id != query.competition.sofascore_id:
                    continue
                home = (ev.get("homeTeam") or {}).get("name", "")
                away = (ev.get("awayTeam") or {}).get("name", "")
                if names_match(home, query.home_team) and names_match(away, query.away_team):
                    return ev

        # Fallback: search unique-tournament seasons -> last events
        ut_id = query.competition.sofascore_id
        seasons_resp = await self._request_with_retry(
            client,
            "GET",
            f"{self.BASE_URL}/unique-tournament/{ut_id}/seasons",
        )
        seasons = seasons_resp.json().get("seasons") or []
        season_id = None
        for s in seasons:
            if query.season_start_year in str(s.get("year", "")):
                season_id = s.get("id")
                break
        if season_id is None and seasons:
            season_id = seasons[0].get("id")

        if season_id is not None:
            for page in range(0, 4):
                ev_resp = await self._request_with_retry(
                    client,
                    "GET",
                    f"{self.BASE_URL}/unique-tournament/{ut_id}/events/last/{page}",
                    params={"seasonId": season_id},
                )
                events = ev_resp.json().get("events") or []
                if not events:
                    break
                for ev in events:
                    home = (ev.get("homeTeam") or {}).get("name", "")
                    away = (ev.get("awayTeam") or {}).get("name", "")
                    if names_match(home, query.home_team) and names_match(away, query.away_team):
                        return ev

        raise DataSourceError(
            f"SofaScore: match {query.home_team} vs {query.away_team} not found"
        )

    def _parse_event_lineups(
        self,
        event: dict[str, Any],
        lineups: dict[str, Any],
        query: MatchQuery,
        event_id: str,
    ) -> SourceResult:
        home_team = (event.get("homeTeam") or {}).get("name", query.home_team)
        away_team = (event.get("awayTeam") or {}).get("name", query.away_team)
        home_score = (event.get("homeScore") or {}).get("current")
        away_score = (event.get("awayScore") or {}).get("current")

        status_type = (event.get("status") or {}).get("type", "finished")
        match_date = query.match_date
        if not match_date and event.get("startTimestamp"):
            match_date = datetime.fromtimestamp(event["startTimestamp"]).date()

        match_info = MatchInfo(
            match_id=event_id,
            competition=query.competition.code,
            competition_name=query.competition.name,
            season=query.season,
            match_date=match_date,
            home_team=home_team,
            away_team=away_team,
            home_score=home_score,
            away_score=away_score,
            status="finished" if status_type == "finished" else "live",
        )

        players: list[RawPlayerMatchStats] = []
        for side, is_home, team_name, opp_score in [
            ("home", True, home_team, away_score or 0),
            ("away", False, away_team, home_score or 0),
        ]:
            side_players = (lineups.get(side) or {}).get("players") or []
            for entry in side_players:
                st = entry.get("statistics") or {}
                minutes = _num(st.get("minutesPlayed"))
                if minutes <= 0:
                    continue

                p_info = entry.get("player") or {}
                raw_pos = entry.get("position") or p_info.get("position")

                aerial_won = _num(st.get("aerialWon"))
                aerial_lost = _num(st.get("aerialLost"))
                duel_won = _num(st.get("duelWon"))
                duel_lost = _num(st.get("duelLost"))
                ground_won = max(0.0, duel_won - aerial_won)
                ground_total = max(ground_won, (duel_won + duel_lost) - (aerial_won + aerial_lost))

                saves = _num(st.get("saves"))
                goals_conceded = _num(st.get("goalsConceded"), default=float(opp_score))
                sot_against = saves + goals_conceded

                players.append(
                    RawPlayerMatchStats(
                        player_id=str(p_info.get("id")) if p_info.get("id") else None,
                        player_name=p_info.get("name", "Unknown"),
                        team=team_name,
                        is_home=is_home,
                        raw_position=raw_pos,
                        position=normalize_position(raw_pos),
                        minutes_played=minutes,
                        rating=_num(st.get("rating"), default=0.0) or None,
                        goals=_num(st.get("goals")),
                        assists=_num(st.get("goalAssist")),
                        shots=_num(st.get("totalShots")) or (_num(st.get("onTargetScoringAttempt")) + _num(st.get("shotOffTarget"))),
                        shots_on_target=_num(st.get("onTargetScoringAttempt")),
                        xg=_num(st.get("expectedGoals")),
                        npxg=_num(st.get("expectedGoals")),
                        xa=_num(st.get("expectedAssists")),
                        touches_in_box=_num(st.get("touchesInOppBox") or st.get("touches")),
                        key_passes=_num(st.get("keyPass")),
                        passes_completed=_num(st.get("accuratePass")),
                        passes_attempted=_num(st.get("totalPass")),
                        long_passes_completed=_num(st.get("accurateLongBalls")),
                        crosses_completed=_num(st.get("accurateCross")),
                        dribbles_completed=_num(st.get("wonContest")),
                        fouls_won=_num(st.get("wasFouled")),
                        tackles=_num(st.get("totalTackle")),
                        interceptions=_num(st.get("interceptionWon")),
                        clearances=_num(st.get("totalClearance")),
                        blocks=_num(st.get("outfielderBlock")),
                        ball_recoveries=_num(st.get("ballRecovery")),
                        possession_won_in_midfield=_num(st.get("possessionWonAttThird") or st.get("ballRecovery")),
                        aerial_duels_won=aerial_won,
                        aerial_duels_total=aerial_won + aerial_lost,
                        ground_duels_won=ground_won,
                        ground_duels_total=ground_total,
                        goals_conceded=goals_conceded,
                        psxg_minus_ga_override=(
                            _num(st.get("goalsPrevented"))
                            if st.get("goalsPrevented") is not None
                            else None
                        ),
                        saves=saves,
                        shots_on_target_against=sot_against,
                        crosses_stopped=_num(st.get("goodHighClaim")),
                        crosses_faced=_num(st.get("goodHighClaim")) + _num(st.get("punches")),
                        defensive_actions_outside_box=_num(st.get("totalKeeperSweeper")),
                        sources=[self.name],
                    )
                )

        if not players:
            raise DataSourceError("SofaScore: no player statistics found in lineups")

        return SourceResult(source_name=self.name, match_info=match_info, players=players)
