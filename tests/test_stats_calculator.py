from player_stats.engine.stats_calculator import StatsCalculator
from player_stats.models.positions import POSITION_METRICS, PositionGroup
from player_stats.models.stats import RawPlayerMatchStats


def test_all_nine_positions_have_exact_metrics():
    sample_players = [
        RawPlayerMatchStats(
            player_name="Striker One",
            team="Home",
            position=PositionGroup.ST,
            minutes_played=90,
            goals=2,
            shots=5,
            shots_on_target=3,
            npxg=1.2,
            touches_in_box=8,
            aerial_duels_won=3,
            aerial_duels_total=6,
        ),
        RawPlayerMatchStats(
            player_name="Winger One",
            team="Home",
            position=PositionGroup.WINGER,
            minutes_played=90,
            xa=0.45,
            npxg=0.35,
            dribbles_completed=4,
            key_passes=3,
            crosses_completed=2,
        ),
        RawPlayerMatchStats(
            player_name="CAM One",
            team="Home",
            position=PositionGroup.CAM,
            minutes_played=90,
            xa=0.5,
            xg_chain=1.1,
            key_passes=4,
            fouls_won=3,
        ),
        RawPlayerMatchStats(
            player_name="DM One",
            team="Home",
            position=PositionGroup.DM,
            minutes_played=90,
            tackles=4,
            interceptions=3,
            ground_duels_won=6,
            ground_duels_total=8,
            passes_completed=54,
            passes_attempted=60,
            ball_recoveries=9,
            xg_buildup=0.42,
        ),
        RawPlayerMatchStats(
            player_name="CM One",
            team="Home",
            position=PositionGroup.CM,
            minutes_played=90,
            xg_buildup=0.55,
            passes_completed=63,
            passes_attempted=70,
            progressive_passes=8,
            long_passes_completed=4,
            interceptions=2,
            possession_won_in_midfield=5,
        ),
        RawPlayerMatchStats(
            player_name="CB Solid",
            team="Home",
            position=PositionGroup.CB,
            minutes_played=90,
            aerial_duels_won=5,
            clearances=6,
            blocks=2,
            passes_completed=45,
            passes_attempted=50,
            goals_conceded=0,
        ),
        RawPlayerMatchStats(
            player_name="CB Leaky",
            team="Away",
            position=PositionGroup.CB,
            minutes_played=90,
            aerial_duels_won=5,
            clearances=6,
            blocks=2,
            passes_completed=45,
            passes_attempted=50,
            goals_conceded=3,
        ),
        RawPlayerMatchStats(
            player_name="FB One",
            team="Home",
            position=PositionGroup.FB,
            minutes_played=90,
            tackles=3,
            interceptions=2,
            ground_duels_won=5,
            passes_completed=36,
            passes_attempted=40,
        ),
        RawPlayerMatchStats(
            player_name="WB One",
            team="Home",
            position=PositionGroup.WB,
            minutes_played=45,
            crosses_completed=3,
            xa=0.25,
            dribbles_completed=2,
            interceptions=1,
        ),
        RawPlayerMatchStats(
            player_name="GK One",
            team="Home",
            position=PositionGroup.GK,
            minutes_played=90,
            psxg=1.8,
            goals_conceded=1,
            saves=4,
            shots_on_target_against=5,
            crosses_stopped=2,
            crosses_faced=4,
            defensive_actions_outside_box=2,
            passes_completed=24,
            passes_attempted=30,
        ),
    ]

    results = StatsCalculator.compute(sample_players)
    assert len(results) == len(sample_players)

    by_name = {r.player_name: r for r in results}

    # Verify every position has its exact metric keys
    for r in results:
        expected_keys = {m.key for m in POSITION_METRICS[r.position]}
        assert set(r.position_metrics.keys()) == expected_keys

    # ST checks
    st = by_name["Striker One"]
    assert st.position_metrics["npxg_p90"] == 1.2
    assert st.position_metrics["goal_conversion_rate"] == 40.0
    assert st.position_metrics["sot_p90"] == 3.0
    assert st.position_metrics["touches_in_box_p90"] == 8.0
    assert st.position_metrics["aerial_duel_won_pct"] == 50.0

    # CB lower-is-better check: CB Solid (0 GA) must score higher than CB Leaky (3 GA)
    cb_solid = by_name["CB Solid"]
    cb_leaky = by_name["CB Leaky"]
    assert cb_solid.position_score > cb_leaky.position_score

    # WB 45 mins -> interceptions p90 should double
    wb = by_name["WB One"]
    assert wb.position_metrics["interceptions_p90"] == 2.0

    # GK checks
    gk = by_name["GK One"]
    assert gk.position_metrics["psxg_minus_ga_p90"] == 0.8
    assert gk.position_metrics["save_pct"] == 80.0
    assert gk.position_metrics["crosses_stopped_pct"] == 50.0
    assert gk.position_metrics["defensive_actions_outside_box_p90"] == 2.0
    assert gk.position_metrics["overall_pass_accuracy_pct"] == 80.0


def test_zero_minutes_and_zero_denominators_safe():
    p = RawPlayerMatchStats(
        player_name="Sub Zero",
        team="Home",
        position=PositionGroup.ST,
        minutes_played=0,
        goals=0,
        shots=0,
    )
    res = StatsCalculator.compute([p])
    assert len(res) == 1
    assert res[0].position_metrics["npxg_p90"] == 0.0
    assert res[0].position_metrics["goal_conversion_rate"] == 0.0
