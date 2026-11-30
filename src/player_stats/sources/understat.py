import codecs
import json
import re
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


def _extract_understat_json(html: str, var_name: str) -> Any:
    pattern = rf"var\s+{var_name}\s*=\s*JSON\.parse\('([^']+)'\)"
    m = re.search(pattern, html)
    if not m:
        raise DataSourceError(f"Understat: variable {var_name} not found in HTML")
    decoded = codecs.decode(m.group(1), "unicode_escape")
    return json.loads(decoded)


def _num(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


class UnderstatAdapter(DataSourceAdapter):
    """Understat adapter for Top 5 leagues (provides xGChain, xGBuildup, npxG, xA, key passes)."""

    name = "understat"
    priority = 40
    BASE_URL = "https://understat.com"

    def __init__(self) -> None:
        super().__init__(rpm=settings.understat_rpm)

    def supports_competition(self, comp: CompetitionInfo) -> bool:
        return comp.understat_slug is not None

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        if not query.competition.understat_slug:
            raise DataSourceError(f"Understat does not support {query.competition.code.value}")

        async with httpx.AsyncClient(follow_redirects=True) as client:
            match_id = query.match_id
            match_meta: dict[str, Any] = {}
            if not match_id:
                match_meta = await self._find_match(client, query)
                match_id = str(match_meta["id"])

            resp = await self._request_with_retry(
                client, "GET", f"{self.BASE_URL}/match/{match_id}"
            )
            rosters = _extract_understat_json(resp.text, "rostersData")
            return self._parse_rosters(rosters, match_meta, query, match_id)

    async def _find_match(self, client: httpx.AsyncClient, query: MatchQuery) -> dict[str, Any]:
        slug = query.competition.understat_slug
        year = query.season_start_year
        resp = await self._request_with_retry(
            client, "GET", f"{self.BASE_URL}/league/{slug}/{year}"
        )
        dates_data = _extract_understat_json(resp.text, "datesData")
        for m in dates_data:
            home = (m.get("h") or {}).get("title", "")
            away = (m.get("a") or {}).get("title", "")
            if not (names_match(home, query.home_team) and names_match(away, query.away_team)):
                continue
            if query.match_date and m.get("datetime"):
                try:
                    dt = datetime.fromisoformat(m["datetime"]).date()
                    if abs((dt - query.match_date).days) > 1:
                        continue
                except ValueError:
                    pass
            return m

        raise DataSourceError(
            f"Understat: match {query.home_team} vs {query.away_team} not found"
        )

    def _parse_rosters(
        self,
        rosters: dict[str, Any],
        match_meta: dict[str, Any],
        query: MatchQuery,
        match_id: str,
    ) -> SourceResult:
        home_team = (match_meta.get("h") or {}).get("title", query.home_team)
        away_team = (match_meta.get("a") or {}).get("title", query.away_team)
        goals_obj = match_meta.get("goals") or {}
        home_score = int(goals_obj["h"]) if goals_obj.get("h") is not None else None
        away_score = int(goals_obj["a"]) if goals_obj.get("a") is not None else None

        match_info = MatchInfo(
            match_id=match_id,
            competition=query.competition.code,
            competition_name=query.competition.name,
            season=query.season,
            match_date=query.match_date,
            home_team=home_team,
            away_team=away_team,
            home_score=home_score,
            away_score=away_score,
            status="finished",
        )

        players: list[RawPlayerMatchStats] = []
        for side_key, is_home, team_name in [
            ("h", True, home_team),
            ("a", False, away_team),
        ]:
            side_players = rosters.get(side_key) or {}
            for pdata in side_players.values():
                minutes = _num(pdata.get("time"))
                if minutes <= 0:
                    continue
                raw_pos = pdata.get("position")
                xg = _num(pdata.get("xG"))
                players.append(
                    RawPlayerMatchStats(
                        player_id=str(pdata.get("player_id")) if pdata.get("player_id") else None,
                        player_name=pdata.get("player", "Unknown"),
                        team=team_name,
                        is_home=is_home,
                        raw_position=raw_pos,
                        position=normalize_position(raw_pos),
                        minutes_played=minutes,
                        goals=_num(pdata.get("goals")),
                        assists=_num(pdata.get("assists")),
                        shots=_num(pdata.get("shots")),
                        xg=xg,
                        npxg=xg,  # Understat rostersData xG; match-level npxG when available
                        xa=_num(pdata.get("xA")),
                        xg_chain=_num(pdata.get("xGChain")),
                        xg_buildup=_num(pdata.get("xGBuildup")),
                        key_passes=_num(pdata.get("key_passes")),
                        sources=[self.name],
                    )
                )

        if not players:
            raise DataSourceError("Understat: no players found in rostersData")

        return SourceResult(source_name=self.name, match_info=match_info, players=players)
