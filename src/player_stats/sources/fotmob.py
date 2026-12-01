from datetime import datetime
import json
from typing import Any

from bs4 import BeautifulSoup
import httpx

from player_stats.config import settings
from player_stats.models.competitions import CompetitionInfo
from player_stats.models.positions import PositionGroup, normalize_position
from player_stats.models.stats import MatchInfo, RawPlayerMatchStats
from player_stats.sources.base import (
    DataSourceAdapter,
    DataSourceError,
    MatchQuery,
    SourceResult,
    names_match,
)


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, dict):
        if "stat" in val:
            return _safe_float(val.get("stat"), default)
        return _safe_float(val.get("value", default), default)
    s = str(val).strip().rstrip("%")
    # Handle "12/15" format by taking numerator
    if "/" in s:
        s = s.split("/")[0].strip()
    try:
        return float(s)
    except ValueError:
        return default


def _parse_fraction(val: Any) -> tuple[float, float]:
    """Parse '12/15', {'value': 12, 'total': 15}, or {'stat': {'value': 12, 'total': 15}}."""
    if isinstance(val, dict):
        if "stat" in val and isinstance(val["stat"], dict):
            val = val["stat"]
        if isinstance(val, dict) and "value" in val and "total" in val:
            return _safe_float(val.get("value")), _safe_float(val.get("total"))
        val = val.get("value", val.get("stat", ""))
    s = str(val or "").strip()
    if "/" in s:
        parts = s.split("/", 1)
        return _safe_float(parts[0]), _safe_float(parts[1])
    num = _safe_float(s)
    return num, num


def _map_fotmob_position(
    is_gk: bool, pos_id: int | None, usual_pos: int | None, raw_pos: Any
) -> PositionGroup:
    if is_gk or pos_id == 11 or usual_pos == 0:
        return PositionGroup.GK
    if isinstance(pos_id, int) and pos_id >= 20:
        row, col = divmod(pos_id, 10)
        if row in (2, 3):
            return PositionGroup.CB if 3 <= col <= 7 else PositionGroup.FB
        if row in (4, 5):
            if col in (1, 2, 8, 9):
                return PositionGroup.WB
            return PositionGroup.DM
        if row == 6:
            if col in (1, 2, 8, 9):
                return PositionGroup.WB
            return PositionGroup.DM
        if row == 7:
            return PositionGroup.CM if 3 <= col <= 7 else PositionGroup.WINGER
        if row in (8, 9):
            return PositionGroup.CAM if 4 <= col <= 6 else PositionGroup.WINGER
        if row >= 10:
            return PositionGroup.ST if 4 <= col <= 6 else PositionGroup.WINGER
    if isinstance(raw_pos, str) and not raw_pos.isdigit():
        return normalize_position(raw_pos)
    if usual_pos == 1:
        return PositionGroup.CB
    if usual_pos == 2:
        return PositionGroup.CM
    if usual_pos == 3:
        return PositionGroup.ST
    return PositionGroup.CM


class FotMobAdapter(DataSourceAdapter):
    """FotMob JSON API adapter covering Top 5 leagues, UCL, and domestic cups."""

    name = "fotmob"
    priority = 10
    BASE_URL = "https://www.fotmob.com/api/data"

    def __init__(self) -> None:
        super().__init__(rpm=settings.fotmob_rpm)

    def supports_competition(self, comp: CompetitionInfo) -> bool:
        return comp.fotmob_id is not None

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        if not query.competition.fotmob_id:
            raise DataSourceError(f"FotMob does not support {query.competition.code.value}")

        async with httpx.AsyncClient(follow_redirects=True) as client:
            match_id = query.match_id
            page_url: str | None = None
            if not match_id:
                match_id, page_url = await self._find_match_id(client, query)

            try:
                resp = await self._request_with_retry(
                    client,
                    "GET",
                    f"{self.BASE_URL}/matchDetails",
                    params={"matchId": match_id},
                )
                data = resp.json()
            except DataSourceError as exc:
                if ("401" in str(exc) or "403" in str(exc)) and page_url:
                    data = await self._fetch_next_data(client, f"https://www.fotmob.com{page_url}")
                else:
                    raise
            return self._parse_match_details(data, query, str(match_id))

    async def _fetch_next_data(self, client: httpx.AsyncClient, url: str) -> dict[str, Any]:
        resp = await self._request_with_retry(client, "GET", url)
        soup = BeautifulSoup(resp.text, "lxml")
        script = soup.find("script", id="__NEXT_DATA__")
        if not script or not script.string:
            raise DataSourceError(f"FotMob SSR: __NEXT_DATA__ not found at {url}")
        nd = json.loads(script.string)
        return (nd.get("props") or {}).get("pageProps") or {}

    async def _find_match_id(
        self, client: httpx.AsyncClient, query: MatchQuery
    ) -> tuple[str, str | None]:
        season_param = query.season_slash
        try:
            resp = await self._request_with_retry(
                client,
                "GET",
                f"{self.BASE_URL}/leagues",
                params={"id": query.competition.fotmob_id, "season": season_param},
            )
            data = resp.json()
        except DataSourceError as exc:
            if "401" in str(exc) or "403" in str(exc):
                data = await self._fetch_next_data(
                    client,
                    f"https://www.fotmob.com/leagues/{query.competition.fotmob_id}/matches/league",
                )
            else:
                raise

        fixtures = (
            data.get("matches", {}).get("allMatches")
            or data.get("fixtures", {}).get("allMatches")
            or []
        )

        for m in fixtures:
            home = (m.get("home") or {}).get("name", "")
            away = (m.get("away") or {}).get("name", "")
            if not (names_match(home, query.home_team) and names_match(away, query.away_team)):
                continue
            if query.match_date:
                utc_str = (m.get("status") or {}).get("utcTime", "")
                if utc_str:
                    try:
                        dt = datetime.fromisoformat(utc_str.replace("Z", "+00:00")).date()
                        if abs((dt - query.match_date).days) > 1:
                            continue
                    except ValueError:
                        pass
            return str(m["id"]), m.get("pageUrl")

        raise DataSourceError(
            f"FotMob: match {query.home_team} vs {query.away_team} not found in {query.competition.code.value}"
        )

    def _parse_match_details(
        self, data: dict[str, Any], query: MatchQuery, match_id: str
    ) -> SourceResult:
        general = data.get("general", {})
        home_team = (general.get("homeTeam") or {}).get("name", query.home_team)
        away_team = (general.get("awayTeam") or {}).get("name", query.away_team)
        home_id = (general.get("homeTeam") or {}).get("id")

        header = data.get("header", {})
        teams_hdr = header.get("teams", [{}, {}])
        home_score = teams_hdr[0].get("score") if len(teams_hdr) > 0 else None
        away_score = teams_hdr[1].get("score") if len(teams_hdr) > 1 else None

        status_obj = header.get("status", {})
        match_status = "finished" if status_obj.get("finished") else "live"

        match_date = query.match_date
        if not match_date and status_obj.get("utcTime"):
            try:
                match_date = datetime.fromisoformat(
                    status_obj["utcTime"].replace("Z", "+00:00")
                ).date()
            except ValueError:
                pass

        match_info = MatchInfo(
            match_id=match_id,
            competition=query.competition.code,
            competition_name=query.competition.name,
            season=query.season,
            match_date=match_date,
            home_team=home_team,
            away_team=away_team,
            home_score=home_score,
            away_score=away_score,
            status=match_status,
        )

        player_stats_map = (data.get("content") or {}).get("playerStats") or {}
        if not player_stats_map:
            if not status_obj.get("started"):
                raise DataSourceError(
                    f"FotMob: match {home_team} vs {away_team} has not started yet (scheduled)"
                )
            raise DataSourceError("FotMob: playerStats missing from matchDetails")

        players: list[RawPlayerMatchStats] = []
        for pid, pdata in player_stats_map.items():
            if not isinstance(pdata, dict):
                continue
            flat = self._flatten_stats(pdata.get("stats") or [])
            minutes = _safe_float(flat.get("minutes_played") or flat.get("minutes"))
            if minutes <= 0:
                continue

            team_id = pdata.get("teamId")
            is_home = (team_id == home_id) if home_id is not None and team_id is not None else None
            team_name = home_team if is_home else away_team

            raw_pos = pdata.get("position") or pdata.get("usualPosition")
            is_gk = bool(pdata.get("isGoalkeeper"))
            pos_id = pdata.get("positionId")
            usual_pos = pdata.get("usualPosition")
            pos = _map_fotmob_position(
                is_gk,
                int(pos_id) if isinstance(pos_id, int) else None,
                int(usual_pos) if isinstance(usual_pos, int) else None,
                raw_pos,
            )
            passes_comp, passes_att = _parse_fraction(
                flat.get("accurate_passes") or flat.get("passes")
            )
            aerial_won, aerial_total = _parse_fraction(
                flat.get("aerial_duels_won") or flat.get("aerials_won")
            )
            ground_won, ground_total = _parse_fraction(
                flat.get("ground_duels_won") or flat.get("duels_won")
            )
            dribbles_comp, _ = _parse_fraction(
                flat.get("successful_dribbles") or flat.get("dribbles_succeeded")
            )
            crosses_comp, _ = _parse_fraction(
                flat.get("accurate_crosses") or flat.get("crosses")
            )
            long_comp, _ = _parse_fraction(flat.get("accurate_long_balls"))

            goals_conceded = (
                (away_score or 0) if is_home else (home_score or 0)
            )
            if flat.get("goals_conceded") is not None:
                goals_conceded = _safe_float(flat.get("goals_conceded"))

            saves = _safe_float(flat.get("saves"))
            sot_against = _safe_float(
                flat.get("shots_on_target_against") or (saves + goals_conceded)
            )

            players.append(
                RawPlayerMatchStats(
                    player_id=str(pid),
                    player_name=pdata.get("name", "Unknown"),
                    team=team_name,
                    is_home=is_home,
                    raw_position=(
                        "GK"
                        if is_gk
                        else (str(pos_id) if pos_id is not None else (str(raw_pos) if raw_pos is not None else None))
                    ),
                    position=pos,
                    minutes_played=minutes,
                    rating=_safe_float(flat.get("fotmob_rating"), default=0.0) or None,
                    goals=_safe_float(flat.get("goals")),
                    assists=_safe_float(flat.get("assists")),
                    shots=_safe_float(flat.get("total_shots")),
                    shots_on_target=_safe_float(flat.get("shots_on_target")),
                    xg=_safe_float(flat.get("expected_goals_xg") or flat.get("xg")),
                    npxg=_safe_float(
                        flat.get("non_penalty_xg")
                        or flat.get("expected_goals_xg")
                        or flat.get("xg")
                    ),
                    xa=_safe_float(flat.get("expected_assists_xa") or flat.get("xa")),
                    touches_in_box=_safe_float(flat.get("touches_in_opposition_box")),
                    key_passes=_safe_float(flat.get("chances_created")),
                    passes_completed=passes_comp,
                    passes_attempted=passes_att,
                    progressive_passes=_safe_float(flat.get("passes_into_final_third")),
                    long_passes_completed=long_comp,
                    crosses_completed=crosses_comp,
                    dribbles_completed=dribbles_comp,
                    fouls_won=_safe_float(flat.get("was_fouled")),
                    tackles=_safe_float(flat.get("tackles_won") or flat.get("tackles")),
                    interceptions=_safe_float(flat.get("interceptions")),
                    clearances=_safe_float(flat.get("clearances")),
                    blocks=_safe_float(flat.get("blocks") or flat.get("shot_blocks")),
                    ball_recoveries=_safe_float(flat.get("recoveries")),
                    possession_won_in_midfield=_safe_float(
                        flat.get("possession_won_in_final_third") or flat.get("recoveries")
                    ),
                    aerial_duels_won=aerial_won,
                    aerial_duels_total=aerial_total,
                    ground_duels_won=ground_won,
                    ground_duels_total=ground_total,
                    goals_conceded=goals_conceded,
                    psxg=_safe_float(flat.get("expected_goals_on_target_faced"), default=0.0)
                    or None,
                    psxg_minus_ga_override=(
                        _safe_float(flat.get("goals_prevented"))
                        if flat.get("goals_prevented") is not None
                        else None
                    ),
                    saves=saves,
                    shots_on_target_against=sot_against,
                    crosses_stopped=_safe_float(
                        flat.get("keeper_high_claim")
                        or flat.get("high_claim")
                        or flat.get("high_claims")
                    ),
                    crosses_faced=(
                        _safe_float(
                            flat.get("keeper_high_claim")
                            or flat.get("high_claim")
                            or flat.get("high_claims")
                        )
                        + _safe_float(flat.get("punches"))
                    ),
                    defensive_actions_outside_box=_safe_float(flat.get("keeper_sweeper")),
                    sources=[self.name],
                )
            )

        if not players:
            raise DataSourceError("FotMob: no players with minutes > 0 found")

        return SourceResult(source_name=self.name, match_info=match_info, players=players)

    @staticmethod
    def _flatten_stats(stat_groups: list[dict[str, Any]]) -> dict[str, Any]:
        flat: dict[str, Any] = {}
        for group in stat_groups:
            stats_dict = group.get("stats") or {}
            if isinstance(stats_dict, dict):
                for label, info in stats_dict.items():
                    label_key = (
                        label.lower()
                        .replace("(", "")
                        .replace(")", "")
                        .replace("-", "_")
                        .replace(" ", "_")
                    )
                    if isinstance(info, dict):
                        val = info.get("stat") if "stat" in info else info
                        flat[label_key] = val
                        if info.get("key"):
                            flat[str(info["key"]).lower()] = val
                    else:
                        flat[label_key] = info
        if "rating_title" in flat and "fotmob_rating" not in flat:
            flat["fotmob_rating"] = flat["rating_title"]
        return flat
