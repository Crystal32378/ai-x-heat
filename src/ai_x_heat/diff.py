"""Week-over-week diff between two snapshots."""

from __future__ import annotations

from ai_x_heat.heat import round_half_up

SCHEMA_VERSION = 1


def build_diff(current: dict, previous: dict | None) -> dict | None:
    if previous is None:
        return None
    formats = {column["id"]: column["format"] for column in current.get("columns") or []}
    fields = list((current.get("meta") or {}).get("diff_fields") or [])
    return _diff(current, previous, fields, formats)


def _diff(current: dict, previous: dict, fields: list[str], formats: dict[str, str]) -> dict:
    previous_rows = {
        row["handle"].casefold(): row for row in previous.get("accounts") or []
    }
    current_rows = list(current.get("accounts") or [])
    current_keys = {row["handle"].casefold() for row in current_rows}
    compared = []
    for row in current_rows:
        prior = previous_rows.get(row["handle"].casefold())
        compared.append(_compare_row(row, prior, fields, formats))
    exited = []
    for key, prior in previous_rows.items():
        if key not in current_keys:
            exited.append(
                {
                    "handle": prior["handle"],
                    "display_name": prior.get("display_name") or prior["handle"],
                }
            )
    entered = [
        {"handle": row["handle"], "display_name": row["display_name"]}
        for row in current_rows
        if row["handle"].casefold() not in previous_rows
    ]
    meta = current["meta"]
    return {
        "schema_version": SCHEMA_VERSION,
        "week_id": meta["week_id"],
        "previous_week_id": previous["meta"]["week_id"],
        "example_data": bool(meta.get("example_data")),
        "accounts": compared,
        "entered": entered,
        "exited": exited,
    }


def _compare_row(row: dict, prior: dict | None, fields: list[str], formats: dict[str, str]) -> dict:
    current_heat = row.get("heat")
    previous_heat = None if prior is None else prior.get("heat")
    current_rank = row.get("heat_rank")
    previous_rank = None if prior is None else prior.get("heat_rank")
    metrics = {}
    for field in fields:
        current_value = (row.get("metrics") or {}).get(field)
        previous_value = None if prior is None else (prior.get("metrics") or {}).get(field)
        metrics[field] = {
            "current": current_value,
            "previous": previous_value,
            "delta": _subtract(current_value, previous_value, formats.get(field, "integer")),
        }
    return {
        "handle": row["handle"],
        "display_name": row["display_name"],
        "heat": {
            "current": current_heat,
            "previous": previous_heat,
            "delta": _subtract(current_heat, previous_heat, "heat"),
        },
        "rank": {
            "current": current_rank,
            "previous": previous_rank,
            "delta": None
            if current_rank is None or previous_rank is None
            else int(previous_rank) - int(current_rank),
        },
        "entered_cohort": current_heat is not None and previous_heat is None,
        "left_cohort": current_heat is None and previous_heat is not None,
        "metrics": metrics,
    }


def _subtract(current, previous, fmt: str):
    if not isinstance(current, (int, float)) or not isinstance(previous, (int, float)):
        return None
    if isinstance(current, bool) or isinstance(previous, bool):
        return None
    if isinstance(current, int) and isinstance(previous, int) and fmt == "integer":
        return current - previous
    places = {"heat": 2, "percent": 6}.get(fmt, 4)
    return round_half_up(float(current) - float(previous), places)
