"""Load dashboard config. People, metrics, and heat weights are data."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import yaml

from ai_x_heat.errors import ConfigError

BUILTIN_AGGS = (
    "user_field",
    "count",
    "count_type",
    "sum",
    "mean",
    "median",
    "sum_fields",
    "ratio",
)


@dataclass(frozen=True)
class Group:
    id: str
    label_zh: str


@dataclass(frozen=True)
class Account:
    handle: str
    display_name: str
    group: str


@dataclass(frozen=True)
class Metric:
    id: str
    label_zh: str
    label_en: str
    format: str
    agg: str
    field: str | None = None
    fields: tuple[str, ...] = ()
    numerator: tuple[str, ...] = ()
    denominator: str | None = None
    highlight: bool = False


@dataclass(frozen=True)
class HeatComponent:
    id: str
    source: str
    transform: str
    weight: float


@dataclass(frozen=True)
class FetchSettings:
    page_size: int = 100
    max_pages: int = 10
    min_seconds_before_end: int = 30
    max_rate_limit_wait_seconds: int = 960


@dataclass(frozen=True)
class Paths:
    notes_dir: str = "notes"
    data_dir: str = "data"
    reports_dir: str = "reports"
    raw_dir: str = "raw"
    current_fixture: str = "fixtures/example/raw_current.yaml"
    previous_fixture: str = "fixtures/example/raw_previous.yaml"


@dataclass(frozen=True)
class DashboardConfig:
    timezone: str
    window_days: int
    groups: dict[str, Group]
    accounts: tuple[Account, ...]
    counted_types: tuple[str, ...]
    excluded_types: tuple[str, ...]
    metrics: tuple[Metric, ...]
    heat_scale: float
    heat_components: tuple[HeatComponent, ...]
    top_post_rank_by: str
    top_post_tie_break: tuple[str, ...]
    diff_fields: tuple[str, ...]
    plugins: tuple[str, ...]
    fetch: FetchSettings
    paths: Paths

    def metric(self, metric_id: str) -> Metric:
        for item in self.metrics:
            if item.id == metric_id:
                return item
        raise ConfigError(f"Unknown metric {metric_id!r}.")

    def group_label(self, group_id: str) -> str:
        group = self.groups.get(group_id)
        if group is None:
            raise ConfigError(f"Unknown group {group_id!r}.")
        return group.label_zh


def load_config(root: Path | str = ".") -> DashboardConfig:
    root = Path(root)
    accounts_path = root / "config" / "accounts.yaml"
    metrics_path = root / "config" / "metrics.yaml"
    accounts_doc = _read_yaml(accounts_path)
    metrics_doc = _read_yaml(metrics_path)
    return config_from_dicts(accounts_doc, metrics_doc)


def config_from_dicts(accounts_doc: dict, metrics_doc: dict) -> DashboardConfig:
    timezone = _require(accounts_doc, "timezone", "accounts")
    window_days = int(_require(accounts_doc, "window_days", "accounts"))
    if window_days < 1:
        raise ConfigError("window_days must be at least 1.")
    _check_timezone(timezone)

    groups = _parse_groups(accounts_doc.get("groups") or {})
    accounts = _parse_accounts(accounts_doc.get("accounts") or [], groups)
    counted, excluded = _parse_post_types(metrics_doc.get("post_types") or {})
    metrics = _parse_metrics(metrics_doc.get("metrics") or [])
    heat_scale, components = _parse_heat(metrics_doc.get("heat") or {}, metrics)
    top_post = metrics_doc.get("top_post") or {}
    rank_by = str(top_post.get("rank_by") or "views")
    tie_break = tuple(str(item) for item in (top_post.get("tie_break") or []))
    diff_fields = tuple(str(item) for item in (metrics_doc.get("diff_fields") or []))
    _check_diff_fields(diff_fields, metrics)
    plugins = tuple(str(item) for item in (metrics_doc.get("plugins") or []))
    fetch = _parse_fetch(metrics_doc.get("fetch") or {})
    paths = _parse_paths(metrics_doc.get("paths") or {})
    return DashboardConfig(
        timezone=timezone,
        window_days=window_days,
        groups=groups,
        accounts=accounts,
        counted_types=counted,
        excluded_types=excluded,
        metrics=metrics,
        heat_scale=heat_scale,
        heat_components=components,
        top_post_rank_by=rank_by,
        top_post_tie_break=tie_break,
        diff_fields=diff_fields,
        plugins=plugins,
        fetch=fetch,
        paths=paths,
    )


def _read_yaml(path: Path) -> dict:
    if not path.is_file():
        raise ConfigError(
            f"找不到 {path}。請在專案根目錄執行，或確認 config/ 還在。"
        )
    with path.open(encoding="utf-8") as handle:
        loaded = yaml.safe_load(handle)
    if not isinstance(loaded, dict):
        raise ConfigError(f"{path} must be a mapping.")
    return loaded


def _require(doc: dict, key: str, where: str):
    if key not in doc or doc[key] in (None, ""):
        raise ConfigError(f"{where} is missing {key}.")
    return doc[key]


def _check_timezone(name: str) -> None:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(f"Unknown timezone {name!r}.") from exc


def _parse_groups(raw: dict) -> dict[str, Group]:
    if not isinstance(raw, dict) or not raw:
        raise ConfigError("accounts.groups must list at least one group.")
    groups: dict[str, Group] = {}
    for group_id, body in raw.items():
        if not isinstance(body, dict) or not body.get("label_zh"):
            raise ConfigError(f"Group {group_id!r} needs label_zh.")
        groups[str(group_id)] = Group(id=str(group_id), label_zh=str(body["label_zh"]))
    return groups


def _parse_accounts(raw: list, groups: dict[str, Group]) -> tuple[Account, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("accounts.accounts must list at least one account.")
    seen: set[str] = set()
    accounts: list[Account] = []
    for index, body in enumerate(raw, start=1):
        if not isinstance(body, dict):
            raise ConfigError(f"Account #{index} must be a mapping.")
        handle = str(body.get("handle") or "").strip()
        display_name = str(body.get("display_name") or "").strip()
        group = str(body.get("group") or "").strip()
        if not handle or not display_name or not group:
            raise ConfigError(
                f"Account #{index} needs handle, display_name, and group."
            )
        key = handle.casefold()
        if key in seen:
            raise ConfigError(f"Duplicate handle {handle!r}.")
        if group not in groups:
            raise ConfigError(
                f"{handle} uses unknown group {group!r}. Add it under groups."
            )
        seen.add(key)
        accounts.append(Account(handle=handle, display_name=display_name, group=group))
    return tuple(accounts)


def _parse_post_types(raw: dict) -> tuple[tuple[str, ...], tuple[str, ...]]:
    counted = tuple(str(item) for item in (raw.get("count") or []))
    excluded = tuple(str(item) for item in (raw.get("exclude") or []))
    if not counted:
        raise ConfigError("post_types.count must list at least one type.")
    overlap = set(counted) & set(excluded)
    if overlap:
        names = ", ".join(sorted(overlap))
        raise ConfigError(f"post type(s) cannot be both counted and excluded: {names}.")
    return counted, excluded


def _parse_metrics(raw: list) -> tuple[Metric, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("metrics must list at least one metric.")
    seen: set[str] = set()
    metrics: list[Metric] = []
    for index, body in enumerate(raw, start=1):
        if not isinstance(body, dict):
            raise ConfigError(f"Metric #{index} must be a mapping.")
        metric_id = str(body.get("id") or "").strip()
        if not metric_id:
            raise ConfigError(f"Metric #{index} needs an id.")
        if metric_id in seen:
            raise ConfigError(f"Duplicate metric id {metric_id!r}.")
        seen.add(metric_id)
        agg = str(body.get("agg") or "").strip()
        if not agg:
            raise ConfigError(f"Metric {metric_id!r} needs agg.")
        fmt = str(body.get("format") or "integer")
        if fmt not in {"integer", "decimal", "percent"}:
            raise ConfigError(
                f"Metric {metric_id!r} has unknown format {fmt!r}. "
                "Use integer, decimal, or percent."
            )
        fields = tuple(str(item) for item in (body.get("fields") or []))
        numerator = tuple(str(item) for item in (body.get("numerator") or []))
        denominator = body.get("denominator")
        field = body.get("field")
        if agg == "ratio" and (not numerator or not denominator):
            raise ConfigError(
                f"Metric {metric_id!r} uses ratio, so it needs numerator and denominator."
            )
        if agg in {"sum", "mean", "median", "count_type", "user_field"} and not field:
            raise ConfigError(f"Metric {metric_id!r} uses {agg}, so it needs field.")
        if agg == "sum_fields" and not fields:
            raise ConfigError(f"Metric {metric_id!r} uses sum_fields, so it needs fields.")
        metrics.append(
            Metric(
                id=metric_id,
                label_zh=str(body.get("label_zh") or metric_id),
                label_en=str(body.get("label_en") or metric_id),
                format=fmt,
                agg=agg,
                field=str(field) if field else None,
                fields=fields,
                numerator=numerator,
                denominator=str(denominator) if denominator else None,
                highlight=bool(body.get("highlight", False)),
            )
        )
    return tuple(metrics)


def _parse_heat(raw: dict, metrics: tuple[Metric, ...]) -> tuple[float, tuple[HeatComponent, ...]]:
    if not isinstance(raw, dict):
        raise ConfigError("heat must be a mapping.")
    scale = float(raw.get("scale", 100))
    if scale <= 0:
        raise ConfigError("heat.scale must be positive.")
    bodies = raw.get("components") or []
    if not isinstance(bodies, list) or not bodies:
        raise ConfigError("heat.components must list at least one component.")
    known = {metric.id for metric in metrics}
    components: list[HeatComponent] = []
    seen: set[str] = set()
    for index, body in enumerate(bodies, start=1):
        if not isinstance(body, dict):
            raise ConfigError(f"Heat component #{index} must be a mapping.")
        component_id = str(body.get("id") or "").strip()
        source = str(body.get("source") or "").strip()
        transform = str(body.get("transform") or "").strip()
        if not component_id or not source or not transform:
            raise ConfigError(
                f"Heat component #{index} needs id, source, and transform."
            )
        if component_id in seen:
            raise ConfigError(f"Duplicate heat component {component_id!r}.")
        seen.add(component_id)
        if source not in known:
            raise ConfigError(
                f"Heat component {component_id!r} uses unknown metric {source!r}."
            )
        if "weight" not in body or body["weight"] is None:
            raise ConfigError(f"Heat component {component_id!r} needs a weight.")
        weight = float(body["weight"])
        if weight < 0:
            raise ConfigError(f"Heat weight for {component_id!r} cannot be negative.")
        components.append(
            HeatComponent(
                id=component_id,
                source=source,
                transform=transform,
                weight=weight,
            )
        )
    total = sum(component.weight for component in components)
    if not math.isclose(total, 1.0, abs_tol=1e-6):
        raise ConfigError(
            f"Heat weights must sum to 1 (got {total:.6f}). "
            "Change the weights in config/metrics.yaml."
        )
    return scale, tuple(components)


def _check_diff_fields(fields: tuple[str, ...], metrics: tuple[Metric, ...]) -> None:
    known = {metric.id for metric in metrics}
    for field in fields:
        if field not in known:
            raise ConfigError(
                f"diff_fields lists unknown metric {field!r}. "
                "Use a metric id from config/metrics.yaml."
            )


def _parse_fetch(raw: dict) -> FetchSettings:
    settings = FetchSettings(
        page_size=int(raw.get("page_size", 100)),
        max_pages=int(raw.get("max_pages", 10)),
        min_seconds_before_end=int(raw.get("min_seconds_before_end", 30)),
        max_rate_limit_wait_seconds=int(raw.get("max_rate_limit_wait_seconds", 960)),
    )
    if not 5 <= settings.page_size <= 100:
        raise ConfigError("fetch.page_size must be between 5 and 100.")
    if settings.max_pages < 1:
        raise ConfigError("fetch.max_pages must be at least 1.")
    if settings.min_seconds_before_end < 10:
        raise ConfigError("fetch.min_seconds_before_end must be at least 10.")
    if settings.max_rate_limit_wait_seconds < 1:
        raise ConfigError("fetch.max_rate_limit_wait_seconds must be at least 1.")
    return settings


def _parse_paths(raw: dict) -> Paths:
    defaults = Paths()
    return Paths(
        notes_dir=str(raw.get("notes_dir", defaults.notes_dir)),
        data_dir=str(raw.get("data_dir", defaults.data_dir)),
        reports_dir=str(raw.get("reports_dir", defaults.reports_dir)),
        raw_dir=str(raw.get("raw_dir", defaults.raw_dir)),
        current_fixture=str(raw.get("current_fixture", defaults.current_fixture)),
        previous_fixture=str(raw.get("previous_fixture", defaults.previous_fixture)),
    )
