from datetime import date, datetime
from typing import Any
from pydantic import BaseModel, Field

from player_stats.models.competitions import CompetitionCode
from player_stats.models.positions import PositionGroup


class RawPlayerMatchStats(BaseModel):
    """Canonical raw match-level statistics collected from one or more upstream sources."""

    player_id: str | None = None
    player_name: str
    team: str
    is_home: bool | None = None
    raw_position: str | None = None
    position: PositionGroup = PositionGroup.CM
    minutes_played: float = 0.0
    rating: float | None = None

    # Attacking & Shooting
    goals: float = 0.0
    assists: float = 0.0
    shots: float = 0.0
    shots_on_target: float = 0.0
    xg: float = 0.0
    npxg: float = 0.0
    xa: float = 0.0
    xg_chain: float | None = None
    xg_buildup: float | None = None
    touches_in_box: float = 0.0

    # Passing & Creation
    key_passes: float = 0.0
    passes_completed: float = 0.0
    passes_attempted: float = 0.0
    pass_accuracy_pct_override: float | None = None
    progressive_passes: float = 0.0
    long_passes_completed: float = 0.0
    crosses_completed: float = 0.0

    # Dribbling & Fouls
    dribbles_completed: float = 0.0
    fouls_won: float = 0.0

    # Defending & Duels
    tackles: float = 0.0
    interceptions: float = 0.0
    clearances: float = 0.0
    blocks: float = 0.0
    ball_recoveries: float = 0.0
    possession_won_in_midfield: float = 0.0
    aerial_duels_won: float = 0.0
    aerial_duels_total: float = 0.0
    ground_duels_won: float = 0.0
    ground_duels_total: float = 0.0
    goals_conceded: float = 0.0

    # Goalkeeper
    psxg: float | None = None
    psxg_minus_ga_override: float | None = None
    saves: float = 0.0
    shots_on_target_against: float = 0.0
    crosses_stopped: float = 0.0
    crosses_faced: float = 0.0
    defensive_actions_outside_box: float = 0.0

    # Provenance
    sources: list[str] = Field(default_factory=list)


class MatchInfo(BaseModel):
    match_id: str | None = None
    competition: CompetitionCode
    competition_name: str
    season: str
    match_date: date | None = None
    home_team: str
    away_team: str
    home_score: int | None = None
    away_score: int | None = None
    status: str = "finished"  # finished | live | scheduled


class ComputedMetrics(BaseModel):
    """All computed per-90, percentage, and composite metrics."""

    npxg_p90: float = 0.0
    xa_p90: float = 0.0
    xg_chain_p90: float | None = None
    xg_buildup_p90: float | None = None
    goal_conversion_rate: float = 0.0
    sot_p90: float = 0.0
    touches_in_box_p90: float = 0.0
    aerial_duel_won_pct: float = 0.0
    succ_dribbles_p90: float = 0.0
    key_passes_p90: float = 0.0
    crosses_completed_p90: float = 0.0
    fouls_won_p90: float = 0.0
    tackles_plus_interceptions_p90: float = 0.0
    ground_duels_won_pct: float = 0.0
    pass_accuracy_pct: float = 0.0
    ball_recoveries_p90: float = 0.0
    progressive_plus_long_passes_p90: float = 0.0
    interceptions_p90: float = 0.0
    possession_won_in_midfield_p90: float = 0.0
    aerial_duels_won: float = 0.0
    clearances: float = 0.0
    blocks: float = 0.0
    goals_conceded_p90: float = 0.0
    tackles: float = 0.0
    interceptions: float = 0.0
    ground_duels_won: float = 0.0
    crosses_completed: float = 0.0
    xa: float = 0.0
    dribbles_completed: float = 0.0
    psxg_minus_ga_p90: float | None = None
    save_pct: float = 0.0
    crosses_stopped_pct: float = 0.0
    defensive_actions_outside_box_p90: float = 0.0
    overall_pass_accuracy_pct: float = 0.0


class PlayerMatchStatsOut(BaseModel):
    player_name: str
    team: str
    is_home: bool | None = None
    position: PositionGroup
    raw_position: str | None = None
    minutes_played: float
    rating: float | None = None
    goals: float = 0.0
    assists: float = 0.0
    position_score: float | None = Field(
        default=None,
        description="0-100 Pandas-normalized performance score for the player's position.",
    )
    position_metrics: dict[str, float | None] = Field(
        default_factory=dict,
        description="Exact position-specific metrics from the specification.",
    )
    all_computed_metrics: ComputedMetrics
    raw_stats: RawPlayerMatchStats
    sources: list[str] = Field(default_factory=list)


class MatchStatsResponse(BaseModel):
    match: MatchInfo
    players: list[PlayerMatchStatsOut]
    total_players: int
    sources_used: list[str]
    cache_hit: bool = False
    stale_fallback: bool = False
    fetched_at: datetime
    warnings: list[str] = Field(default_factory=list)


class PlayerFilteredResponse(BaseModel):
    match: MatchInfo
    player: PlayerMatchStatsOut
    sources_used: list[str]
    cache_hit: bool = False
    stale_fallback: bool = False
    fetched_at: datetime
    metadata: dict[str, Any] = Field(default_factory=dict)
