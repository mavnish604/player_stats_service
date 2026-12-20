from __future__ import annotations

import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import logging
import math
import time
from typing import Any

from bs4 import BeautifulSoup
import httpx
import pandas as pd
import psycopg
from psycopg import sql

from player_stats.config import settings
from player_stats.engine.stats_calculator import StatsCalculator
from player_stats.models.competitions import COMPETITIONS, CompetitionCode, CompetitionInfo
from player_stats.models.positions import POSITION_METRICS, PositionGroup
from player_stats.models.stats import RawPlayerMatchStats
from player_stats.resilience.cache import MatchCache
from player_stats.sources.base import DEFAULT_HEADERS, MatchQuery, normalize_name
from player_stats.sources.espn import ESPNAdapter
from player_stats.sources.fotmob import FotMobAdapter

logger = logging.getLogger(__name__)

PLAYER_POSITION_OVERRIDES: dict[str, PositionGroup] = {
    "pedri": PositionGroup.CM,
    "rodri": PositionGroup.CM,
    "rodrigo hernandez": PositionGroup.CM,
    "gerard martin": PositionGroup.FB,
    "gerrad martin": PositionGroup.FB,
}

SCHEMA_SQL = """
CREATE SCHEMA IF NOT EXISTS rankings;

CREATE TABLE IF NOT EXISTS rankings.players (
    player_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_name TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS players_name_idx ON rankings.players (player_name);

CREATE TABLE IF NOT EXISTS rankings.player_team_keys (
    player_name TEXT NOT NULL,
    team TEXT NOT NULL,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    PRIMARY KEY (player_name, team)
);

CREATE TABLE IF NOT EXISTS rankings.cam (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    xa_p90 DOUBLE PRECISION,
    xg_chain_p90 DOUBLE PRECISION,
    key_passes_p90 DOUBLE PRECISION,
    fouls_won_p90 DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS cam_player_season_team_idx ON rankings.cam (player_id, season, team);

CREATE TABLE IF NOT EXISTS rankings.cb (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    aerial_duels_won DOUBLE PRECISION,
    clearances DOUBLE PRECISION,
    blocks DOUBLE PRECISION,
    pass_accuracy_pct DOUBLE PRECISION,
    goals_conceded_p90 DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS cb_player_season_team_idx ON rankings.cb (player_id, season, team);

CREATE TABLE IF NOT EXISTS rankings.cm (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    xg_buildup_p90 DOUBLE PRECISION,
    pass_accuracy_pct DOUBLE PRECISION,
    progressive_plus_long_passes_p90 DOUBLE PRECISION,
    interceptions_p90 DOUBLE PRECISION,
    possession_won_in_midfield_p90 DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS cm_player_season_team_idx ON rankings.cm (player_id, season, team);

CREATE TABLE IF NOT EXISTS rankings.dm (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    tackles_plus_interceptions_p90 DOUBLE PRECISION,
    ground_duels_won_pct DOUBLE PRECISION,
    pass_accuracy_pct DOUBLE PRECISION,
    ball_recoveries_p90 DOUBLE PRECISION,
    xg_buildup_p90 DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS dm_player_season_team_idx ON rankings.dm (player_id, season, team);

CREATE TABLE IF NOT EXISTS rankings.fb (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    tackles DOUBLE PRECISION,
    interceptions DOUBLE PRECISION,
    ground_duels_won DOUBLE PRECISION,
    pass_accuracy_pct DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS fb_player_season_team_idx ON rankings.fb (player_id, season, team);

CREATE TABLE IF NOT EXISTS rankings.gk (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    psxg_minus_ga_p90 DOUBLE PRECISION,
    save_pct DOUBLE PRECISION,
    crosses_stopped_pct DOUBLE PRECISION,
    defensive_actions_outside_box_p90 DOUBLE PRECISION,
    overall_pass_accuracy_pct DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS gk_player_season_team_idx ON rankings.gk (player_id, season, team);

CREATE TABLE IF NOT EXISTS rankings.st (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    npxg_p90 DOUBLE PRECISION,
    goal_conversion_rate DOUBLE PRECISION,
    sot_p90 DOUBLE PRECISION,
    touches_in_box_p90 DOUBLE PRECISION,
    aerial_duel_won_pct DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS st_player_season_team_idx ON rankings.st (player_id, season, team);

CREATE TABLE IF NOT EXISTS rankings.wb (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    crosses_completed DOUBLE PRECISION,
    xa DOUBLE PRECISION,
    dribbles_completed DOUBLE PRECISION,
    interceptions_p90 DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS wb_player_season_team_idx ON rankings.wb (player_id, season, team);

CREATE TABLE IF NOT EXISTS rankings.winger (
    ranking_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    player_id BIGINT NOT NULL REFERENCES rankings.players(player_id),
    season TEXT NOT NULL,
    team TEXT NOT NULL,
    competitions TEXT NOT NULL,
    matches_played INTEGER,
    minutes_played DOUBLE PRECISION,
    avg_rating DOUBLE PRECISION,
    goals INTEGER,
    assists INTEGER,
    position_score DOUBLE PRECISION,
    xa_p90 DOUBLE PRECISION,
    succ_dribbles_p90 DOUBLE PRECISION,
    key_passes_p90 DOUBLE PRECISION,
    npxg_p90 DOUBLE PRECISION,
    crosses_completed_p90 DOUBLE PRECISION,
    calculated_score INTEGER
);
CREATE UNIQUE INDEX IF NOT EXISTS winger_player_season_team_idx ON rankings.winger (player_id, season, team);
"""

_SUM_FIELDS = [
    "minutes_played",
    "goals",
    "assists",
    "shots",
    "shots_on_target",
    "xg",
    "npxg",
    "xa",
    "touches_in_box",
    "key_passes",
    "passes_completed",
    "passes_attempted",
    "progressive_passes",
    "long_passes_completed",
    "crosses_completed",
    "dribbles_completed",
    "fouls_won",
    "tackles",
    "interceptions",
    "clearances",
    "blocks",
    "ball_recoveries",
    "possession_won_in_midfield",
    "aerial_duels_won",
    "aerial_duels_total",
    "ground_duels_won",
    "ground_duels_total",
    "goals_conceded",
    "saves",
    "shots_on_target_against",
    "crosses_stopped",
    "crosses_faced",
    "defensive_actions_outside_box",
]


def _clean_val(val: Any) -> Any:
    if val is None:
        return None
    if isinstance(val, float) and (math.isnan(val) or math.isinf(val)):
        return None
    if pd.isna(val):
        return None
    return val


async def _fetch_league_finished_matches(
    client: httpx.AsyncClient, comp: CompetitionInfo
) -> list[dict[str, Any]]:
    url = f"https://www.fotmob.com/leagues/{comp.fotmob_id}/matches/league"
    resp = await client.get(url, timeout=20.0)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    script = soup.find("script", id="__NEXT_DATA__")
    if not script or not script.string:
        return []
    nd = json.loads(script.string)
    props = (nd.get("props") or {}).get("pageProps") or {}
    all_matches = (
        (props.get("fixtures") or {}).get("allMatches")
        or (props.get("matches") or {}).get("allMatches")
        or []
    )
    return [m for m in all_matches if (m.get("status") or {}).get("finished") and m.get("pageUrl")]


async def _fetch_match_players(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    adapter: FotMobAdapter,
    espn_adapter: ESPNAdapter,
    cache: MatchCache,
    comp: CompetitionInfo,
    match_meta: dict[str, Any],
    season: str,
) -> tuple[CompetitionCode, list[RawPlayerMatchStats]]:
    match_id = str(match_meta["id"])
    cache_key = f"sync:{season}:{comp.code.value}:{match_id}"
    cached, _ = await cache.get(cache_key, allow_stale=True)
    if cached is not None and cached.get("players"):
        return comp.code, [RawPlayerMatchStats(**p) for p in cached["players"]]
    if cached is not None and cached.get("checked_espn"):
        return comp.code, []

    match_date = None
    utc_str = (match_meta.get("status") or {}).get("utcTime")
    if utc_str:
        try:
            match_date = datetime.fromisoformat(utc_str.replace("Z", "+00:00")).date()
        except ValueError:
            pass

    url = f"https://www.fotmob.com{match_meta['pageUrl']}"
    query = MatchQuery(
        competition=comp,
        season=season,
        home_team=(match_meta.get("home") or {}).get("name", "Home"),
        away_team=(match_meta.get("away") or {}).get("name", "Away"),
        match_date=match_date,
        match_id=match_id,
    )

    async with sem:
        fotmob_players: list[RawPlayerMatchStats] = []
        if cached is None:
            for attempt in range(3):
                try:
                    resp = await client.get(url, timeout=20.0)
                    if resp.status_code in (429, 500, 502, 503, 504):
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    if resp.status_code != 200:
                        break
                    soup = BeautifulSoup(resp.text, "lxml")
                    script = soup.find("script", id="__NEXT_DATA__")
                    if not script or not script.string:
                        break
                    nd = json.loads(script.string)
                    props = (nd.get("props") or {}).get("pageProps") or {}
                    if (props.get("content") or {}).get("playerStats"):
                        res = adapter._parse_match_details(props, query, match_id)
                        fotmob_players = res.players
                    break
                except Exception:
                    if attempt < 2:
                        await asyncio.sleep(0.5 * (2**attempt))

        if fotmob_players:
            await cache.set(
                cache_key,
                {"players": [p.model_dump(mode="json") for p in fotmob_players]},
                ttl_seconds=86400 * 30,
            )
            return comp.code, fotmob_players

        if espn_adapter.supports_competition(comp) and comp.code != CompetitionCode.COUPE_DE_FRANCE:
            try:
                espn_res = await espn_adapter.fetch_match_stats(
                    query.model_copy(update={"match_id": None})
                )
                if espn_res.players:
                    await cache.set(
                        cache_key,
                        {"players": [p.model_dump(mode="json") for p in espn_res.players]},
                        ttl_seconds=86400 * 30,
                    )
                    return comp.code, espn_res.players
            except Exception:
                pass

        await cache.set(
            cache_key,
            {"players": [], "checked_espn": True},
            ttl_seconds=86400 * 30,
        )
        return comp.code, []


def _aggregate_season_players(
    match_results: list[tuple[CompetitionCode, list[RawPlayerMatchStats]]],
) -> tuple[list[RawPlayerMatchStats], dict[str, dict[str, Any]]]:
    buckets: dict[str, list[tuple[CompetitionCode, RawPlayerMatchStats]]] = defaultdict(list)

    for comp_code, players in match_results:
        for p in players:
            if p.minutes_played <= 0:
                continue
            key = f"{normalize_name(p.player_name)}|{normalize_name(p.team)}"
            buckets[key].append((comp_code, p))

    aggregated_raw: list[RawPlayerMatchStats] = []
    extra_meta: dict[str, dict[str, Any]] = {}

    for key, entries in buckets.items():
        latest = entries[-1][1]
        pos_counts = Counter(p.position for _, p in entries)
        dominant_pos = PLAYER_POSITION_OVERRIDES.get(
            normalize_name(latest.player_name), pos_counts.most_common(1)[0][0]
        )
        team_counts = Counter(p.team for _, p in entries)
        dominant_team = team_counts.most_common(1)[0][0]
        comps = sorted({c.value for c, _ in entries})
        ratings = [p.rating for _, p in entries if p.rating is not None]
        avg_rating = round(sum(ratings) / len(ratings), 2) if ratings else None

        totals: dict[str, float] = {f: 0.0 for f in _SUM_FIELDS}
        xg_chain_vals: list[float] = []
        xg_buildup_vals: list[float] = []
        psxg_vals: list[float] = []
        psxg_diff_vals: list[float] = []

        for _, p in entries:
            for f in _SUM_FIELDS:
                totals[f] += float(getattr(p, f) or 0.0)
            if p.xg_chain is not None:
                xg_chain_vals.append(p.xg_chain)
            if p.xg_buildup is not None:
                xg_buildup_vals.append(p.xg_buildup)
            if p.psxg is not None:
                psxg_vals.append(p.psxg)
            if p.psxg_minus_ga_override is not None:
                psxg_diff_vals.append(p.psxg_minus_ga_override)

        agg = RawPlayerMatchStats(
            player_id=key,
            player_name=latest.player_name,
            team=dominant_team,
            position=dominant_pos,
            raw_position=dominant_pos.value,
            rating=avg_rating,
            xg_chain=sum(xg_chain_vals) if xg_chain_vals else None,
            xg_buildup=sum(xg_buildup_vals) if xg_buildup_vals else None,
            psxg=sum(psxg_vals) if psxg_vals else None,
            psxg_minus_ga_override=sum(psxg_diff_vals) if psxg_diff_vals else None,
            sources=["fotmob"],
            **totals,
        )
        aggregated_raw.append(agg)
        extra_meta[key] = {
            "competitions": ",".join(comps),
            "matches_played": len(entries),
        }

    return aggregated_raw, extra_meta


def _dedupe_and_resolve_player_ids(
    cur: psycopg.Cursor,
    incoming_keys: list[tuple[str, str]],
) -> dict[tuple[str, str], int]:
    """Resolve player_ids using accent/case-insensitive matching and merge existing duplicates."""
    cur.execute("SELECT player_name, team, player_id FROM rankings.player_team_keys ORDER BY player_id ASC")
    existing_rows = cur.fetchall()

    norm_groups: dict[tuple[str, str], list[tuple[str, str, int]]] = defaultdict(list)
    for k_name, k_team, pid in existing_rows:
        norm_groups[(normalize_name(k_name), normalize_name(k_team))].append((k_name, k_team, pid))

    duplicate_pids: list[int] = []
    canonical_by_norm: dict[tuple[str, str], tuple[str, str, int]] = {}
    for norm_key, entries in norm_groups.items():
        canonical_by_norm[norm_key] = entries[0]
        for _, _, dup_pid in entries[1:]:
            duplicate_pids.append(dup_pid)

    if duplicate_pids:
        for pos in PositionGroup:
            cur.execute(
                sql.SQL("DELETE FROM rankings.{} WHERE player_id = ANY(%s)").format(
                    sql.Identifier(pos.value.lower())
                ),
                (duplicate_pids,),
            )
        cur.execute("DELETE FROM rankings.player_team_keys WHERE player_id = ANY(%s)", (duplicate_pids,))
        cur.execute("DELETE FROM rankings.players WHERE player_id = ANY(%s)", (duplicate_pids,))

    player_ids: dict[tuple[str, str], int] = {}
    to_insert: list[tuple[str, str]] = []
    for name, team in incoming_keys:
        norm_key = (normalize_name(name), normalize_name(team))
        if norm_key in canonical_by_norm:
            player_ids[(name, team)] = canonical_by_norm[norm_key][2]
        else:
            to_insert.append((name, team))

    if to_insert:
        cur.execute(
            "CREATE TEMP TABLE new_player_keys ("
            "player_name TEXT NOT NULL, team TEXT NOT NULL) ON COMMIT DROP"
        )
        with cur.copy("COPY new_player_keys (player_name, team) FROM STDIN") as copy:
            for item in to_insert:
                copy.write_row(item)
        cur.execute(
            """
            CREATE TEMP TABLE inserted_player_keys ON COMMIT DROP AS
            SELECT n.player_name, n.team,
                   nextval(pg_get_serial_sequence('rankings.players', 'player_id')) AS player_id
            FROM new_player_keys n
            """
        )
        cur.execute(
            "INSERT INTO rankings.players (player_id, player_name) OVERRIDING SYSTEM VALUE "
            "SELECT player_id, player_name FROM inserted_player_keys"
        )
        cur.execute(
            "INSERT INTO rankings.player_team_keys (player_name, team, player_id) "
            "SELECT player_name, team, player_id FROM inserted_player_keys"
        )
        cur.execute("SELECT player_name, team, player_id FROM inserted_player_keys")
        for name, team, pid in cur.fetchall():
            player_ids[(name, team)] = pid

    return player_ids


def _upsert_rankings_postgres(
    db_url: str,
    season: str,
    stats_by_pos: dict[PositionGroup, list[dict[str, Any]]],
) -> dict[str, int]:
    """Upsert players, provisional keys, and position stats into Postgres without touching calculated_score."""
    with psycopg.connect(db_url, connect_timeout=15) as conn:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL)
            cur.execute("SELECT pg_advisory_xact_lock(hashtext('rankings.import_season'))")

            keys = sorted(
                {
                    (str(row["player_name"]), str(row["team"]))
                    for rows in stats_by_pos.values()
                    for row in rows
                }
            )
            player_ids = _dedupe_and_resolve_player_ids(cur, keys)

            # Remove stale rows from other position tables if a player's dominant position changed
            cur.execute(
                "CREATE TEMP TABLE synced_positions ("
                "player_id BIGINT NOT NULL, team TEXT NOT NULL, pos TEXT NOT NULL, "
                "PRIMARY KEY (player_id, team)) ON COMMIT DROP"
            )
            pos_rows = []
            seen_sp: set[tuple[int, str]] = set()
            for pos, rows in stats_by_pos.items():
                for row in rows:
                    pid = player_ids[(str(row["player_name"]), str(row["team"]))]
                    t_name = str(row["team"])
                    if (pid, t_name) not in seen_sp:
                        seen_sp.add((pid, t_name))
                        pos_rows.append((pid, t_name, pos.value))
            with cur.copy("COPY synced_positions (player_id, team, pos) FROM STDIN") as copy:
                for pr in pos_rows:
                    copy.write_row(pr)
            for pos in PositionGroup:
                cur.execute(
                    sql.SQL(
                        "DELETE FROM rankings.{} t "
                        "USING synced_positions sp "
                        "WHERE t.season = %s AND t.player_id = sp.player_id "
                        "AND t.team = sp.team AND sp.pos <> %s"
                    ).format(sql.Identifier(pos.value.lower())),
                    (season, pos.value),
                )

            counts: dict[str, int] = {}
            for pos, rows in stats_by_pos.items():
                if not rows:
                    counts[pos.value] = 0
                    continue
                table = pos.value.lower()
                metric_fields = [m.key for m in POSITION_METRICS[pos]]
                stat_fields = [
                    "matches_played",
                    "minutes_played",
                    "avg_rating",
                    "goals",
                    "assists",
                    "position_score",
                    *metric_fields,
                ]
                columns = ["player_id", "season", "team", "competitions", *stat_fields]
                updates = ["competitions", *stat_fields]

                statement = sql.SQL(
                    "INSERT INTO rankings.{} ({}) VALUES ({}) "
                    "ON CONFLICT (player_id, season, team) DO UPDATE SET {}"
                ).format(
                    sql.Identifier(table),
                    sql.SQL(", ").join(map(sql.Identifier, columns)),
                    sql.SQL(", ").join(sql.Placeholder() for _ in columns),
                    sql.SQL(", ").join(
                        sql.SQL("{} = EXCLUDED.{}").format(sql.Identifier(c), sql.Identifier(c))
                        for c in updates
                    ),
                )

                batch = []
                seen_batch: set[int] = set()
                for row in rows:
                    pkey = (str(row["player_name"]), str(row["team"]))
                    pid = player_ids[pkey]
                    if pid in seen_batch:
                        continue
                    seen_batch.add(pid)
                    batch.append(
                        [
                            pid,
                            season,
                            str(row["team"]),
                            str(row["competitions"]),
                            *[_clean_val(row.get(f)) for f in stat_fields],
                        ]
                    )
                cur.executemany(statement, batch)
                counts[pos.value] = len(batch)
    return counts


async def sync_season_to_rankings_db(season: str = "2026-2027") -> dict[str, Any]:
    """Fetch all finished matches, compute stats, and upsert player stats to Postgres."""
    db_url = (settings.ranking_database_url or "").strip()
    if not db_url:
        raise RuntimeError("RANKING_DATABASE_URL is not configured")

    t0 = time.perf_counter()
    cache = MatchCache(db_path=settings.sync_cache_db_path, max_memory_items=4096)
    adapter = FotMobAdapter()
    espn_adapter = ESPNAdapter()
    espn_adapter.rate_limiter.max_requests = 120
    sem = asyncio.Semaphore(16)

    async with httpx.AsyncClient(headers=DEFAULT_HEADERS, follow_redirects=True) as client:
        league_matches = await asyncio.gather(
            *[_fetch_league_finished_matches(client, info) for info in COMPETITIONS.values()]
        )
        all_jobs = [
            (info, m)
            for info, matches in zip(COMPETITIONS.values(), league_matches)
            for m in matches
        ]
        match_results = await asyncio.gather(
            *[
                _fetch_match_players(client, sem, adapter, espn_adapter, cache, info, m, season)
                for info, m in all_jobs
            ]
        )

    matches_with_stats = sum(1 for _, pl in match_results if pl)
    agg_raw, extra_meta = _aggregate_season_players(match_results)
    computed = StatsCalculator.compute(agg_raw)

    by_pos_rows: dict[PositionGroup, list[dict[str, Any]]] = defaultdict(list)
    for out in computed:
        meta = extra_meta.get(out.raw_stats.player_id or "", {})
        row: dict[str, Any] = {
            "player_name": out.player_name,
            "team": out.team,
            "position": out.position.value,
            "competitions": meta.get("competitions", ""),
            "matches_played": int(meta.get("matches_played", 1)),
            "minutes_played": round(out.minutes_played, 1),
            "avg_rating": out.rating,
            "goals": int(out.goals),
            "assists": int(out.assists),
            "position_score": out.position_score,
        }
        for mdef in POSITION_METRICS[out.position]:
            row[mdef.key] = out.position_metrics.get(mdef.key)
        by_pos_rows[out.position].append(row)

    counts = await asyncio.to_thread(_upsert_rankings_postgres, db_url, season, by_pos_rows)
    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "season": season,
        "matches_total": len(all_jobs),
        "matches_with_stats": matches_with_stats,
        "counts": counts,
        "duration_seconds": elapsed,
    }


class RankingsSyncManager:
    """Manages background and on-demand rankings DB sync runs."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self.running: bool = False
        self.last_started_at: datetime | None = None
        self.last_finished_at: datetime | None = None
        self.last_status: str = "never_run"
        self.last_result: dict[str, Any] | None = None
        self.last_error: str | None = None

    async def trigger_background(self, season: str = "2026-2027") -> bool:
        if self.running or self._lock.locked():
            return False

        async def _runner() -> None:
            async with self._lock:
                self.running = True
                self.last_started_at = datetime.now(timezone.utc)
                self.last_status = "running"
                self.last_error = None
                try:
                    res = await sync_season_to_rankings_db(season=season)
                    self.last_result = res
                    self.last_status = "success"
                except Exception as exc:
                    logger.exception("Rankings DB sync failed: %s", exc)
                    self.last_error = str(exc)
                    self.last_status = "failed"
                finally:
                    self.last_finished_at = datetime.now(timezone.utc)
                    self.running = False

        self._task = asyncio.create_task(_runner())
        return True

    async def run_blocking(self, season: str = "2026-2027") -> dict[str, Any]:
        async with self._lock:
            self.running = True
            self.last_started_at = datetime.now(timezone.utc)
            self.last_status = "running"
            self.last_error = None
            try:
                res = await sync_season_to_rankings_db(season=season)
                self.last_result = res
                self.last_status = "success"
                return res
            except Exception as exc:
                self.last_error = str(exc)
                self.last_status = "failed"
                raise
            finally:
                self.last_finished_at = datetime.now(timezone.utc)
                self.running = False

    def status_dict(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "last_status": self.last_status,
            "last_started_at": self.last_started_at.isoformat() if self.last_started_at else None,
            "last_finished_at": self.last_finished_at.isoformat() if self.last_finished_at else None,
            "last_result": self.last_result,
            "last_error": self.last_error,
        }


if __name__ == "__main__":
    import argparse

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    parser = argparse.ArgumentParser(description="Sync season player stats into RANKING_DATABASE_URL.")
    parser.add_argument("--season", default="2026-2027", help="Season in YYYY-YYYY format")
    args = parser.parse_args()

    result = asyncio.run(sync_season_to_rankings_db(season=args.season))
    print(json.dumps(result, indent=2))
