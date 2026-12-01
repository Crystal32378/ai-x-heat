"""Heat score. Normalized only across people who posted in the window."""

from __future__ import annotations

import math
from collections.abc import Callable
from decimal import Decimal, ROUND_HALF_UP

from ai_x_heat.config import DashboardConfig
from ai_x_heat.errors import ConfigError

Transform = Callable[[float], float]
TRANSFORMS: dict[str, Transform] = {}


def register_transform(name: str) -> Callable[[Transform], Transform]:
    """Register a heat transform that config can name under `heat.components`."""

    def decorate(fn: Transform) -> Transform:
        if name in TRANSFORMS:
            raise ConfigError(f"Transform {name!r} is already registered.")
        TRANSFORMS[name] = fn
        return fn

    return decorate


@register_transform("identity")
def transform_identity(value: float) -> float:
    return float(value)


@register_transform("log")
def transform_log(value: float) -> float:
    """Natural log. The base does not change a later min-max normalization.

    Zero becomes ln(1) = 0, so a posted account with no views stays in the
    cohort instead of breaking the score.
    """

    if value < 0:
        raise ConfigError(f"log transform received a negative value ({value}).")
    return math.log(max(value, 1.0))


def round_half_up(value: float, places: int) -> float:
    quant = Decimal("1").scaleb(-places)
    rounded = Decimal(repr(value)).quantize(quant, rounding=ROUND_HALF_UP)
    return float(rounded)


def normalize(values: list[float]) -> list[float]:
    """Min-max to 0–1. A tied cohort scores 1, unless the shared value is 0."""

    low = min(values)
    high = max(values)
    if high == low:
        fill = 0.0 if high == 0 else 1.0
        return [fill for _ in values]
    span = high - low
    return [(value - low) / span for value in values]


def apply_heat(rows: list[dict], config: DashboardConfig) -> None:
    """Set heat, heat_rank, heat_components, and heat_note on each row."""

    for component in config.heat_components:
        if component.transform not in TRANSFORMS:
            known = ", ".join(sorted(TRANSFORMS))
            raise ConfigError(
                f"Unknown heat transform {component.transform!r}. "
                f"Known transforms: {known}. Register one with @register_transform."
            )

    cohort: list[dict] = []
    for row in rows:
        row["heat"] = None
        row["heat_rank"] = None
        row["heat_components"] = None
        if not row["posted"]:
            row["heat_note"] = "本週沒有計入的貼文"
            continue
        values, blocked = _component_values(row, config)
        if blocked is not None:
            label = config.metric(blocked).label_zh
            row["heat_note"] = f"缺少{label}，不列入熱度"
            continue
        row["_heat_values"] = values
        row["heat_note"] = None
        cohort.append(row)

    if not cohort:
        return

    norms = {
        component.id: normalize(
            [row["_heat_values"][component.id] for row in cohort]
        )
        for component in config.heat_components
    }
    for index, row in enumerate(cohort):
        components: dict[str, float] = {}
        score = 0.0
        for component in config.heat_components:
            norm = norms[component.id][index]
            components[component.id] = round_half_up(norm, 4)
            score += component.weight * norm
        row["heat_components"] = components
        row["heat"] = round_half_up(score * config.heat_scale, 2)
        del row["_heat_values"]

    _assign_ranks(rows)


def _component_values(
    row: dict, config: DashboardConfig
) -> tuple[dict[str, float], str | None]:
    values: dict[str, float] = {}
    for component in config.heat_components:
        raw = row["metrics"].get(component.source)
        if raw is None:
            # A missing log input is a data gap. A missing rate (no views)
            # still belongs in the cohort, and counts as zero for that share.
            if component.transform == "log":
                return {}, component.source
            raw = 0
        values[component.id] = TRANSFORMS[component.transform](float(raw))
    return values, None


def _assign_ranks(rows: list[dict]) -> None:
    scored = [row for row in rows if row["heat"] is not None]
    scored.sort(key=lambda row: (-float(row["heat"]), row["handle"].casefold()))
    rank = 1
    for index, row in enumerate(scored):
        if index > 0 and float(row["heat"]) < float(scored[index - 1]["heat"]):
            rank = index + 1
        row["heat_rank"] = rank
