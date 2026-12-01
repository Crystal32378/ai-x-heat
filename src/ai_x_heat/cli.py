"""Command line for the weekly heat dashboard.

Run from the repository root. `run --fixture` never touches the network.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
from datetime import datetime
from pathlib import Path

from ai_x_heat.compute import build_snapshot, ensure_aware, window_of
from ai_x_heat.config import DashboardConfig, load_config
from ai_x_heat.diff import build_diff
from ai_x_heat.errors import ConfigError, FetchError, HeatError
from ai_x_heat.fetch import fetch_raw
from ai_x_heat.notes import load_notes
from ai_x_heat.report import render_html, render_markdown
from ai_x_heat.store import dump_json, dump_text, find_previous_snapshot, load_document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ai-x-heat",
        description="AI 圈 X 熱度儀表板 — weekly heat for a configurable list of X accounts.",
    )
    parser.add_argument(
        "--root",
        default=".",
        help="Repository root. Defaults to the current directory.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Fetch (or load the fixture) and write the week.")
    run.add_argument(
        "--fixture",
        action="store_true",
        help="Use fixtures/example instead of the X API. No token required.",
    )
    run.add_argument("--as-of", help="Window end as an ISO timestamp with a timezone.")
    _add_output_args(run)
    run.set_defaults(func=cmd_run)

    fetch = sub.add_parser("fetch", help="Call the X API and write a raw bundle.")
    fetch.add_argument("--out", help="Raw bundle path. Defaults to raw/<week>.json.")
    fetch.add_argument("--as-of", help="Window end as an ISO timestamp with a timezone.")
    fetch.set_defaults(func=cmd_fetch)

    compute = sub.add_parser("compute", help="Turn a raw bundle into a snapshot, diff, and reports.")
    compute.add_argument("--raw", required=True, help="Path to a raw bundle (.json or .yaml).")
    compute.add_argument("--previous", help="Earlier snapshot to diff against.")
    _add_output_args(compute)
    compute.set_defaults(func=cmd_compute)

    report = sub.add_parser("report", help="Re-render a week from its snapshot, reloading notes.")
    report.add_argument("--week", required=True, help="Week id, the Taipei date of the window end.")
    _add_output_args(report)
    report.set_defaults(func=cmd_report)

    args = parser.parse_args(argv)
    try:
        config = load_config(args.root)
        return args.func(args, config)
    except FetchError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except (ConfigError, HeatError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


def cmd_run(args, config: DashboardConfig) -> int:
    if args.fixture:
        return _run_fixture(args, config)
    load_dotenv(Path(args.root) / ".env")
    token = os.environ.get("X_BEARER_TOKEN", "").strip()
    if not token:
        raise FetchError(
            "X_BEARER_TOKEN is not set. Copy .env.example to .env and add a bearer token, "
            "or run: python -m ai_x_heat run --fixture"
        )
    load_plugins(config.plugins)
    raw = fetch_raw(config, token, as_of=_as_of(args, config))
    week_id = window_of(raw, config.timezone)[2]
    raw_path = _paths(args, config).raw_dir / f"{week_id}.json"
    dump_json(raw_path, raw)
    print(f"Wrote {raw_path.as_posix()}")
    _publish(config, raw, _paths(args, config), allow_example_previous=False)
    return 0


def cmd_fetch(args, config: DashboardConfig) -> int:
    load_dotenv(Path(args.root) / ".env")
    token = os.environ.get("X_BEARER_TOKEN", "").strip()
    if not token:
        raise FetchError(
            "X_BEARER_TOKEN is not set. Copy .env.example to .env and add a bearer token."
        )
    load_plugins(config.plugins)
    raw = fetch_raw(config, token, as_of=_as_of(args, config))
    week_id = window_of(raw, config.timezone)[2]
    out = Path(args.out) if args.out else _paths(args, config).raw_dir / f"{week_id}.json"
    dump_json(out, raw)
    print(f"Wrote {out.as_posix()}")
    if raw.get("errors"):
        print(f"Lookup or timeline errors: {len(raw['errors'])}", file=sys.stderr)
    return 0


def cmd_compute(args, config: DashboardConfig) -> int:
    load_plugins(config.plugins)
    raw = load_document(Path(args.raw))
    previous = load_document(Path(args.previous)) if args.previous else None
    _publish(
        config,
        raw,
        _paths(args, config),
        previous=previous,
        allow_example_previous=bool(raw.get("example_data")),
        find_previous=previous is None,
    )
    return 0


def cmd_report(args, config: DashboardConfig) -> int:
    paths = _paths(args, config)
    snapshot_path = paths.data_dir / f"{args.week}.json"
    snapshot = load_document(snapshot_path)
    snapshot["notes"] = load_notes(paths.notes_dir / f"{args.week}.md")
    diff_path = paths.data_dir / f"{args.week}.diff.json"
    diff = load_document(diff_path) if diff_path.is_file() else None
    _write_reports(snapshot, diff, paths)
    dump_json(snapshot_path, snapshot)
    print(f"Wrote {snapshot_path.as_posix()}")
    return 0


def _run_fixture(args, config: DashboardConfig) -> int:
    load_plugins(config.plugins)
    paths = _paths(args, config)
    previous_raw = load_document(Path(args.root) / config.paths.previous_fixture)
    current_raw = load_document(Path(args.root) / config.paths.current_fixture)
    previous = _with_notes(config, build_snapshot(config, previous_raw), paths)
    dump_json(paths.data_dir / f"{previous['meta']['week_id']}.json", previous)
    print(f"Wrote {paths.data_dir.as_posix()}/{previous['meta']['week_id']}.json")
    _publish(
        config,
        current_raw,
        paths,
        previous=previous,
        allow_example_previous=True,
        find_previous=False,
    )
    return 0


def _publish(
    config: DashboardConfig,
    raw: dict,
    paths: "OutputPaths",
    *,
    previous: dict | None = None,
    allow_example_previous: bool = False,
    find_previous: bool = True,
) -> None:
    snapshot = _with_notes(config, build_snapshot(config, raw), paths)
    week_id = snapshot["meta"]["week_id"]
    skipped: list[str] = []
    if find_previous:
        previous, skipped = find_previous_snapshot(
            paths.data_dir, week_id, allow_example=allow_example_previous
        )
    if skipped:
        print(
            "Skipped example snapshots for the live comparison: " + ", ".join(skipped),
            file=sys.stderr,
        )
    diff = build_diff(snapshot, previous)
    snapshot_path = paths.data_dir / f"{week_id}.json"
    dump_json(snapshot_path, snapshot)
    print(f"Wrote {snapshot_path.as_posix()}")
    if diff is not None:
        diff_path = paths.data_dir / f"{week_id}.diff.json"
        dump_json(diff_path, diff)
        print(f"Wrote {diff_path.as_posix()}")
    else:
        print("No earlier snapshot, so this week has no diff.")
    _write_reports(snapshot, diff, paths)
    if snapshot["meta"].get("example_data"):
        print("Example data only. These numbers are not from X.")


def _with_notes(config: DashboardConfig, snapshot: dict, paths: "OutputPaths") -> dict:
    week_id = snapshot["meta"]["week_id"]
    snapshot["notes"] = load_notes(paths.notes_dir / f"{week_id}.md")
    return snapshot


def _write_reports(snapshot: dict, diff: dict | None, paths: "OutputPaths") -> None:
    week_id = snapshot["meta"]["week_id"]
    markdown_path = paths.reports_dir / f"{week_id}.md"
    html_path = paths.reports_dir / f"{week_id}.html"
    dump_text(markdown_path, render_markdown(snapshot, diff))
    dump_text(html_path, render_html(snapshot, diff))
    print(f"Wrote {markdown_path.as_posix()}")
    print(f"Wrote {html_path.as_posix()}")


class OutputPaths:
    def __init__(self, data_dir: Path, reports_dir: Path, notes_dir: Path, raw_dir: Path):
        self.data_dir = data_dir
        self.reports_dir = reports_dir
        self.notes_dir = notes_dir
        self.raw_dir = raw_dir


def _paths(args, config: DashboardConfig) -> OutputPaths:
    root = Path(args.root)
    return OutputPaths(
        data_dir=Path(args.data_dir) if getattr(args, "data_dir", None) else root / config.paths.data_dir,
        reports_dir=Path(args.reports_dir)
        if getattr(args, "reports_dir", None)
        else root / config.paths.reports_dir,
        notes_dir=Path(args.notes_dir) if getattr(args, "notes_dir", None) else root / config.paths.notes_dir,
        raw_dir=root / config.paths.raw_dir,
    )


def _add_output_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data-dir", help="Override the snapshot directory.")
    parser.add_argument("--reports-dir", help="Override the report directory.")
    parser.add_argument("--notes-dir", help="Override the weekly notes directory.")


def _as_of(args, config: DashboardConfig) -> datetime | None:
    if not getattr(args, "as_of", None):
        return None
    return ensure_aware(args.as_of, "--as-of")


def load_plugins(names: tuple[str, ...]) -> None:
    for name in names:
        try:
            importlib.import_module(name)
        except ConfigError:
            raise
        except Exception as exc:
            raise ConfigError(f"Could not import plugin {name!r}: {exc}") from exc


def load_dotenv(path: Path) -> None:
    """Load KEY=VALUE lines into the environment. Existing variables win."""

    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
