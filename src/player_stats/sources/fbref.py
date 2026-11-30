import io
import re
from typing import Any

import httpx
import pandas as pd
from bs4 import BeautifulSoup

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
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _flatten_fbref_columns(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        new_cols = []
        for col in df.columns:
            parts = [str(c).strip() for c in col if not str(c).startswith("Unnamed:")]
            new_cols.append("_".join(parts) if parts else str(col[-1]))
        df.columns = new_cols
    return df


class FBrefAdapter(DataSourceAdapter):
    """FBref HTML/Pandas adapter covering Top 5 leagues, UCL, and domestic cups."""

    name = "fbref"
    priority = 30
    BASE_URL = "https://fbref.com"

    def __init__(self) -> None:
        super().__init__(rpm=settings.fbref_rpm)

    def supports_competition(self, comp: CompetitionInfo) -> bool:
        return comp.fbref_id is not None

    async def fetch_match_stats(self, query: MatchQuery) -> SourceResult:
        if not query.competition.fbref_id:
            raise DataSourceError(f"FBref does not support {query.competition.code.value}")

        async with httpx.AsyncClient(follow_redirects=True) as client:
            if query.match_id and query.match_id.startswith("http"):
                report_url = query.match_id
            elif query.match_id:
                report_url = f"{self.BASE_URL}/en/matches/{query.match_id}"
            else:
                report_url = await self._find_match_report_url(client, query)

            resp = await self._request_with_retry(client, "GET", report_url)
            return self._parse_match_report(resp.text, query, report_url)

    async def _find_match_report_url(self, client: httpx.AsyncClient, query: MatchQuery) -> str:
        comp_id = query.competition.fbref_id
        schedule_url = f"{self.BASE_URL}/en/comps/{comp_id}/{query.season}/schedule/"
        resp = await self._request_with_retry(client, "GET", schedule_url)
        soup = BeautifulSoup(resp.text, "lxml")

        table = soup.find("table", id=re.compile(r"^sched_"))
        if not table:
            raise DataSourceError("FBref: schedule table not found")

        for row in table.select("tbody tr"):
            if "thead" in (row.get("class") or []):
                continue
            home_cell = row.find("td", {"data-stat": "home_team"})
            away_cell = row.find("td", {"data-stat": "away_team"})
            if not home_cell or not away_cell:
                continue
            home_name = home_cell.get_text(strip=True)
            away_name = away_cell.get_text(strip=True)
            if not (names_match(home_name, query.home_team) and names_match(away_name, query.away_team)):
                continue

            report_cell = row.find("td", {"data-stat": "match_report"})
            if report_cell and report_cell.find("a"):
                href = report_cell.find("a")["href"]
                return f"{self.BASE_URL}{href}"

        raise DataSourceError(
            f"FBref: match report for {query.home_team} vs {query.away_team} not found"
        )

    def _parse_match_report(self, html: str, query: MatchQuery, url: str) -> SourceResult:
        soup = BeautifulSoup(html, "lxml")
        scorebox = soup.find("div", class_="scorebox")
        home_team = query.home_team
        away_team = query.away_team
        home_score = None
        away_score = None

        if scorebox:
            team_links = scorebox.select("strong a")
            if len(team_links) >= 2:
                home_team = team_links[0].get_text(strip=True)
                away_team = team_links[1].get_text(strip=True)
            scores = scorebox.select("div.score")
            if len(scores) >= 2:
                try:
                    home_score = int(scores[0].get_text(strip=True))
                    away_score = int(scores[1].get_text(strip=True))
                except ValueError:
                    pass

        match_info = MatchInfo(
            match_id=url.rstrip("/").split("/")[-1],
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

        # Parse all player stat tables (summary, passing, defense, possession, misc, keeper)
        tables = soup.find_all("table", id=re.compile(r"^stats_.*"))
        if not tables:
            raise DataSourceError("FBref: no player stat tables found in match report")

        player_map: dict[tuple[str, str], dict[str, Any]] = {}

        for tbl in tables:
            tbl_id = tbl.get("id", "")
            if "summary" in tbl_id:
                kind = "summary"
            elif "passing" in tbl_id and "types" not in tbl_id:
                kind = "passing"
            elif "defense" in tbl_id:
                kind = "defense"
            elif "possession" in tbl_id:
                kind = "possession"
            elif "misc" in tbl_id:
                kind = "misc"
            elif "keeper" in tbl_id:
                kind = "keeper"
            else:
                continue

            # Determine team side from table order or caption
            caption = tbl.find("caption")
            cap_text = caption.get_text(" ", strip=True) if caption else ""
            is_home = names_match(cap_text, home_team) if cap_text else None
            team_name = home_team if is_home else away_team

            try:
                dfs = pd.read_html(io.StringIO(str(tbl)))
            except ValueError:
                continue
            if not dfs:
                continue
            df = _flatten_fbref_columns(dfs[0])
            if "Player" not in df.columns:
                continue

            for _, row in df.iterrows():
                pname = str(row.get("Player", "")).strip()
                if not pname or pname == "Player" or "Players" in pname or pname == "nan":
                    continue
                mins = _num(row.get("Min"))
                if kind == "summary" and mins <= 0:
                    continue

                key = (team_name, pname)
                rec = player_map.setdefault(
                    key,
                    {
                        "player_name": pname,
                        "team": team_name,
                        "is_home": is_home,
                        "minutes": mins,
                    },
                )
                if mins > 0:
                    rec["minutes"] = mins

                if kind == "summary":
                    rec["raw_position"] = str(row.get("Pos", "")) if pd.notna(row.get("Pos")) else rec.get("raw_position")
                    rec["goals"] = _num(row.get("Performance_Gls", row.get("Gls")))
                    rec["assists"] = _num(row.get("Performance_Ast", row.get("Ast")))
                    rec["shots"] = _num(row.get("Performance_Sh", row.get("Sh")))
                    rec["shots_on_target"] = _num(row.get("Performance_SoT", row.get("SoT")))
                    rec["xg"] = _num(row.get("Expected_xG", row.get("xG")))
                    rec["npxg"] = _num(row.get("Expected_npxG", row.get("npxG")))
                    rec["xa"] = _num(row.get("Expected_xAG", row.get("xAG")))
                    rec["touches_in_box"] = _num(row.get("Touches_Att Pen", row.get("Att Pen")))
                    rec["dribbles_completed"] = _num(row.get("Take-Ons_Succ", row.get("Succ")))
                    rec["progressive_passes"] = _num(row.get("Passes_PrgP", row.get("PrgP")))
                    rec["passes_completed"] = _num(row.get("Passes_Cmp", row.get("Cmp")))
                    rec["passes_attempted"] = _num(row.get("Passes_Att", row.get("Att")))
                elif kind == "passing":
                    rec["key_passes"] = _num(row.get("KP"))
                    rec["crosses_completed"] = _num(row.get("CrsPA"))
                    rec["long_passes_completed"] = _num(row.get("Long_Cmp", row.get("Cmp.3")))
                    if not rec.get("passes_completed"):
                        rec["passes_completed"] = _num(row.get("Total_Cmp", row.get("Cmp")))
                        rec["passes_attempted"] = _num(row.get("Total_Att", row.get("Att")))
                elif kind == "defense":
                    rec["tackles"] = _num(row.get("Tackles_Tkl", row.get("Tkl")))
                    rec["interceptions"] = _num(row.get("Int"))
                    rec["blocks"] = _num(row.get("Blocks_Blocks", row.get("Blocks")))
                    rec["clearances"] = _num(row.get("Clr"))
                elif kind == "possession":
                    rec["touches_in_box"] = rec.get("touches_in_box") or _num(
                        row.get("Touches_Att Pen", row.get("Att Pen"))
                    )
                    rec["dribbles_completed"] = rec.get("dribbles_completed") or _num(
                        row.get("Take-Ons_Succ", row.get("Succ"))
                    )
                elif kind == "misc":
                    rec["fouls_won"] = _num(row.get("Performance_Fld", row.get("Fld")))
                    rec["ball_recoveries"] = _num(row.get("Performance_Recov", row.get("Recov")))
                    aerial_won = _num(row.get("Aerial Duels_Won", row.get("Won")))
                    aerial_lost = _num(row.get("Aerial Duels_Lost", row.get("Lost")))
                    rec["aerial_duels_won"] = aerial_won
                    rec["aerial_duels_total"] = aerial_won + aerial_lost
                elif kind == "keeper":
                    rec["raw_position"] = "GK"
                    rec["goals_conceded"] = _num(row.get("Shot Stopping_GA", row.get("GA")))
                    rec["saves"] = _num(row.get("Shot Stopping_Saves", row.get("Saves")))
                    rec["shots_on_target_against"] = _num(
                        row.get("Shot Stopping_SoTA", row.get("SoTA"))
                    )
                    psxg = row.get("Shot Stopping_PSxG", row.get("PSxG"))
                    rec["psxg"] = _num(psxg) if pd.notna(psxg) else None
                    rec["crosses_faced"] = _num(row.get("Crosses_Opp", row.get("Opp")))
                    rec["crosses_stopped"] = _num(row.get("Crosses_Stp", row.get("Stp")))
                    rec["defensive_actions_outside_box"] = _num(
                        row.get("Sweeper_#OPA", row.get("#OPA"))
                    )

        players: list[RawPlayerMatchStats] = []
        for rec in player_map.values():
            if rec.get("minutes", 0) <= 0:
                continue
            is_home = rec.get("is_home")
            opp_goals = (away_score or 0) if is_home else (home_score or 0)
            raw_pos = rec.get("raw_position")
            players.append(
                RawPlayerMatchStats(
                    player_name=rec["player_name"],
                    team=rec["team"],
                    is_home=is_home,
                    raw_position=raw_pos,
                    position=normalize_position(raw_pos),
                    minutes_played=rec["minutes"],
                    goals=rec.get("goals", 0.0),
                    assists=rec.get("assists", 0.0),
                    shots=rec.get("shots", 0.0),
                    shots_on_target=rec.get("shots_on_target", 0.0),
                    xg=rec.get("xg", 0.0),
                    npxg=rec.get("npxg", 0.0),
                    xa=rec.get("xa", 0.0),
                    touches_in_box=rec.get("touches_in_box", 0.0),
                    key_passes=rec.get("key_passes", 0.0),
                    passes_completed=rec.get("passes_completed", 0.0),
                    passes_attempted=rec.get("passes_attempted", 0.0),
                    progressive_passes=rec.get("progressive_passes", 0.0),
                    long_passes_completed=rec.get("long_passes_completed", 0.0),
                    crosses_completed=rec.get("crosses_completed", 0.0),
                    dribbles_completed=rec.get("dribbles_completed", 0.0),
                    fouls_won=rec.get("fouls_won", 0.0),
                    tackles=rec.get("tackles", 0.0),
                    interceptions=rec.get("interceptions", 0.0),
                    clearances=rec.get("clearances", 0.0),
                    blocks=rec.get("blocks", 0.0),
                    ball_recoveries=rec.get("ball_recoveries", 0.0),
                    aerial_duels_won=rec.get("aerial_duels_won", 0.0),
                    aerial_duels_total=rec.get("aerial_duels_total", 0.0),
                    goals_conceded=rec.get("goals_conceded", float(opp_goals)),
                    psxg=rec.get("psxg"),
                    saves=rec.get("saves", 0.0),
                    shots_on_target_against=rec.get("shots_on_target_against", 0.0),
                    crosses_stopped=rec.get("crosses_stopped", 0.0),
                    crosses_faced=rec.get("crosses_faced", 0.0),
                    defensive_actions_outside_box=rec.get("defensive_actions_outside_box", 0.0),
                    sources=[self.name],
                )
            )

        if not players:
            raise DataSourceError("FBref: parsed 0 players from match report")

        return SourceResult(source_name=self.name, match_info=match_info, players=players)
