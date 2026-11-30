# Football Player Match Stats API

Production-grade FastAPI service for retrieving match-wise football player statistics across the **Top 5 European leagues**, **UEFA Champions League (plus UEL/UECL)**, and **domestic cup competitions**, with position-specific metrics powered by **Pandas** and a **multi-source fallback & merge architecture**.

## Supported Competitions
- **Top 5 Leagues**: `EPL` (Premier League), `LA_LIGA`, `BUNDESLIGA`, `SERIE_A`, `LIGUE_1`
- **European**: `UCL` (UEFA Champions League), `UEL`, `UECL`
- **Domestic Cups**: `FA_CUP`, `EFL_CUP`, `COPA_DEL_REY`, `DFB_POKAL`, `COPPA_ITALIA`, `COUPE_DE_FRANCE`

## Position-Specific Metrics
- **ST**: `npxg_p90`, `goal_conversion_rate`, `sot_p90`, `touches_in_box_p90`, `aerial_duel_won_pct`
- **Winger**: `xa_p90`, `succ_dribbles_p90`, `key_passes_p90`, `npxg_p90`, `crosses_completed_p90`
- **CAM**: `xa_p90`, `xg_chain_p90`, `key_passes_p90`, `fouls_won_p90`
- **DM**: `tackles_plus_interceptions_p90`, `ground_duels_won_pct`, `pass_accuracy_pct`, `ball_recoveries_p90`, `xg_buildup_p90`
- **CM**: `xg_buildup_p90`, `pass_accuracy_pct`, `progressive_plus_long_passes_p90`, `interceptions_p90`, `possession_won_in_midfield_p90`
- **CB**: `aerial_duels_won`, `clearances`, `blocks`, `pass_accuracy_pct`, `goals_conceded_p90` *(lower is better, inverted in Pandas)*
- **FB**: `tackles`, `interceptions`, `ground_duels_won`, `pass_accuracy_pct`
- **WB**: `crosses_completed`, `xa`, `dribbles_completed`, `interceptions_p90`
- **GK**: `psxg_minus_ga_p90`, `save_pct`, `crosses_stopped_pct`, `defensive_actions_outside_box_p90`, `overall_pass_accuracy_pct`

## Multi-Source Resilience
1. **FotMob** (`fotmob.com/api`) — Top 5 leagues, UCL, and domestic cups
2. **SofaScore** (`api.sofascore.com/api/v1`) — Top 5 leagues, UCL, and domestic cups
3. **FBref** (`fbref.com`) — HTML/Pandas match report tables
4. **Understat** (`understat.com`) — Top 5 leagues (`xGChain`, `xGBuildup`, `npxG`, `xA`)
5. **API-Football** (`v3.football.api-sports.io`) — Optional key-backed backup (`PLAYER_STATS_API_FOOTBALL_KEY`)
6. **L1 Memory + L2 SQLite Cache** — Fresh TTL caching plus **stale-while-error fallback** if all upstream providers are unreachable.

Each source is protected by an async **sliding-window rate limiter**, **exponential-backoff retries**, and a **circuit breaker** (`/api/v1/sources/status`).

## Running the Service
```bash
uv run uvicorn player_stats.main:app --host 0.0.0.0 --port 8000
```
Open interactive docs at `http://localhost:8000/docs`.

## Running Tests
```bash
uv run pytest -v
```
