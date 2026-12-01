from datetime import datetime
from typing import Any

import httpx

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


class ESPNAdapter(DataSourceAdapter):
    """ESPN public JSON API adapter covering Top 5 leagues, UCL, and domestic cups."""

    name = "espn"
    priority = 15
    BASE_URL = "https://site.api.espn.com/apis/site/v2/sports/soccer"

    def __init__(self) -> None:
        super().__init__(rpm=30)

    def supports_competition(self, comp: CompetitionInfo) -> bool:
        return comp.espn_slug is not None

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        if not query.competition.espn_slug:
            raise DataSourceError(f"ESPN does not support {query.competition.code.value}")

        slug = query.competition.espn_slug
        async with httpx.AsyncClient() as client:
            event = await self._find_event(client, slug, query)
            event_id = str(event["id"])

            resp = await self._request_with_retry(
                client,
                "GET",
                f"{self.BASE_URL}/{slug}/summary",
                params={"event": event_id},
            )
            return self._parse_summary(event, resp.json(), query, event_id)

    async def _find_event(
        self, client: httpx.AsyncClient, slug: str, query: MatchQuery
    ) -> dict[str, Any]:
        if query.match_id:
            return {"id": query.match_id}

        if query.match_date:
            dates_param = query.match_date.strftime("%Y%m%d")
            resp = await self._request_with_retry(
                client,
                "GET",
                f"{self.BASE_URL}/{slug}/scoreboard",
                params={"dates": dates_param, "limit": 200},
            )
            matched = self._match_in_events(resp.json().get("events") or [], query)
            if matched:
                return matched

        # Use /teams -> /teams/{id}/schedule (reliable across the whole season without 400 errors)
        teams_resp = await self._request_with_retry(
            client, "GET", f"{self.BASE_URL}/{slug}/teams", params={"limit": 100}
        )
        leagues = (teams_resp.json().get("sports") or [{}])[0].get("leagues") or [{}]
        teams = leagues[0].get("teams") or []

        target_team_id: str | None = None
        for t_entry in teams:
            t = t_entry.get("team") or {}
            t_name = t.get("displayName") or t.get("shortDisplayName") or t.get("name") or ""
            if names_match(t_name, query.home_team) or names_match(t_name, query.away_team):
                target_team_id = str(t["id"])
                break

        if target_team_id:
            sched_resp = await self._request_with_retry(
                client,
                "GET",
                f"{self.BASE_URL}/{slug}/teams/{target_team_id}/schedule",
                params={"season": query.season_start_year},
            )
            matched = self._match_in_events(sched_resp.json().get("events") or [], query)
            if matched:
                return matched

        # Final fallback: current scoreboard
        sb_resp = await self._request_with_retry(
            client, "GET", f"{self.BASE_URL}/{slug}/scoreboard"
        )
        matched = self._match_in_events(sb_resp.json().get("events") or [], query)
        if matched:
            return matched

        raise DataSourceError(
            f"ESPN: match {query.home_team} vs {query.away_team} not found in {slug}"
        )

    @staticmethod
    def _match_in_events(events: list[dict[str, Any]], query: MatchQuery) -> dict[str, Any] | None:
        for ev in events:
            comps = ev.get("competitions") or []
            if not comps:
                continue
            competitors = comps[0].get("competitors") or []
            home_obj = next((c for c in competitors if c.get("homeAway") == "home"), None)
            away_obj = next((c for c in competitors if c.get("homeAway") == "away"), None)
            if not home_obj or not away_obj:
                continue
            home_name = (home_obj.get("team") or {}).get("displayName", "")
            away_name = (away_obj.get("team") or {}).get("displayName", "")
            if names_match(home_name, query.home_team) and names_match(away_name, query.away_team):
                return ev
        return None

    def _parse_summary(
        self,
        event: dict[str, Any],
        summary: dict[str, Any],
        query: MatchQuery,
        event_id: str,
    ) -> SourceResult:
        header = summary.get("header") or {}
        comps = header.get("competitions") or event.get("competitions") or [{}]
        competitors = comps[0].get("competitors") or []
        home_obj = next((c for c in competitors if c.get("homeAway") == "home"), {})
        away_obj = next((c for c in competitors if c.get("homeAway") == "away"), {})

        home_team = (home_obj.get("team") or {}).get("displayName", query.home_team)
        away_team = (away_obj.get("team") or {}).get("displayName", query.away_team)
        home_score = int(home_obj["score"]) if home_obj.get("score") is not None else None
        away_score = int(away_obj["score"]) if away_obj.get("score") is not None else None

        status_type = ((comps[0].get("status") or {}).get("type") or {})
        completed = bool(status_type.get("completed"))
        if not completed and status_type.get("state") == "pre":
            raise DataSourceError(
                f"ESPN: match {home_team} vs {away_team} has not started yet (scheduled)"
            )

        match_date = query.match_date
        if not match_date and comps[0].get("date"):
            try:
                match_date = datetime.fromisoformat(
                    comps[0]["date"].replace("Z", "+00:00")
                ).date()
            except ValueError:
                pass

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
            status="finished" if completed else "live",
        )

        players: list[RawPlayerMatchStats] = []
        for r_block in summary.get("rosters") or []:
            is_home = r_block.get("homeAway") == "home"
            team_name = (r_block.get("team") or {}).get(
                "displayName", home_team if is_home else away_team
            )
            opp_score = (away_score or 0) if is_home else (home_score or 0)

            for entry in r_block.get("roster") or []:
                starter = bool(entry.get("starter"))
                subbed_in = bool(entry.get("subbedIn"))
                if not starter and not subbed_in:
                    continue

                athlete = entry.get("athlete") or {}
                pos_obj = entry.get("position") or athlete.get("position") or {}
                raw_pos = pos_obj.get("abbreviation") or pos_obj.get("displayName")

                stat_map = {
                    s.get("name"): _num(s.get("value"))
                    for s in (entry.get("stats") or [])
                    if s.get("name")
                }

                # Estimate minutes when ESPN doesn't emit explicit minutesPlayed
                mins = stat_map.get("minutesPlayed", 0.0)
                if mins <= 0:
                    mins = 90.0 if starter and not entry.get("subbedOut") else 45.0

                saves = stat_map.get("saves", 0.0)
                goals_conceded = stat_map.get("goalsConceded", float(opp_score))
                players.append(
                    RawPlayerMatchStats(
                        player_id=str(athlete.get("id")) if athlete.get("id") else None,
                        player_name=athlete.get("displayName", "Unknown"),
                        team=team_name,
                        is_home=is_home,
                        raw_position=raw_pos,
                        position=normalize_position(raw_pos),
                        minutes_played=mins,
                        goals=stat_map.get("totalGoals", stat_map.get("goals", 0.0)),
                        assists=stat_map.get("goalAssists", 0.0),
                        shots=stat_map.get("totalShots", 0.0),
                        shots_on_target=stat_map.get("shotsOnTarget", 0.0),
                        fouls_won=stat_map.get("foulsSuffered", 0.0),
                        goals_conceded=goals_conceded,
                        saves=saves,
                        shots_on_target_against=saves + goals_conceded,
                        sources=[self.name],
                    )
                )

        if not players:
            raise DataSourceError("ESPN: no player stats found in summary")

        return SourceResult(source_name=self.name, match_info=match_info, players=players)
