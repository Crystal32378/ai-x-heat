"""Heat math, with the formula written out here rather than imported."""

import math
from dataclasses import replace

from ai_x_heat.compute import build_snapshot
from ai_x_heat.config import HeatComponent
from ai_x_heat.heat import TRANSFORMS, normalize, register_transform, round_half_up

from helpers import bundle, by_handle, make_config, post, user


def _independent_heat(rows: dict[str, tuple[float, float, float]]) -> dict[str, float]:
    """rows: handle -> (views, engagement, rate). Rate may be 0 when undefined."""

    def logged(value: float) -> float:
        return math.log(max(value, 1.0))

    views = [logged(item[0]) for item in rows.values()]
    engagement = [logged(item[1]) for item in rows.values()]
    rates = [item[2] for item in rows.values()]

    def norm(values: list[float]) -> list[float]:
        low, high = min(values), max(values)
        if high == low:
            return [0.0 if high == 0 else 1.0 for _ in values]
        return [(value - low) / (high - low) for value in values]

    nv, ne, nr = norm(views), norm(engagement), norm(rates)
    scores = {}
    for index, handle in enumerate(rows):
        raw = 100 * (0.4 * nv[index] + 0.4 * ne[index] + 0.2 * nr[index])
        scores[handle] = round_half_up(raw, 2)
    return scores


def test_heat_matches_the_hand_formula_and_skips_people_who_did_not_post():
    config = make_config()
    raw = bundle(
        [
            post("a1", "a", views=1000, likes=100, reposts=10, replies=20, quotes=10),
            post("a-rt", "a", kind="repost", views=999999, likes=999999),
            post("b1", "b", views=100, likes=50, reposts=0, replies=0, quotes=0),
            post("d1", "d", kind="reply", views=0, likes=0, reposts=0, replies=0, quotes=0),
        ],
        [user("a", 1), user("b", 1), user("c", 1), user("d", 1)],
    )
    rows = by_handle(build_snapshot(config, raw))
    assert rows["a"]["metrics"]["total_engagement"] == 140
    assert rows["a"]["metrics"]["engagement_rate"] == 0.14
    assert rows["a"]["metrics"]["post_count"] == 1

    expected = _independent_heat(
        {
            "a": (1000, 140, 0.14),
            "b": (100, 50, 0.5),
            "d": (0, 0, 0),
        }
    )
    assert rows["a"]["heat"] == expected["a"] == 85.6
    assert rows["b"]["heat"] == expected["b"]
    assert f"{rows['b']['heat']:.2f}" == "78.33"
    assert rows["d"]["heat"] == expected["d"] == 0
    assert rows["c"]["heat"] is None
    assert rows["c"]["heat_rank"] is None
    assert rows["c"]["heat_note"] == "本週沒有計入的貼文"
    assert [rows[name]["heat_rank"] for name in ("a", "b", "d")] == [1, 2, 3]
    # The silent account must not move anyone else's score.
    assert rows["a"]["heat_components"]["log_total_views"] == 1
    assert rows["d"]["heat_components"]["log_total_views"] == 0


def test_a_single_poster_above_the_log_floor_scores_full_marks():
    config = make_config()
    # Engagement of 1 is ln(1) = 0, the floor, so that component stays 0
    # even when nobody else is in the cohort. Two likes clears the floor.
    raw = bundle([post("only", "a", views=10, likes=2)])
    row = by_handle(build_snapshot(config, raw))["a"]
    assert row["heat"] == 100
    assert row["heat_rank"] == 1
    assert row["heat_components"] == {
        "log_total_views": 1,
        "log_total_engagement": 1,
        "engagement_rate": 1,
    }


def test_tied_positive_cohort_shares_rank_one():
    config = make_config()
    raw = bundle(
        [
            post("a", "a", views=10, likes=2),
            post("b", "b", views=10, likes=2),
        ]
    )
    rows = by_handle(build_snapshot(config, raw))
    assert rows["a"]["heat"] == rows["b"]["heat"] == 100
    assert rows["a"]["heat_rank"] == rows["b"]["heat_rank"] == 1


def test_tied_zero_components_score_zero_and_views_still_separate_people():
    config = make_config()
    raw = bundle(
        [
            post("big", "a", views=100, likes=0),
            post("none", "b", views=0, likes=0),
        ]
    )
    rows = by_handle(build_snapshot(config, raw))
    assert rows["a"]["metrics"]["engagement_rate"] == 0
    assert rows["b"]["metrics"]["engagement_rate"] is None
    assert rows["a"]["heat"] == 40
    assert rows["b"]["heat"] == 0
    assert rows["b"]["heat_components"]["engagement_rate"] == 0


def test_weights_come_from_config():
    config = make_config(weights=(1.0, 0.0, 0.0))
    raw = bundle(
        [
            post("big", "a", views=100, likes=1),
            post("small", "b", views=1, likes=50),
        ]
    )
    rows = by_handle(build_snapshot(config, raw))
    assert rows["a"]["heat"] == 100
    assert rows["b"]["heat"] == 0


def test_normalize_ties():
    assert normalize([0, 0, 0]) == [0, 0, 0]
    assert normalize([4, 4]) == [1, 1]
    assert normalize([1, 3]) == [0, 1]


def test_custom_transform_is_a_plugin_point():
    if "square_test" not in TRANSFORMS:

        @register_transform("square_test")
        def square_test(value: float) -> float:
            return value * value

    config = replace(
        make_config(),
        heat_components=(HeatComponent("sq", "total_views", "square_test", 1.0),),
    )
    raw = bundle(
        [
            post("a", "a", views=2, likes=1),
            post("b", "b", views=4, likes=1),
        ]
    )
    rows = by_handle(build_snapshot(config, raw))
    assert rows["a"]["heat"] == 0
    assert rows["b"]["heat"] == 100
