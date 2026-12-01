"""Read and write the JSON and YAML files the pipeline exchanges."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from ai_x_heat.errors import HeatError


def load_document(path: Path) -> dict:
    if not path.is_file():
        raise HeatError(f"找不到檔案 {path}。")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in {".yaml", ".yml"}:
        loaded = yaml.safe_load(text)
    else:
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError as exc:
            raise HeatError(f"{path} is not valid JSON.") from exc
    if not isinstance(loaded, dict):
        raise HeatError(f"{path} must contain a mapping.")
    return loaded


def dump_json(path: Path, document: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def dump_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def find_previous_snapshot(
    data_dir: Path, week_id: str, *, allow_example: bool
) -> tuple[dict | None, list[str]]:
    """Return the latest earlier snapshot, and week ids that were skipped.

    Live runs skip snapshots stamped example_data, so the committed fixture
    week cannot become the baseline for real numbers.
    """

    if not data_dir.is_dir():
        return None, []
    skipped: list[str] = []
    chosen: tuple[str, dict] | None = None
    for path in sorted(data_dir.glob("*.json")):
        if path.name.endswith(".diff.json"):
            continue
        try:
            document = load_document(path)
        except HeatError:
            continue
        meta = document.get("meta") or {}
        other = str(meta.get("week_id") or "")
        if not other or other >= week_id:
            continue
        if meta.get("example_data") and not allow_example:
            skipped.append(other)
            continue
        if chosen is None or other > chosen[0]:
            chosen = (other, document)
    return (None if chosen is None else chosen[1]), skipped
