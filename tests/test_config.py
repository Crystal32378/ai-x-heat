import yaml

from ai_x_heat.agg import AGGREGATORS, register_agg
from ai_x_heat.compute import build_snapshot
from ai_x_heat.config import config_from_dicts, load_config
from ai_x_heat.errors import ConfigError, HeatError

from helpers import ROOT, bundle, post

EXPECTED_HANDLES = [
    "elonmusk",
    "sama",
    "karpathy",
    "ylecun",
    "demishassabis",
    "DarioAmodei",
    "gdb",
    "AndrewYNg",
    "drfeifei",
    "sundarpichai",
    "satyanadella",
    "mustafasuleyman",
    "emollick",
    "swyx",
]

REQUIRED_METRICS = [
    "followers",
    "post_count",
    "original_count",
    "quote_count",
    "reply_count",
    "total_views",
    "avg_views",
    "median_views",
    "total_likes",
    "avg_likes",
    "median_likes",
    "total_reposts",
    "avg_reposts",
    "median_reposts",
    "total_replies",
    "avg_replies",
    "median_replies",
    "total_quotes",
    "avg_quotes",
    "median_quotes",
    "total_engagement",
    "engagement_rate",
]


def _docs():
    accounts = yaml.safe_load((ROOT / "config" / "accounts.yaml").read_text(encoding="utf-8"))
    metrics = yaml.safe_load((ROOT / "config" / "metrics.yaml").read_text(encoding="utf-8"))
    return accounts, metrics


def test_default_roster_window_and_heat_weights():
    config = load_config(ROOT)
    assert [account.handle for account in config.accounts] == EXPECTED_HANDLES
    assert config.timezone == "Asia/Taipei"
    assert config.window_days == 7
    assert config.counted_types == ("original", "quote", "reply")
    assert config.excluded_types == ("repost",)
    assert [(item.source, item.transform, item.weight) for item in config.heat_components] == [
        ("total_views", "log", 0.4),
        ("total_engagement", "log", 0.4),
        ("engagement_rate", "identity", 0.2),
    ]
    assert [metric.id for metric in config.metrics] == REQUIRED_METRICS
    for metric in config.metrics:
        assert any("\u4e00" <= char <= "\u9fff" for char in metric.label_zh)


def test_weights_must_sum_to_one_and_handles_must_be_unique():
    accounts, metrics = _docs()
    metrics["heat"]["components"][0]["weight"] = 0.5
    try:
        config_from_dicts(accounts, metrics)
    except ConfigError as exc:
        assert "sum to 1" in str(exc)
    else:
        raise AssertionError("expected ConfigError")

    accounts, metrics = _docs()
    accounts["accounts"].append(dict(accounts["accounts"][0]))
    try:
        config_from_dicts(accounts, metrics)
    except ConfigError as exc:
        assert "Duplicate" in str(exc)
    else:
        raise AssertionError("expected ConfigError")


def test_unknown_aggregator_points_at_the_plugin_slot():
    accounts, metrics = _docs()
    metrics["metrics"].append(
        {
            "id": "nope",
            "label_zh": "沒有",
            "label_en": "Nope",
            "format": "integer",
            "agg": "not_registered",
        }
    )
    config = config_from_dicts(accounts, metrics)
    try:
        build_snapshot(config, bundle([]))
    except HeatError as exc:
        assert "plugins.py" in str(exc)
    else:
        raise AssertionError("expected HeatError")


def test_registered_aggregator_is_available_from_config():
    if "double_posts_test" not in AGGREGATORS:

        @register_agg("double_posts_test")
        def double_posts_test(posts, user, spec):
            return len(posts) * 2

    accounts, metrics = _docs()
    metrics["metrics"].append(
        {
            "id": "double_posts",
            "label_zh": "兩倍發文",
            "label_en": "Double posts",
            "format": "integer",
            "agg": "double_posts_test",
            "highlight": True,
        }
    )
    config = config_from_dicts(accounts, metrics)
    snapshot = build_snapshot(
        config,
        bundle([post("p", "sama", views=10, likes=1)]),
    )
    sama = next(row for row in snapshot["accounts"] if row["handle"] == "sama")
    assert sama["metrics"]["double_posts"] == 2
    assert snapshot["columns"][-1]["id"] == "double_posts"
    assert snapshot["columns"][-1]["highlight"] is True
