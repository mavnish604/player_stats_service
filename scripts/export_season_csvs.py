import asyncio
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
import time
from typing import Any

from bs4 import BeautifulSoup
import httpx
import pandas as pd

from player_stats.engine.stats_calculator import StatsCalculator
from player_stats.models.competitions import COMPETITIONS, CompetitionCode, CompetitionInfo
from player_stats.models.positions import POSITION_METRICS, PositionGroup
from player_stats.models.stats import RawPlayerMatchStats
from player_stats.resilience.cache import MatchCache
from player_stats.sources.base import DEFAULT_HEADERS, MatchQuery, normalize_name
from player_stats.sources.espn import ESPNAdapter
from player_stats.sources.fotmob import FotMobAdapter


OUTPUT_DIR = Path("exports/season_2026_2027")
CACHE_DB = "exports/season_export_cache.db"
SEASON = "2026-2027"
CONCURRENCY = 16

PLAYER_POSITION_OVERRIDES: dict[str, PositionGroup] = {
    "pedri": PositionGroup.CM,
    "rodri": PositionGroup.CM,
    "rodrigo hernandez": PositionGroup.CM,
    "gerard martin": PositionGroup.FB,
    "gerrad martin": PositionGroup.FB,
}


async def fetch_league_finished_matches(
    client: httpx.AsyncClient,
    comp: CompetitionInfo,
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


async def fetch_match_players(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    adapter: FotMobAdapter,
    espn_adapter: ESPNAdapter,
    cache: MatchCache,
    comp: CompetitionInfo,
    match_meta: dict[str, Any],
) -> tuple[CompetitionCode, list[RawPlayerMatchStats]]:
    match_id = str(match_meta["id"])
    cache_key = f"export:{comp.code.value}:{match_id}"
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

    page_url = match_meta["pageUrl"]
    url = f"https://www.fotmob.com{page_url}"
    query = MatchQuery(
        competition=comp,
        season=SEASON,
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

        # Fallback to ESPN when FotMob SSR lacks playerStats (skip amateur early Coupe de France ties)
        if espn_adapter.supports_competition(comp) and comp.code != CompetitionCode.COUPE_DE_FRANCE:
            try:
                espn_query = query.model_copy(update={"match_id": None})
                espn_res = await espn_adapter.fetch_match_stats(espn_query)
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


def aggregate_season_players(
    match_results: list[tuple[CompetitionCode, list[RawPlayerMatchStats]]],
) -> tuple[list[RawPlayerMatchStats], dict[str, dict[str, Any]]]:
    """Aggregate raw match stats into season totals per player."""
    buckets: dict[str, list[tuple[CompetitionCode, RawPlayerMatchStats]]] = defaultdict(list)

    for comp_code, players in match_results:
        for p in players:
            if p.minutes_played <= 0:
                continue
            key = f"{normalize_name(p.player_name)}|{normalize_name(p.team)}"
            buckets[key].append((comp_code, p))

    sum_fields = [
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

        totals: dict[str, float] = {f: 0.0 for f in sum_fields}
        xg_chain_vals: list[float] = []
        xg_buildup_vals: list[float] = []
        psxg_vals: list[float] = []
        psxg_diff_vals: list[float] = []

        for _, p in entries:
            for f in sum_fields:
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


async def main() -> None:
    t0 = time.perf_counter()
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    cache = MatchCache(db_path=CACHE_DB, max_memory_items=4096)
    adapter = FotMobAdapter()
    espn_adapter = ESPNAdapter()
    sem = asyncio.Semaphore(CONCURRENCY)

    async with httpx.AsyncClient(headers=DEFAULT_HEADERS, follow_redirects=True) as client:
        print("1. Fetching finished match lists across all 14 competitions...")
        league_tasks = [
            fetch_league_finished_matches(client, info) for info in COMPETITIONS.values()
        ]
        league_matches = await asyncio.gather(*league_tasks)

        all_jobs: list[tuple[CompetitionInfo, dict[str, Any]]] = []
        for info, matches in zip(COMPETITIONS.values(), league_matches):
            print(f"   {info.code.value:16s}: {len(matches)} finished matches")
            for m in matches:
                all_jobs.append((info, m))

        print(f"2. Fetching player stats for {len(all_jobs)} matches (concurrency={CONCURRENCY})...")
        match_tasks = [
            fetch_match_players(client, sem, adapter, espn_adapter, cache, info, m)
            for info, m in all_jobs
        ]
        match_results = await asyncio.gather(*match_tasks)

    with_stats = sum(1 for _, pl in match_results if pl)
    print(f"   Parsed player stats from {with_stats}/{len(all_jobs)} matches.")

    print("3. Aggregating season totals & computing Pandas position metrics...")
    agg_raw, extra_meta = aggregate_season_players(match_results)
    computed = StatsCalculator.compute(agg_raw)

    by_pos: dict[PositionGroup, list[dict[str, Any]]] = defaultdict(list)
    for out in computed:
        meta = extra_meta.get(out.raw_stats.player_id or "", {})
        row: dict[str, Any] = {
            "player_name": out.player_name,
            "team": out.team,
            "position": out.position.value,
            "competitions": meta.get("competitions", ""),
            "matches_played": meta.get("matches_played", 1),
            "minutes_played": round(out.minutes_played, 1),
            "avg_rating": out.rating,
            "goals": int(out.raw_stats.goals),
            "assists": int(out.raw_stats.assists),
            "position_score": out.position_score,
        }
        for mdef in POSITION_METRICS[out.position]:
            row[mdef.key] = out.position_metrics.get(mdef.key)
        by_pos[out.position].append(row)

    print("4. Writing position CSV files...")
    for pos, rows in by_pos.items():
        df = pd.DataFrame(rows)
        df = df.sort_values(
            by=["position_score", "minutes_played"], ascending=[False, False]
        ).reset_index(drop=True)
        out_path = OUTPUT_DIR / f"{pos.value}.csv"
        df.to_csv(out_path, index=False)
        print(f"   {out_path} -> {len(df)} players")

    elapsed = time.perf_counter() - t0
    print(f"Done in {elapsed:.1f}s!")


if __name__ == "__main__":
    asyncio.run(main())
