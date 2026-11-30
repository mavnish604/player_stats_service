from enum import Enum
from pydantic import BaseModel, Field


class PositionGroup(str, Enum):
    ST = "ST"
    WINGER = "Winger"
    CAM = "CAM"
    DM = "DM"
    CM = "CM"
    CB = "CB"
    FB = "FB"
    WB = "WB"
    GK = "GK"


class MetricDefinition(BaseModel):
    key: str
    label: str
    lower_is_better: bool = False
    is_percentage: bool = False
    is_per_90: bool = False


POSITION_METRICS: dict[PositionGroup, list[MetricDefinition]] = {
    PositionGroup.ST: [
        MetricDefinition(key="npxg_p90", label="npxG p90", is_per_90=True),
        MetricDefinition(key="goal_conversion_rate", label="Goal Conversion Rate", is_percentage=True),
        MetricDefinition(key="sot_p90", label="SOT p90", is_per_90=True),
        MetricDefinition(key="touches_in_box_p90", label="Touches in the box p90", is_per_90=True),
        MetricDefinition(key="aerial_duel_won_pct", label="% aerial duel won", is_percentage=True),
    ],
    PositionGroup.WINGER: [
        MetricDefinition(key="xa_p90", label="xA p90", is_per_90=True),
        MetricDefinition(key="succ_dribbles_p90", label="Succ Dribbles p90", is_per_90=True),
        MetricDefinition(key="key_passes_p90", label="Key Passes p90", is_per_90=True),
        MetricDefinition(key="npxg_p90", label="npxG p90", is_per_90=True),
        MetricDefinition(key="crosses_completed_p90", label="Crosses Completed p90", is_per_90=True),
    ],
    PositionGroup.CAM: [
        MetricDefinition(key="xa_p90", label="xA p90", is_per_90=True),
        MetricDefinition(key="xg_chain_p90", label="xGChain p90", is_per_90=True),
        MetricDefinition(key="key_passes_p90", label="Key passes p90", is_per_90=True),
        MetricDefinition(key="fouls_won_p90", label="Fouls Won p90", is_per_90=True),
    ],
    PositionGroup.DM: [
        MetricDefinition(
            key="tackles_plus_interceptions_p90",
            label="Tackles + interceptions p90",
            is_per_90=True,
        ),
        MetricDefinition(key="ground_duels_won_pct", label="% Ground Duels Won %", is_percentage=True),
        MetricDefinition(key="pass_accuracy_pct", label="Pass Accu %", is_percentage=True),
        MetricDefinition(key="ball_recoveries_p90", label="Ball recoveries p90", is_per_90=True),
        MetricDefinition(key="xg_buildup_p90", label="xGBuildup p90", is_per_90=True),
    ],
    PositionGroup.CM: [
        MetricDefinition(key="xg_buildup_p90", label="xGBuildup p90", is_per_90=True),
        MetricDefinition(key="pass_accuracy_pct", label="Pass Accu %", is_percentage=True),
        MetricDefinition(
            key="progressive_plus_long_passes_p90",
            label="Progressive + long passes p90",
            is_per_90=True,
        ),
        MetricDefinition(key="interceptions_p90", label="Interceptions p90", is_per_90=True),
        MetricDefinition(
            key="possession_won_in_midfield_p90",
            label="Possession Won in midfield p90",
            is_per_90=True,
        ),
    ],
    PositionGroup.CB: [
        MetricDefinition(key="aerial_duels_won", label="Aerial Duels Won"),
        MetricDefinition(key="clearances", label="Clearances"),
        MetricDefinition(key="blocks", label="Blocks"),
        MetricDefinition(key="pass_accuracy_pct", label="Pass", is_percentage=True),
        MetricDefinition(
            key="goals_conceded_p90",
            label="Goals Conceded p90",
            lower_is_better=True,
            is_per_90=True,
        ),
    ],
    PositionGroup.FB: [
        MetricDefinition(key="tackles", label="Tackles"),
        MetricDefinition(key="interceptions", label="Interceptions"),
        MetricDefinition(key="ground_duels_won", label="Ground Duels"),
        MetricDefinition(key="pass_accuracy_pct", label="Pass Accuracy %", is_percentage=True),
    ],
    PositionGroup.WB: [
        MetricDefinition(key="crosses_completed", label="Crosses Completed"),
        MetricDefinition(key="xa", label="xA"),
        MetricDefinition(key="dribbles_completed", label="Dribbles Completed"),
        MetricDefinition(key="interceptions_p90", label="Interceptions p90", is_per_90=True),
    ],
    PositionGroup.GK: [
        MetricDefinition(key="psxg_minus_ga_p90", label="PSxG-GA p90", is_per_90=True),
        MetricDefinition(
            key="save_pct",
            label="Save % (Standard stop efficiency)",
            is_percentage=True,
        ),
        MetricDefinition(key="crosses_stopped_pct", label="Crosses Stopped %", is_percentage=True),
        MetricDefinition(
            key="defensive_actions_outside_box_p90",
            label="Defensive Actions Outside Box p90",
            is_per_90=True,
        ),
        MetricDefinition(
            key="overall_pass_accuracy_pct",
            label="Overall Pass Accuracy %",
            is_percentage=True,
        ),
    ],
}


_RAW_POSITION_ALIASES: dict[str, PositionGroup] = {
    "ST": PositionGroup.ST,
    "CF": PositionGroup.ST,
    "FW": PositionGroup.ST,
    "F": PositionGroup.ST,
    "STRIKER": PositionGroup.ST,
    "CENTER_FORWARD": PositionGroup.ST,
    "LW": PositionGroup.WINGER,
    "RW": PositionGroup.WINGER,
    "LM": PositionGroup.WINGER,
    "RM": PositionGroup.WINGER,
    "WINGER": PositionGroup.WINGER,
    "AM": PositionGroup.CAM,
    "CAM": PositionGroup.CAM,
    "ATTACKING_MIDFIELDER": PositionGroup.CAM,
    "DM": PositionGroup.DM,
    "CDM": PositionGroup.DM,
    "DEFENSIVE_MIDFIELDER": PositionGroup.DM,
    "CM": PositionGroup.CM,
    "M": PositionGroup.CM,
    "MF": PositionGroup.CM,
    "CENTRAL_MIDFIELDER": PositionGroup.CM,
    "CB": PositionGroup.CB,
    "DC": PositionGroup.CB,
    "CENTER_BACK": PositionGroup.CB,
    "DF": PositionGroup.CB,
    "D": PositionGroup.CB,
    "FB": PositionGroup.FB,
    "LB": PositionGroup.FB,
    "RB": PositionGroup.FB,
    "FULL_BACK": PositionGroup.FB,
    "WB": PositionGroup.WB,
    "LWB": PositionGroup.WB,
    "RWB": PositionGroup.WB,
    "WING_BACK": PositionGroup.WB,
    "GK": PositionGroup.GK,
    "G": PositionGroup.GK,
    "GOALKEEPER": PositionGroup.GK,
}


def normalize_position(raw_position: str | None) -> PositionGroup:
    """Map provider-specific position strings to our canonical 9 PositionGroup values."""
    if not raw_position:
        return PositionGroup.CM
    cleaned = raw_position.strip().upper().replace(" ", "_").replace("-", "_")
    # Handle comma-separated positions like "ST,RW"
    first = cleaned.split(",")[0].strip()
    return _RAW_POSITION_ALIASES.get(first, PositionGroup.CM)


class PositionProfile(BaseModel):
    position: PositionGroup
    metrics: list[MetricDefinition] = Field(default_factory=list)
