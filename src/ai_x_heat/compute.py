"""Turn a raw post bundle into a weekly snapshot.

The raw bundle is the seam between the X API and the math. Fetch writes it,
fixtures are the same shape, and nothing above this module knows about HTTP.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from ai_x_heat.agg import AGGREGATORS, available_aggs
from ai_x_heat.config import DashboardConfig
from ai_x_heat.errors import HeatError
from ai_x_heat.heat import apply_heat, round_half_up
from ai_x_heat.labels import TYPE_LABELS_ZH

SCHEMA_VERSION = 1
POST_FIELDS = ("views", "likes", "reposts", "replies", "quotes")
TOP_POST_KEYS = POST_FIELDS + ("engagement", "id")

EXAMPLE_DISCLAIMER = (
    "EXAMPLE DATA. Invented numbers for the skeleton. Not measured from X. "
    "範例資料，不是從 X 量到的數字。"
)


def build_snapshot(config: DashboardConfig, raw: dict, notes: dict | None = None) -> dict:
    if not isinstance(raw, dict):
        raise HeatError("Raw bundle must be a mapping.")
    timezone = ZoneInfo(config.timezone)
    window_start, window_end, week_id = window_of(raw, config.timezone)
    posts_by_handle, filtered = _collect_posts(config, raw, window_start, window_end)
    users = _users_by_handle(raw.get("users") or [])

    rows: list[dict] = []
    for index, account in enumerate(config.accounts):
        user = users.get(account.handle.casefold())
        posts = posts_by_handle.get(account.handle.casefold(), [])
        metrics = _metrics_for(config, posts, user)
        posted = len(posts) > 0
        rows.append(
            {
                "handle": account.handle,
                "display_name": account.display_name,
                "group": account.group,
                "group_label_zh": config.group_label(account.group),
                "user_id": None if user is None else user.get("id") or None,
                "posted": posted,
                "metrics": metrics,
                "top_post": None if not posts else _top_post(config, account.handle, posts, timezone),
                "_config_index": index,
            }
        )

    apply_heat(rows, config)
    rows.sort(key=_display_order)
    for row in rows:
        del row["_config_index"]

    example = bool(raw.get("example_data"))
    if notes is None:
        notes = empty_notes(f"{config.paths.notes_dir}/{week_id}.md")
    generated = _generated_at(raw, window_end, timezone)
    return {
        "schema_version": SCHEMA_VERSION,
        "meta": {
            "product": "AI 圈 X 熱度儀表板",
            "week_id": week_id,
            "timezone": config.timezone,
            "window_days": config.window_days,
            "window_start": _iso(window_start, timezone),
            "window_end": _iso(window_end, timezone),
            "generated_at": _iso(generated, timezone),
            "source": raw.get("source") or ("fixture" if example else "unknown"),
            "example_data": example,
            "disclaimer": EXAMPLE_DISCLAIMER if example else None,
            "heat": {
                "scale": config.heat_scale,
                "components": [
                    {
                        "id": component.id,
                        "source": component.source,
                        "source_label_zh": config.metric(component.source).label_zh,
                        "transform": component.transform,
                        "weight": component.weight,
                    }
                    for component in config.heat_components
                ],
            },
            "rules": {
                "counted_types": list(config.counted_types),
                "excluded_types": list(config.excluded_types),
                "counted_labels_zh": [
                    TYPE_LABELS_ZH.get(kind, kind) for kind in config.counted_types
                ],
                "excluded_labels_zh": [
                    TYPE_LABELS_ZH.get(kind, kind) for kind in config.excluded_types
                ],
                "engagement_zh": "（喜歡 + 轉發 + 回覆 + 引用）/ 瀏覽",
                "cohort_zh": "只在本週有計入貼文、且對數分量都有數字的人之間計算",
            },
            "diff_fields": list(config.diff_fields),
            "filtered": filtered,
            "accounts_configured": len(config.accounts),
            "accounts_posted": sum(1 for row in rows if row["posted"]),
            "accounts_scored": sum(1 for row in rows if row["heat"] is not None),
            "warnings": list(raw.get("warnings") or []),
            "fetch_errors": list(raw.get("errors") or []),
        },
        "columns": [
            {
                "id": metric.id,
                "label_zh": metric.label_zh,
                "label_en": metric.label_en,
                "format": metric.format,
                "highlight": metric.highlight,
            }
            for metric in config.metrics
        ],
        "accounts": rows,
        "notes": notes,
    }


def window_of(raw: dict, timezone_name: str) -> tuple[datetime, datetime, str]:
    window = raw.get("window") or {}
    if "start" not in window or "end" not in window:
        raise HeatError("Raw bundle window needs start and end.")
    start = ensure_aware(window["start"], "window.start")
    end = ensure_aware(window["end"], "window.end")
    if start >= end:
        raise HeatError("Raw bundle window start must be earlier than end.")
    timezone = ZoneInfo(timezone_name)
    week_id = end.astimezone(timezone).date().isoformat()
    return start, end, week_id


def empty_notes(path: str) -> dict:
    return {
        "present": False,
        "path": path,
        "topics_md": "",
        "takeaways_md": "",
        "design_md": "",
    }


def ensure_aware(value, label: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            raise HeatError(f"{label} is empty.")
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HeatError(f"{label} is not an ISO timestamp: {value!r}.") from exc
    if parsed.tzinfo is None:
        raise HeatError(f"{label} needs a timezone offset ({value!r}).")
    return parsed


def _collect_posts(
    config: DashboardConfig,
    raw: dict,
    window_start: datetime,
    window_end: datetime,
) -> tuple[dict[str, list[dict]], dict[str, int]]:
    known = {account.handle.casefold(): account.handle for account in config.accounts}
    counted = set(config.counted_types)
    excluded = set(config.excluded_types)
    grouped: dict[str, list[dict]] = {key: [] for key in known}
    seen: set[str] = set()
    stats = {
        "outside_window": 0,
        "excluded_type": 0,
        "unknown_type": 0,
        "unknown_author": 0,
        "duplicate_id": 0,
        "counted": 0,
    }
    for index, raw_post in enumerate(raw.get("posts") or [], start=1):
        if not isinstance(raw_post, dict) or "id" not in raw_post:
            raise HeatError(f"Post #{index} needs an id.")
        post = _normalize_post(raw_post, index)
        author = post["author_username"].casefold()
        if author not in known:
            stats["unknown_author"] += 1
            continue
        kind = post["type"]
        if kind in excluded:
            stats["excluded_type"] += 1
            continue
        if kind not in counted:
            stats["unknown_type"] += 1
            continue
        created = post["created_at"]
        if created < window_start or created >= window_end:
            stats["outside_window"] += 1
            continue
        if post["id"] in seen:
            stats["duplicate_id"] += 1
            continue
        seen.add(post["id"])
        grouped[author].append(post)
        stats["counted"] += 1
    return grouped, stats


def _normalize_post(post: dict, index: int) -> dict:
    nested = post.get("metrics") if isinstance(post.get("metrics"), dict) else {}
    metrics = {}
    for key in POST_FIELDS:
        if key in post:
            metrics[key] = post.get(key)
        else:
            metrics[key] = nested.get(key)
    try:
        created = ensure_aware(post["created_at"], f"post #{index} created_at")
    except KeyError as exc:
        raise HeatError(f"Post #{index} needs created_at.") from exc
    return {
        "id": str(post["id"]),
        "author_username": str(post.get("author_username") or ""),
        "created_at": created,
        "type": str(post.get("type") or ""),
        "text": str(post.get("text") or ""),
        "metrics": metrics,
    }


def _users_by_handle(users: list) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for user in users:
        if not isinstance(user, dict):
            continue
        username = str(user.get("username") or "")
        if not username:
            continue
        followers = user.get("followers_count")
        found[username.casefold()] = {
            "id": str(user.get("id") or ""),
            "username": username,
            "name": user.get("name") or "",
            "followers_count": followers,
        }
    return found


def _metrics_for(config: DashboardConfig, posts: list[dict], user: dict | None) -> dict:
    values = {}
    for spec in config.metrics:
        aggregator = AGGREGATORS.get(spec.agg)
        if aggregator is None:
            known = ", ".join(available_aggs()) or "(none)"
            raise HeatError(
                f"Unknown aggregator {spec.agg!r} on metric {spec.id!r}. "
                f"Registered aggregators: {known}. "
                "Add a built-in use, or register one from src/ai_x_heat/plugins.py."
            )
        values[spec.id] = _tidy(aggregator(posts, user, spec), spec.format)
    return values


def _tidy(value, fmt: str):
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        places = 6 if fmt == "percent" else 4
        rounded = round_half_up(value, places)
        if float(rounded).is_integer():
            return int(rounded)
        return rounded
    return value


def _top_post(
    config: DashboardConfig, handle: str, posts: list[dict], timezone: ZoneInfo
) -> dict:
    keys = [config.top_post_rank_by, *config.top_post_tie_break]
    unknown = [key for key in keys if key not in TOP_POST_KEYS]
    if unknown:
        raise HeatError(
            "top_post rank keys must be views, likes, reposts, replies, quotes, "
            f"engagement, or id. Unknown: {', '.join(unknown)}."
        )
    best = posts[0]
    for candidate in posts[1:]:
        if _ranks_higher(candidate, best, keys):
            best = candidate
    metrics = best["metrics"]
    return {
        "id": best["id"],
        "url": f"https://x.com/{handle}/status/{best['id']}",
        "text": best["text"],
        "created_at": _iso(best["created_at"], timezone),
        "type": best["type"],
        "type_label_zh": TYPE_LABELS_ZH.get(best["type"], best["type"]),
        "views": metrics.get("views"),
        "likes": metrics.get("likes"),
        "reposts": metrics.get("reposts"),
        "replies": metrics.get("replies"),
        "quotes": metrics.get("quotes"),
    }


def _ranks_higher(left: dict, right: dict, keys: list[str]) -> bool:
    for key in keys:
        lv = _post_value(left, key)
        rv = _post_value(right, key)
        if key == "id":
            if str(lv) != str(rv):
                return str(lv) < str(rv)
            continue
        if lv is None and rv is None:
            continue
        if lv is None:
            return False
        if rv is None:
            return True
        if float(lv) != float(rv):
            return float(lv) > float(rv)
    return False


def _post_value(post: dict, key: str):
    if key == "id":
        return post["id"]
    if key == "engagement":
        total = 0.0
        for field in ("likes", "reposts", "replies", "quotes"):
            raw = post["metrics"].get(field)
            if raw is None:
                return None
            total += float(raw)
        return total
    return post["metrics"].get(key)


def _display_order(row: dict) -> tuple:
    if row["heat_rank"] is not None:
        return (0, row["heat_rank"], -float(row["heat"]), row["handle"].casefold())
    if row["posted"]:
        return (1, 0, row["handle"].casefold())
    return (2, row["_config_index"], row["handle"].casefold())


def _generated_at(raw: dict, window_end: datetime, timezone: ZoneInfo) -> datetime:
    if raw.get("fetched_at"):
        return ensure_aware(raw["fetched_at"], "fetched_at").astimezone(timezone)
    return window_end.astimezone(timezone)


def _iso(moment: datetime, timezone: ZoneInfo) -> str:
    return moment.astimezone(timezone).isoformat(timespec="seconds")
