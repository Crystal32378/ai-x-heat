"""Small configs and raw bundles for the math tests."""

from __future__ import annotations

from pathlib import Path

from ai_x_heat.config import (
    Account,
    DashboardConfig,
    FetchSettings,
    Group,
    HeatComponent,
    Metric,
    Paths,
)

ROOT = Path(__file__).resolve().parents[1]

WINDOW_START = "2026-11-24T21:00:00+08:00"
WINDOW_END = "2026-12-01T21:00:00+08:00"


def make_config(weights=(0.4, 0.4, 0.2)) -> DashboardConfig:
    metrics = (
        Metric("followers", "追蹤數", "Followers", "integer", "user_field", field="followers_count"),
        Metric("post_count", "發文數", "Posts", "integer", "count", highlight=True),
        Metric("original_count", "原創", "Originals", "integer", "count_type", field="original"),
        Metric("quote_count", "引用", "Quotes posted", "integer", "count_type", field="quote"),
        Metric("reply_count", "回覆", "Replies", "integer", "count_type", field="reply"),
        Metric("total_views", "總瀏覽", "Views", "integer", "sum", field="views", highlight=True),
        Metric("avg_views", "平均瀏覽", "Avg views", "integer", "mean", field="views"),
        Metric("median_views", "中位瀏覽", "Median views", "integer", "median", field="views"),
        Metric("total_likes", "總喜歡", "Likes", "integer", "sum", field="likes"),
        Metric("total_reposts", "總轉發", "Reposts", "integer", "sum", field="reposts"),
        Metric("total_replies", "總回覆", "Replies received", "integer", "sum", field="replies"),
        Metric("total_quotes", "總引用", "Quote posts", "integer", "sum", field="quotes"),
        Metric(
            "total_engagement",
            "總互動",
            "Engagement",
            "integer",
            "sum_fields",
            fields=("likes", "reposts", "replies", "quotes"),
            highlight=True,
        ),
        Metric(
            "engagement_rate",
            "互動率",
            "Engagement rate",
            "percent",
            "ratio",
            numerator=("likes", "reposts", "replies", "quotes"),
            denominator="views",
            highlight=True,
        ),
    )
    components = (
        HeatComponent("log_total_views", "total_views", "log", weights[0]),
        HeatComponent("log_total_engagement", "total_engagement", "log", weights[1]),
        HeatComponent("engagement_rate", "engagement_rate", "identity", weights[2]),
    )
    accounts = (
        Account("a", "Ada", "lab"),
        Account("b", "Bea", "lab"),
        Account("c", "Cy", "lab"),
        Account("d", "Dee", "lab"),
    )
    return DashboardConfig(
        timezone="Asia/Taipei",
        window_days=7,
        groups={"lab": Group("lab", "實驗室")},
        accounts=accounts,
        counted_types=("original", "quote", "reply"),
        excluded_types=("repost",),
        metrics=metrics,
        heat_scale=100,
        heat_components=components,
        top_post_rank_by="views",
        top_post_tie_break=("engagement", "likes", "id"),
        diff_fields=("followers", "post_count", "total_views", "total_engagement", "engagement_rate"),
        plugins=(),
        fetch=FetchSettings(),
        paths=Paths(),
    )


def user(handle: str, followers: int) -> dict:
    return {
        "id": f"user-{handle}",
        "username": handle,
        "name": handle,
        "followers_count": followers,
    }


def post(
    pid: str,
    author: str,
    created: str = "2026-11-26T00:00:00Z",
    kind: str = "original",
    views: int = 0,
    likes: int = 0,
    reposts: int = 0,
    replies: int = 0,
    quotes: int = 0,
    text: str = "[example]",
) -> dict:
    return {
        "id": pid,
        "author_username": author,
        "created_at": created,
        "type": kind,
        "text": text,
        "views": views,
        "likes": likes,
        "reposts": reposts,
        "replies": replies,
        "quotes": quotes,
    }


def bundle(posts: list[dict], users: list[dict] | None = None, **extra) -> dict:
    document = {
        "example_data": False,
        "source": "test",
        "fetched_at": WINDOW_END,
        "window": {
            "timezone": "Asia/Taipei",
            "start": WINDOW_START,
            "end": WINDOW_END,
        },
        "users": users or [],
        "posts": posts,
    }
    document.update(extra)
    return document


def by_handle(snapshot: dict) -> dict[str, dict]:
    return {row["handle"]: row for row in snapshot["accounts"]}
