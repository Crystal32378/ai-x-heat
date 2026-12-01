import json

from ai_x_heat.cli import main
from ai_x_heat.compute import build_snapshot
from ai_x_heat.config import load_config
from ai_x_heat.notes import parse_note_sections
from ai_x_heat.report import render_html, render_markdown
from ai_x_heat.store import load_document

from helpers import ROOT, bundle, make_config, post


def test_compact_numbers_do_not_round_away_a_partial_wan():
    from ai_x_heat.report import _compact_zh

    assert _compact_zh(1_095_300) == "109.53萬"
    assert _compact_zh(30_000_000) == "3,000萬"
    assert _compact_zh(156_000_000) == "1.56億"
    assert _compact_zh(575_000) == "57.5萬"


def test_notes_sections_accept_chinese_or_english_headings():
    sections = parse_note_sections(
        """
# 2026-12-01

ignored preamble

## 本週話題
- agents

## Takeaways
A **bold** point

## Design inspiration
See [the index](https://example.com/index).
"""
    )
    assert "agents" in sections["topics"]
    assert "bold" in sections["takeaways"]
    assert "example.com" in sections["design"]


def test_report_keeps_english_names_uses_chinese_labels_and_escapes_text():
    config = make_config()
    snapshot = build_snapshot(
        config,
        bundle(
            [post("p", "a", views=10, likes=1, text="<script>alert(1)</script>")],
            example_data=True,
        ),
    )
    snapshot["notes"] = {
        "present": False,
        "path": "notes/2026-12-01.md",
        "topics_md": "",
        "takeaways_md": "",
        "design_md": "",
    }
    page = render_html(snapshot, None)
    assert "AI 圈 X 熱度儀表板" in page
    assert "Ada" in page
    assert "@a" in page
    assert "總瀏覽" in page
    assert "範例資料" in page
    assert "尚未填寫" in page
    assert "話題、重點和設計靈感不進入熱度" in render_markdown(snapshot, None) or "不進入熱度" in page
    assert "<script>alert" not in page
    assert "&lt;script&gt;" in page
    assert 'lang="zh-Hant"' in page


def test_fixture_run_writes_the_sample_week(tmp_path, capsys):
    code = main(
        [
            "--root",
            str(ROOT),
            "run",
            "--fixture",
            "--data-dir",
            str(tmp_path / "data"),
            "--reports-dir",
            str(tmp_path / "reports"),
            "--notes-dir",
            str(ROOT / "notes"),
        ]
    )
    assert code == 0
    snapshot = json.loads((tmp_path / "data" / "2026-12-01.json").read_text(encoding="utf-8"))
    diff = json.loads((tmp_path / "data" / "2026-12-01.diff.json").read_text(encoding="utf-8"))
    html = (tmp_path / "reports" / "2026-12-01.html").read_text(encoding="utf-8")
    markdown = (tmp_path / "reports" / "2026-12-01.md").read_text(encoding="utf-8")
    assert snapshot["meta"]["example_data"] is True
    assert snapshot["meta"]["week_id"] == "2026-12-01"
    assert snapshot["meta"]["timezone"] == "Asia/Taipei"
    assert "不是從 X 量到的數字" in snapshot["meta"]["disclaimer"]
    assert snapshot["meta"]["filtered"] == {
        "outside_window": 1,
        "excluded_type": 1,
        "unknown_type": 0,
        "unknown_author": 0,
        "duplicate_id": 0,
        "counted": 31,
    }
    rows = {row["handle"]: row for row in snapshot["accounts"]}
    elon = rows["elonmusk"]
    assert elon["display_name"] == "Elon Musk"
    assert elon["metrics"]["post_count"] == 4
    assert elon["metrics"]["original_count"] == 3
    assert elon["metrics"]["reply_count"] == 1
    assert elon["metrics"]["total_views"] == 156_000_000
    assert elon["metrics"]["avg_views"] == 39_000_000
    assert elon["metrics"]["median_views"] == 30_000_000
    assert elon["metrics"]["total_engagement"] == 1_095_300
    assert elon["top_post"]["id"] == "example-elon-1"
    assert rows["AndrewYNg"]["posted"] is False
    assert rows["AndrewYNg"]["heat"] is None
    assert rows["AndrewYNg"]["metrics"]["followers"] == 2_600_000
    andrew = next(row for row in diff["accounts"] if row["handle"] == "AndrewYNg")
    assert andrew["left_cohort"] is True
    assert diff["previous_week_id"] == "2026-11-24"
    swyx = next(row for row in diff["accounts"] if row["handle"] == "swyx")
    assert swyx["metrics"]["followers"]["delta"] == 2_000
    previous = load_document(tmp_path / "data" / "2026-11-24.json")
    previous_andrew = next(row for row in previous["accounts"] if row["handle"] == "AndrewYNg")
    assert previous_andrew["metrics"]["post_count"] == 2
    assert previous_andrew["heat"] is not None

    config = load_config(ROOT)
    for account in config.accounts:
        assert account.display_name in html
        assert f"@{account.handle}" in html
    assert "範例資料" in html
    assert "設計靈感" in html
    assert "硃紅" in html
    assert "example-elon-repost" not in html
    assert "example-elon-1" in html
    assert "40%" in html
    assert "Elon Musk" in markdown
    assert "本週未發文" in markdown
    captured = capsys.readouterr()
    assert "Example data only" in captured.out
    assert "X_BEARER_TOKEN" not in captured.out


def test_live_run_without_a_token_exits_before_the_network(monkeypatch, capsys):
    monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
    code = main(["--root", str(ROOT), "run"])
    assert code == 2
    error = capsys.readouterr().err
    assert "X_BEARER_TOKEN" in error
    assert "--fixture" in error
