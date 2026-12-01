import numpy as np
import pandas as pd

from player_stats.models.positions import POSITION_METRICS, PositionGroup
from player_stats.models.stats import (
    ComputedMetrics,
    PlayerMatchStatsOut,
    RawPlayerMatchStats,
)


def _safe_div_pct(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    denom = denominator.replace(0, np.nan)
    res = (numerator / denom) * 100.0
    return res.fillna(0.0).clip(lower=0.0, upper=100.0).round(2)


def _round_nullable(series: pd.Series, decimals: int = 3) -> list[float | None]:
    out: list[float | None] = []
    for v in series:
        if pd.isna(v):
            out.append(None)
        else:
            out.append(round(float(v), decimals))
    return out


class StatsCalculator:
    """Pandas-powered engine for computing per-90, percentage, and position-specific stats."""

    @staticmethod
    def compute(raw_players: list[RawPlayerMatchStats]) -> list[PlayerMatchStatsOut]:
        if not raw_players:
            return []

        df = pd.DataFrame([p.model_dump() for p in raw_players])

        mins = df["minutes_played"].astype(float).clip(lower=0.0)
        p90 = np.where(mins > 0, 90.0 / mins, 0.0)
        p90_s = pd.Series(p90, index=df.index, dtype=float)

        # Attacking & Shooting
        df["npxg_p90"] = (df["npxg"].astype(float) * p90_s).round(3)
        df["xa_p90"] = (df["xa"].astype(float) * p90_s).round(3)
        df["goal_conversion_rate"] = _safe_div_pct(
            df["goals"].astype(float), df["shots"].astype(float)
        )
        df["sot_p90"] = (df["shots_on_target"].astype(float) * p90_s).round(3)
        df["touches_in_box_p90"] = (df["touches_in_box"].astype(float) * p90_s).round(3)
        df["aerial_duel_won_pct"] = _safe_div_pct(
            df["aerial_duels_won"].astype(float), df["aerial_duels_total"].astype(float)
        )

        # Winger & CAM
        df["succ_dribbles_p90"] = (df["dribbles_completed"].astype(float) * p90_s).round(3)
        df["key_passes_p90"] = (df["key_passes"].astype(float) * p90_s).round(3)
        df["crosses_completed_p90"] = (df["crosses_completed"].astype(float) * p90_s).round(3)
        df["fouls_won_p90"] = (df["fouls_won"].astype(float) * p90_s).round(3)

        xg_chain = pd.to_numeric(df["xg_chain"], errors="coerce")
        df["xg_chain_p90"] = xg_chain * p90_s
        xg_buildup = pd.to_numeric(df["xg_buildup"], errors="coerce")
        df["xg_buildup_p90"] = xg_buildup * p90_s

        # DM & CM
        df["tackles_plus_interceptions_p90"] = (
            (df["tackles"].astype(float) + df["interceptions"].astype(float)) * p90_s
        ).round(3)
        df["ground_duels_won_pct"] = _safe_div_pct(
            df["ground_duels_won"].astype(float), df["ground_duels_total"].astype(float)
        )

        computed_pass_acc = _safe_div_pct(
            df["passes_completed"].astype(float), df["passes_attempted"].astype(float)
        )
        override_pass = pd.to_numeric(df["pass_accuracy_pct_override"], errors="coerce")
        df["pass_accuracy_pct"] = np.where(
            (df["passes_attempted"].astype(float) <= 0) & override_pass.notna(),
            override_pass.fillna(0.0).clip(0.0, 100.0).round(2),
            computed_pass_acc,
        )
        df["overall_pass_accuracy_pct"] = df["pass_accuracy_pct"]

        df["ball_recoveries_p90"] = (df["ball_recoveries"].astype(float) * p90_s).round(3)
        df["progressive_plus_long_passes_p90"] = (
            (df["progressive_passes"].astype(float) + df["long_passes_completed"].astype(float))
            * p90_s
        ).round(3)
        df["interceptions_p90"] = (df["interceptions"].astype(float) * p90_s).round(3)
        df["possession_won_in_midfield_p90"] = (
            df["possession_won_in_midfield"].astype(float) * p90_s
        ).round(3)

        # CB / FB / WB raw & p90
        df["goals_conceded_p90"] = (df["goals_conceded"].astype(float) * p90_s).round(3)

        # GK
        psxg_num = pd.to_numeric(df["psxg"], errors="coerce")
        psxg_override = pd.to_numeric(df["psxg_minus_ga_override"], errors="coerce")
        psxg_diff = np.where(
            psxg_override.notna(),
            psxg_override,
            np.where(psxg_num.notna(), psxg_num - df["goals_conceded"].astype(float), np.nan),
        )
        df["psxg_minus_ga_p90"] = pd.Series(psxg_diff, index=df.index, dtype=float) * p90_s
        df["save_pct"] = _safe_div_pct(
            df["saves"].astype(float), df["shots_on_target_against"].astype(float)
        )
        df["crosses_stopped_pct"] = _safe_div_pct(
            df["crosses_stopped"].astype(float), df["crosses_faced"].astype(float)
        )
        df["defensive_actions_outside_box_p90"] = (
            df["defensive_actions_outside_box"].astype(float) * p90_s
        ).round(3)

        # Compute position-normalized 0-100 score in Pandas (handling lower_is_better)
        df["position_score"] = StatsCalculator._compute_position_scores(df)

        xg_chain_list = _round_nullable(df["xg_chain_p90"], 3)
        xg_buildup_list = _round_nullable(df["xg_buildup_p90"], 3)
        psxg_list = _round_nullable(df["psxg_minus_ga_p90"], 3)

        outputs: list[PlayerMatchStatsOut] = []
        for idx, raw_p in enumerate(raw_players):
            row = df.iloc[idx]
            computed = ComputedMetrics(
                npxg_p90=float(row["npxg_p90"]),
                xa_p90=float(row["xa_p90"]),
                xg_chain_p90=xg_chain_list[idx],
                xg_buildup_p90=xg_buildup_list[idx],
                goal_conversion_rate=float(row["goal_conversion_rate"]),
                sot_p90=float(row["sot_p90"]),
                touches_in_box_p90=float(row["touches_in_box_p90"]),
                aerial_duel_won_pct=float(row["aerial_duel_won_pct"]),
                succ_dribbles_p90=float(row["succ_dribbles_p90"]),
                key_passes_p90=float(row["key_passes_p90"]),
                crosses_completed_p90=float(row["crosses_completed_p90"]),
                fouls_won_p90=float(row["fouls_won_p90"]),
                tackles_plus_interceptions_p90=float(row["tackles_plus_interceptions_p90"]),
                ground_duels_won_pct=float(row["ground_duels_won_pct"]),
                pass_accuracy_pct=float(row["pass_accuracy_pct"]),
                ball_recoveries_p90=float(row["ball_recoveries_p90"]),
                progressive_plus_long_passes_p90=float(row["progressive_plus_long_passes_p90"]),
                interceptions_p90=float(row["interceptions_p90"]),
                possession_won_in_midfield_p90=float(row["possession_won_in_midfield_p90"]),
                aerial_duels_won=float(raw_p.aerial_duels_won),
                clearances=float(raw_p.clearances),
                blocks=float(raw_p.blocks),
                goals_conceded_p90=float(row["goals_conceded_p90"]),
                tackles=float(raw_p.tackles),
                interceptions=float(raw_p.interceptions),
                ground_duels_won=float(raw_p.ground_duels_won),
                crosses_completed=float(raw_p.crosses_completed),
                xa=float(raw_p.xa),
                dribbles_completed=float(raw_p.dribbles_completed),
                psxg_minus_ga_p90=psxg_list[idx],
                save_pct=float(row["save_pct"]),
                crosses_stopped_pct=float(row["crosses_stopped_pct"]),
                defensive_actions_outside_box_p90=float(row["defensive_actions_outside_box_p90"]),
                overall_pass_accuracy_pct=float(row["overall_pass_accuracy_pct"]),
            )

            computed_dict = computed.model_dump()
            pos_defs = POSITION_METRICS.get(raw_p.position, [])
            pos_metrics = {m.key: computed_dict.get(m.key) for m in pos_defs}

            score_val = row["position_score"]
            outputs.append(
                PlayerMatchStatsOut(
                    player_name=raw_p.player_name,
                    team=raw_p.team,
                    is_home=raw_p.is_home,
                    position=raw_p.position,
                    raw_position=raw_p.raw_position,
                    minutes_played=raw_p.minutes_played,
                    rating=raw_p.rating,
                    goals=float(raw_p.goals),
                    assists=float(raw_p.assists),
                    position_score=round(float(score_val), 2) if pd.notna(score_val) else None,
                    position_metrics=pos_metrics,
                    all_computed_metrics=computed,
                    raw_stats=raw_p,
                    sources=raw_p.sources,
                )
            )

        return outputs

    @staticmethod
    def _compute_position_scores(df: pd.DataFrame) -> pd.Series:
        """Normalize each position's metrics to [0, 100], inverting lower_is_better metrics."""
        scores = pd.Series(np.nan, index=df.index, dtype=float)

        for pos_val, group_idx in df.groupby("position").groups.items():
            pos = PositionGroup(pos_val) if isinstance(pos_val, str) else pos_val
            metric_defs = POSITION_METRICS.get(pos, [])
            if not metric_defs:
                continue

            sub = df.loc[group_idx]
            norm_cols: list[pd.Series] = []
            for m in metric_defs:
                if m.key not in sub.columns:
                    continue
                col = pd.to_numeric(sub[m.key], errors="coerce")
                if col.dropna().empty:
                    continue
                c_min = col.min()
                c_max = col.max()
                if c_max == c_min:
                    norm = pd.Series(50.0, index=sub.index)
                else:
                    norm = ((col - c_min) / (c_max - c_min)) * 100.0
                    if m.lower_is_better:
                        norm = 100.0 - norm
                norm_cols.append(norm.fillna(50.0))

            if norm_cols:
                combined = pd.concat(norm_cols, axis=1).mean(axis=1)
                scores.loc[group_idx] = combined

        return scores
