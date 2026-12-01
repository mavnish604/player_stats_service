# Football Player Match Stats API — Integration Guide

**Base URL:** `https://player-stats-service-5cc984ca.fastapicloud.dev`  
**Interactive Docs (Swagger):** `https://player-stats-service-5cc984ca.fastapicloud.dev/docs`  
**OpenAPI JSON:** `https://player-stats-service-5cc984ca.fastapicloud.dev/openapi.json`

---

## 1. Authentication

All `/api/v1/*` endpoints require your API key in the `X-API-Key` request header.  
`/health` is public (no key required).

```http
X-API-Key: <your-api-key>
```

| Status | Meaning |
| --- | --- |
| `401 Unauthorized` | Missing `X-API-Key` header |
| `403 Forbidden` | Invalid `X-API-Key` |

> **Security Note:** Never expose `X-API-Key` in browser/frontend code. Call this API from your backend server or proxy.

---

## 2. Endpoints

### `GET /health` *(Public)*
Check service health and active upstream sources.
```json
{
  "status": "ok",
  "healthy_sources": 5,
  "total_sources": 6,
  "timestamp": "2026-11-30T21:40:40.661876+00:00"
}
```

### `GET /api/v1/competitions`
List all supported competitions. Optional query param: `competition_type=league|european|cup`.

**Supported `competition` codes:**
- **Top 5 Leagues (`league`):** `EPL`, `LA_LIGA`, `BUNDESLIGA`, `SERIE_A`, `LIGUE_1`
- **European (`european`):** `UCL`, `UEL`, `UECL`
- **Domestic Cups (`cup`):** `FA_CUP`, `EFL_CUP`, `COPA_DEL_REY`, `DFB_POKAL`, `COPPA_ITALIA`, `COUPE_DE_FRANCE`

### `GET /api/v1/positions`
List all 9 position groups and their exact tracked metrics.

### `GET /api/v1/matches/player-stats`
Fetch match-wise stats for **all players** in a match in a single request.

**Query Parameters:**
| Parameter | Required | Default | Description |
| --- | --- | --- | --- |
| `competition` | Yes | — | Competition code or name (e.g. `LA_LIGA`, `EPL`, `UCL`, `FA_CUP`) |
| `home_team` | Yes | — | Home team name (supports fuzzy matching & aliases like `Barca`, `Man City`) |
| `away_team` | Yes | — | Away team name |
| `season` | No | `2024-2025` | Season string (e.g. `2026-2027`) |
| `match_date` | No | `null` | Optional `YYYY-MM-DD` to disambiguate cup/rematch fixtures |
| `match_id` | No | `null` | Optional provider match ID |
| `position` | No | `null` | Filter by `ST`, `Winger`, `CAM`, `DM`, `CM`, `CB`, `FB`, `WB`, `GK` |
| `team` | No | `null` | Filter to one team |
| `min_minutes` | No | `0.0` | Minimum minutes played |
| `strategy` | No | `fallback` | `fallback` (fast, stops at first healthy source) or `merge` (combines multiple sources) |
| `enrich_xg_chain` | No | `true` | Enrich Top 5 league matches with `xGChain`/`xGBuildup` from Understat when available |
| `force_refresh` | No | `false` | Bypass fresh cache |

**Response Shape (`MatchStatsResponse`):**
```json
{
  "match": {
    "match_id": "5868149",
    "competition": "LA_LIGA",
    "competition_name": "La Liga",
    "season": "2026-2027",
    "match_date": "2026-11-29",
    "home_team": "Real Sociedad",
    "away_team": "Sevilla",
    "home_score": 2,
    "away_score": 1,
    "status": "finished"
  },
  "players": [
    {
      "player_name": "Odysseas Vlachodimos",
      "team": "Sevilla",
      "is_home": false,
      "position": "GK",
      "raw_position": "GK",
      "minutes_played": 90.0,
      "rating": 6.86,
      "position_score": 50.0,
      "position_metrics": {
        "psxg_minus_ga_p90": -1.02,
        "save_pct": 77.78,
        "crosses_stopped_pct": 0.0,
        "defensive_actions_outside_box_p90": 0.0,
        "overall_pass_accuracy_pct": 39.13
      },
      "all_computed_metrics": { "...": "..." },
      "raw_stats": { "...": "..." },
      "sources": ["fotmob"]
    }
  ],
  "total_players": 32,
  "sources_used": ["fotmob"],
  "cache_hit": false,
  "stale_fallback": false,
  "fetched_at": "2026-11-30T21:40:41.000000Z",
  "warnings": []
}
```

### `GET /api/v1/matches/player-stats/{player_name}`
Fetch stats for a **single player** in a match (supports fuzzy name matching).
- Same query parameters as `/api/v1/matches/player-stats` (`competition`, `home_team`, `away_team`, `season`, `match_date`, `strategy`), plus:
  - `position_override` *(optional)*: Evaluate the player under a specific position profile (e.g. `Winger` or `CAM`).

### `GET /api/v1/matches/top-performers`
Top players in the match ranked by `position_score` and `rating`.
- Query params: `competition`, `home_team`, `away_team`, `season`, `match_date`, `position` *(optional)*, `limit` *(default `5`, max `30`)*.

### `GET /api/v1/matches/compare`
Compare 2 or more players from the same match side-by-side.
- Query params: `players` *(repeated, min 2, e.g. `?players=Pedri&players=Gavi`)*, `competition`, `home_team`, `away_team`, `season`, `match_date`.

### Operations Endpoints
- `GET /api/v1/sources/status` — Circuit breaker state, success rate, and average latency for each upstream source.
- `POST /api/v1/sources/{source_name}/reset` — Manually reset a source's circuit breaker.

---

## 3. Position Metrics Reference (`position_metrics`)

| Position | Returned Keys |
| --- | --- |
| `ST` | `npxg_p90`, `goal_conversion_rate`, `sot_p90`, `touches_in_box_p90`, `aerial_duel_won_pct` |
| `Winger` | `xa_p90`, `succ_dribbles_p90`, `key_passes_p90`, `npxg_p90`, `crosses_completed_p90` |
| `CAM` | `xa_p90`, `xg_chain_p90`, `key_passes_p90`, `fouls_won_p90` |
| `DM` | `tackles_plus_interceptions_p90`, `ground_duels_won_pct`, `pass_accuracy_pct`, `ball_recoveries_p90`, `xg_buildup_p90` |
| `CM` | `xg_buildup_p90`, `pass_accuracy_pct`, `progressive_plus_long_passes_p90`, `interceptions_p90`, `possession_won_in_midfield_p90` |
| `CB` | `aerial_duels_won`, `clearances`, `blocks`, `pass_accuracy_pct`, `goals_conceded_p90` *(lower is better)* |
| `FB` | `tackles`, `interceptions`, `ground_duels_won`, `pass_accuracy_pct` |
| `WB` | `crosses_completed`, `xa`, `dribbles_completed`, `interceptions_p90` |
| `GK` | `psxg_minus_ga_p90`, `save_pct`, `crosses_stopped_pct`, `defensive_actions_outside_box_p90`, `overall_pass_accuracy_pct` |

---

## 4. Code Examples

### Python (`httpx`)
```python
import httpx

BASE_URL = "https://player-stats-service-5cc984ca.fastapicloud.dev"
API_KEY = "YOUR_API_KEY"

with httpx.Client(base_url=BASE_URL, headers={"X-API-Key": API_KEY}, timeout=30.0) as client:
    # All players in a match
    res = client.get(
        "/api/v1/matches/player-stats",
        params={
            "competition": "LA_LIGA",
            "home_team": "Real Sociedad",
            "away_team": "Sevilla",
            "season": "2026-2027",
        },
    )
    res.raise_for_status()
    data = res.json()
    for p in data["players"]:
        print(p["player_name"], p["position"], p["position_metrics"])
```

### JavaScript / TypeScript (`fetch`, server-side)
```ts
const BASE_URL = "https://player-stats-service-5cc984ca.fastapicloud.dev";

export async function getMatchPlayerStats(params: {
  competition: string;
  home_team: string;
  away_team: string;
  season?: string;
}) {
  const qs = new URLSearchParams({
    competition: params.competition,
    home_team: params.home_team,
    away_team: params.away_team,
    season: params.season ?? "2026-2027",
  });

  const res = await fetch(`${BASE_URL}/api/v1/matches/player-stats?${qs}`, {
    headers: { "X-API-Key": process.env.PLAYER_STATS_API_KEY! },
  });

  if (!res.ok) {
    throw new Error(`API error ${res.status}: ${await res.text()}`);
  }
  return res.json();
}
```
