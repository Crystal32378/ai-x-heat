from ai_x_heat.compute import build_snapshot

from helpers import WINDOW_END, WINDOW_START, bundle, by_handle, make_config, post, user


def test_counts_originals_quotes_and_replies_and_drops_reposts():
    config = make_config()
    raw = bundle(
        [
            post("o", "a", kind="original", views=10, likes=1),
            post("q", "a", kind="quote", views=10, likes=1),
            post("r", "a", kind="reply", views=10, likes=1),
            post("rt", "a", kind="repost", views=10_000, likes=9_000),
        ],
        [user("a", 50)],
    )
    row = by_handle(build_snapshot(config, raw))["a"]
    assert row["metrics"]["post_count"] == 3
    assert row["metrics"]["original_count"] == 1
    assert row["metrics"]["quote_count"] == 1
    assert row["metrics"]["reply_count"] == 1
    assert row["metrics"]["total_views"] == 30
    assert row["metrics"]["total_likes"] == 3
    assert row["posted"] is True


def test_window_is_inclusive_at_start_and_exclusive_at_end():
    config = make_config()
    raw = bundle(
        [
            post("before", "a", created="2026-11-24T12:59:59Z", views=1000),
            post("start", "a", created="2026-11-24T13:00:00Z", views=10),
            post("inside", "a", created="2026-12-01T12:59:59Z", views=1),
            post("end", "a", created="2026-12-01T13:00:00Z", views=2000),
        ]
    )
    # 2026-11-24T13:00:00Z == window start; 2026-12-01T13:00:00Z == window end.
    assert WINDOW_START.endswith("+08:00")
    assert WINDOW_END.endswith("+08:00")
    row = by_handle(build_snapshot(config, raw))["a"]
    assert row["metrics"]["post_count"] == 2
    assert row["metrics"]["total_views"] == 11


def test_mean_median_and_engagement_rate():
    config = make_config()
    raw = bundle(
        [
            post("p1", "a", views=10, likes=1, reposts=1, replies=1, quotes=1),
            post("p2", "a", views=20, likes=2, reposts=0, replies=0, quotes=0),
            post("p3", "a", views=30, likes=3, reposts=0, replies=0, quotes=0),
            post("p4", "a", views=100, likes=4, reposts=0, replies=0, quotes=0),
        ]
    )
    metrics = by_handle(build_snapshot(config, raw))["a"]["metrics"]
    assert metrics["total_views"] == 160
    assert metrics["avg_views"] == 40
    assert metrics["median_views"] == 25
    # 4 + 2 + 3 + 4 = 13, over 160 views.
    assert metrics["total_engagement"] == 13
    assert metrics["engagement_rate"] == 13 / 160


def test_zero_views_make_the_rate_empty_and_a_silent_account_has_no_average():
    config = make_config()
    raw = bundle(
        [post("z", "a", views=0, likes=5, reposts=0, replies=0, quotes=0)],
        [user("a", 0), user("c", 80)],
    )
    rows = by_handle(build_snapshot(config, raw))
    assert rows["a"]["metrics"]["engagement_rate"] is None
    assert rows["a"]["metrics"]["total_views"] == 0
    assert rows["a"]["metrics"]["total_engagement"] == 5
    assert rows["c"]["posted"] is False
    assert rows["c"]["metrics"]["post_count"] == 0
    assert rows["c"]["metrics"]["total_views"] == 0
    assert rows["c"]["metrics"]["avg_views"] is None
    assert rows["c"]["metrics"]["median_views"] is None
    assert rows["c"]["metrics"]["engagement_rate"] is None
    assert rows["c"]["metrics"]["followers"] == 80


def test_top_post_breaks_ties_by_engagement_then_smaller_id():
    config = make_config()
    raw = bundle(
        [
            post("b", "a", views=10, likes=1, text="low"),
            post("a", "a", views=10, likes=5, text="same likes, smaller id"),
            post("c", "a", views=10, likes=5, reposts=1, text="more engagement"),
            post("d", "a", views=9, likes=100, text="more likes but fewer views"),
        ]
    )
    top = by_handle(build_snapshot(config, raw))["a"]["top_post"]
    assert top["id"] == "c"
    assert top["url"] == "https://x.com/a/status/c"
    assert top["type_label_zh"] == "原創"

    tied = bundle(
        [
            post("b", "a", views=10, likes=5),
            post("a", "a", views=10, likes=5),
        ]
    )
    assert by_handle(build_snapshot(config, tied))["a"]["top_post"]["id"] == "a"


def test_handle_matching_is_case_insensitive_and_output_keeps_config_casing():
    config = make_config()
    raw = bundle(
        [post("p", "A", views=10, likes=1)],
        [user("A", 12)],
    )
    row = by_handle(build_snapshot(config, raw))["a"]
    assert row["metrics"]["post_count"] == 1
    assert row["metrics"]["followers"] == 12
    assert row["top_post"]["url"] == "https://x.com/a/status/p"


def test_missing_views_do_not_become_zero():
    config = make_config()
    raw = bundle(
        [
            {
                "id": "gap",
                "author_username": "a",
                "created_at": "2026-11-26T00:00:00Z",
                "type": "original",
                "text": "no views",
                "likes": 3,
                "reposts": 0,
                "replies": 0,
                "quotes": 0,
            }
        ]
    )
    row = by_handle(build_snapshot(config, raw))["a"]
    assert row["metrics"]["total_views"] is None
    assert row["heat"] is None
    assert "總瀏覽" in row["heat_note"]
