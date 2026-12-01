"""Built-in aggregators, and the registry a new metric plugs into."""

from __future__ import annotations

import statistics
from collections.abc import Callable
from typing import Any

from ai_x_heat.config import Metric
from ai_x_heat.errors import ConfigError

Aggregator = Callable[[list[dict], dict | None, Metric], Any]

AGGREGATORS: dict[str, Aggregator] = {}


def register_agg(name: str) -> Callable[[Aggregator], Aggregator]:
    """Register an aggregator that config/metrics.yaml can name under `agg`."""

    def decorate(fn: Aggregator) -> Aggregator:
        if name in AGGREGATORS:
            raise ConfigError(f"Aggregator {name!r} is already registered.")
        AGGREGATORS[name] = fn
        return fn

    return decorate


def available_aggs() -> list[str]:
    return sorted(AGGREGATORS)


def _series(posts: list[dict], field: str) -> list[float] | None:
    """Values of one post field. None if any counted post is missing it."""

    values: list[float] = []
    for post in posts:
        raw = (post.get("metrics") or {}).get(field)
        if raw is None:
            return None
        values.append(float(raw))
    return values


def _whole(value: float) -> int | float:
    if float(value).is_integer():
        return int(value)
    return value


@register_agg("user_field")
def agg_user_field(posts: list[dict], user: dict | None, spec: Metric) -> Any:
    if user is None or spec.field is None:
        return None
    return user.get(spec.field)


@register_agg("count")
def agg_count(posts: list[dict], user: dict | None, spec: Metric) -> int:
    return len(posts)


@register_agg("count_type")
def agg_count_type(posts: list[dict], user: dict | None, spec: Metric) -> int:
    return sum(1 for post in posts if post.get("type") == spec.field)


@register_agg("sum")
def agg_sum(posts: list[dict], user: dict | None, spec: Metric) -> int | float | None:
    values = _series(posts, spec.field or "")
    if values is None:
        return None
    return _whole(sum(values))


@register_agg("mean")
def agg_mean(posts: list[dict], user: dict | None, spec: Metric) -> float | None:
    values = _series(posts, spec.field or "")
    if values is None or not values:
        return None
    return statistics.fmean(values)


@register_agg("median")
def agg_median(posts: list[dict], user: dict | None, spec: Metric) -> float | None:
    values = _series(posts, spec.field or "")
    if values is None or not values:
        return None
    return float(statistics.median(values))


@register_agg("sum_fields")
def agg_sum_fields(posts: list[dict], user: dict | None, spec: Metric) -> int | float | None:
    total = 0.0
    for post in posts:
        metrics = post.get("metrics") or {}
        for field in spec.fields:
            raw = metrics.get(field)
            if raw is None:
                return None
            total += float(raw)
    return _whole(total)


@register_agg("ratio")
def agg_ratio(posts: list[dict], user: dict | None, spec: Metric) -> float | None:
    if not posts or not spec.denominator:
        return None
    numerator = 0.0
    denominator = 0.0
    for post in posts:
        metrics = post.get("metrics") or {}
        for field in spec.numerator:
            raw = metrics.get(field)
            if raw is None:
                return None
            numerator += float(raw)
        raw_den = metrics.get(spec.denominator)
        if raw_den is None:
            return None
        denominator += float(raw_den)
    if denominator == 0:
        return None
    return numerator / denominator
