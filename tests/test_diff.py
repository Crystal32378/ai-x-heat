from ai_x_heat.compute import build_snapshot
from ai_x_heat.diff import build_diff
from ai_x_heat.store import dump_json, find_previous_snapshot

from helpers import bundle, make_config, post, user


def test_week_over_week_deltas_ranks_and_cohort_changes():
    config = make_config()
    previous = build_snapshot(
        config,
            bundle(
                [post("a", "a", created="2026-11-20T00:00:00Z", views=100, likes=10)],
                [user("a", 10), user("b", 5)],
            window={
                "timezone": "Asia/Taipei",
                "start": "2026-11-17T21:00:00+08:00",
                "end": "2026-11-24T21:00:00+08:00",
            },
            fetched_at="2026-11-24T21:00:00+08:00",
        ),
    )
    current = build_snapshot(
        config,
        bundle(
            [
                post("a2", "a", views=10, likes=1),
                post("b2", "b", views=1000, likes=10),
            ],
            [user("a", 15), user("b", 5)],
        ),
    )
    previous["accounts"].append(
        {
            "handle": "gone",
            "display_name": "Gone",
            "heat": 10,
            "heat_rank": 2,
            "metrics": {"followers": 3, "post_count": 1, "total_views": 1},
        }
    )
    diff = build_diff(current, previous)
    assert diff["week_id"] == "2026-12-01"
    assert diff["previous_week_id"] == "2026-11-24"
    by_handle = {row["handle"]: row for row in diff["accounts"]}
    ada = by_handle["a"]
    assert ada["metrics"]["followers"]["delta"] == 5
    assert ada["metrics"]["total_views"]["delta"] == 10 - 100
    assert ada["rank"]["delta"] < 0
    assert by_handle["b"]["entered_cohort"] is True
    assert by_handle["b"]["rank"]["current"] == 1
    assert diff["exited"] == [{"handle": "gone", "display_name": "Gone"}]
    assert diff["entered"] == []


def test_leaving_the_cohort_keeps_a_null_heat_delta():
    config = make_config()
    previous = build_snapshot(
        config,
            bundle(
                [post("old", "a", created="2026-11-20T00:00:00Z", views=50, likes=5)],
            window={
                "timezone": "Asia/Taipei",
                "start": "2026-11-17T21:00:00+08:00",
                "end": "2026-11-24T21:00:00+08:00",
            },
        ),
    )
    current = build_snapshot(config, bundle([]))
    diff = build_diff(current, previous)
    ada = next(row for row in diff["accounts"] if row["handle"] == "a")
    assert ada["left_cohort"] is True
    assert ada["heat"]["current"] is None
    assert ada["heat"]["previous"] is not None
    assert ada["heat"]["delta"] is None
    assert ada["rank"]["delta"] is None
    assert ada["metrics"]["post_count"]["delta"] == -1


def test_live_comparison_skips_example_snapshots(tmp_path):
    dump_json(
        tmp_path / "2026-11-24.json",
        {"meta": {"week_id": "2026-11-24", "example_data": True}},
    )
    dump_json(
        tmp_path / "2026-11-17.json",
        {"meta": {"week_id": "2026-11-17", "example_data": False}},
    )
    chosen, skipped = find_previous_snapshot(
        tmp_path, "2026-12-01", allow_example=False
    )
    assert chosen["meta"]["week_id"] == "2026-11-17"
    assert skipped == ["2026-11-24"]

    example_only, skipped_all = find_previous_snapshot(
        tmp_path, "2026-11-17", allow_example=False
    )
    assert example_only is None
    assert skipped_all == []

    chosen_example, _ = find_previous_snapshot(
        tmp_path, "2026-12-01", allow_example=True
    )
    assert chosen_example["meta"]["week_id"] == "2026-11-24"
