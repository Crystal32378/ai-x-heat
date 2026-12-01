"""Render a weekly snapshot as Markdown and a single static HTML page."""

from __future__ import annotations

import html
import re
from datetime import datetime

from ai_x_heat.heat import round_half_up

_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^\s)]+)\)")
_BOLD = re.compile(r"\*\*([^*]+)\*\*")


def render_markdown(snapshot: dict, diff: dict | None = None) -> str:
    meta = snapshot["meta"]
    lines: list[str] = ["# AI 圈 X 熱度儀表板", ""]
    if meta.get("example_data"):
        lines.append(f"> {meta['disclaimer']}")
        lines.append("")
    lines.append(f"- 窗口：{meta['window_start']} → {meta['window_end']}（{meta['timezone']}）")
    lines.append(
        f"- 有發文：{meta['accounts_posted']} / {meta['accounts_configured']}"
        f"；列入熱度：{meta['accounts_scored']}"
    )
    lines.append("- 話題、重點和設計靈感不進入熱度計算。")
    lines.append("")
    lines.append("## 排名")
    lines.append("")
    lines.append(_markdown_table(snapshot, diff))
    lines.append("")
    silent = [row for row in snapshot["accounts"] if not row["posted"]]
    blocked = [row for row in snapshot["accounts"] if row["posted"] and row["heat"] is None]
    if silent:
        lines.append("## 本週未發文")
        lines.append("")
        lines.append("這些帳號仍在追蹤名單裡。沒有計入的貼文，所以沒有熱度分數。")
        lines.append("")
        for row in silent:
            followers = _format_metric(_metric(row, "followers"), "integer", posted=True, compact=True)
            lines.append(
                f"- {row['display_name']}（@{row['handle']}，{row['group_label_zh']}）"
                f" · 追蹤數 {followers}"
            )
        lines.append("")
    if blocked:
        lines.append("## 有發文，但沒有熱度")
        lines.append("")
        for row in blocked:
            lines.append(f"- {row['display_name']}（@{row['handle']}）：{row['heat_note']}")
        lines.append("")
    lines.append("## 代表貼文")
    lines.append("")
    for row in snapshot["accounts"]:
        top = row.get("top_post")
        if not top:
            continue
        lines.append(f"### {row['display_name']}")
        lines.append("")
        lines.append(f"> {top['text']}")
        lines.append("")
        lines.append(
            f"{top['type_label_zh']} · {_format_metric(top.get('views'), 'integer', posted=True, compact=True)} 瀏覽"
            f" · [{top['url']}]({top['url']})"
        )
        lines.append("")
    lines.append("## 完整指標")
    lines.append("")
    lines.append(_ledger_markdown(snapshot))
    lines.append("")
    lines.extend(_diff_markdown(snapshot, diff))
    lines.extend(_notes_markdown(snapshot))
    lines.append("## 熱度公式")
    lines.append("")
    lines.append(_formula(snapshot))
    lines.append("")
    lines.append(_rules(snapshot))
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_html(snapshot: dict, diff: dict | None = None) -> str:
    meta = snapshot["meta"]
    week = html.escape(meta["week_id"])
    title = f"AI 圈 X 熱度儀表板 · {week}"
    diff_rows = {}
    if diff:
        diff_rows = {row["handle"].casefold(): row for row in diff.get("accounts") or []}
    body = [
        _header_html(snapshot),
        _summary_html(snapshot, diff),
        _ranking_html(snapshot, diff_rows),
        _ledger_html(snapshot),
        _diff_html(snapshot, diff),
        _notes_html(snapshot),
        _method_html(snapshot),
    ]
    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@1,9..144,560;1,9..144,640&family=IBM+Plex+Mono:wght@400;500&family=Noto+Sans+TC:wght@400;500;700&display=swap" rel="stylesheet">
<style>
:root {{
  --paper: #f3efe6;
  --sheet: #fbf8f2;
  --ink: #1c1915;
  --muted: #5c564c;
  --line: #ddd4c4;
  --heat: #d84a2f;
  --heat-deep: #8f2c1c;
  --up: #1d6b43;
  --down: #9d2e1a;
  --mark: #efe6d4;
}}
* {{ box-sizing: border-box; }}
html {{ background: var(--paper); color: var(--ink); }}
body {{
  margin: 0 auto;
  max-width: 1120px;
  padding: 32px 20px 80px;
  font-family: "Noto Sans TC", "PingFang TC", "Microsoft JhengHei", sans-serif;
  font-size: 16px;
  line-height: 1.55;
}}
a {{ color: inherit; }}
.kicker {{
  margin: 0;
  font-family: "IBM Plex Mono", ui-monospace, monospace;
  font-size: 12px;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--muted);
}}
header.top {{
  display: flex;
  justify-content: space-between;
  gap: 24px;
  align-items: flex-end;
  border-top: 3px solid var(--ink);
  padding-top: 18px;
}}
header.top h1 {{
  margin: 6px 0 0;
  font-size: clamp(32px, 5vw, 52px);
  font-weight: 700;
  letter-spacing: -0.03em;
  line-height: 1.15;
}}
.week {{ text-align: right; }}
.week strong {{ display: block; font-size: 18px; font-weight: 500; }}
.week span {{ color: var(--muted); font-size: 14px; }}
.example {{
  margin: 18px 0 0;
  padding: 10px 12px;
  background: var(--mark);
  border-left: 3px solid var(--heat);
  color: var(--heat-deep);
  font-size: 14px;
}}
.summary {{
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
  margin: 22px 0 8px;
}}
.summary article {{
  background: var(--sheet);
  border: 1px solid var(--line);
  padding: 12px 14px 14px;
}}
.summary p {{ margin: 0; color: var(--muted); font-size: 13px; }}
.summary strong {{
  display: block;
  margin-top: 4px;
  font-family: "Fraunces", "Iowan Old Style", "Noto Sans TC", Palatino, serif;
  font-style: italic;
  font-weight: 560;
  font-size: clamp(22px, 2.4vw, 28px);
  line-height: 1.25;
  letter-spacing: -0.03em;
}}
.summary em {{ font-style: normal; color: var(--muted); font-size: 13px; }}
h2 {{
  margin: 36px 0 12px;
  font-size: 13px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  font-weight: 500;
  color: var(--muted);
}}
.person {{
  display: grid;
  grid-template-columns: 72px 1fr;
  gap: 8px 18px;
  padding: 18px 0;
  border-top: 1px solid var(--line);
}}
.person.lead {{ border-top: 2px solid var(--ink); }}
.rank {{
  font-family: "Fraunces", "Iowan Old Style", "Noto Serif TC", Palatino, serif;
  font-style: italic;
  font-size: 40px;
  line-height: 1;
  color: var(--heat-deep);
}}
.person header {{ display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: baseline; }}
.person h3 {{ margin: 0; font-size: 22px; font-weight: 700; letter-spacing: -0.02em; }}
.handle {{
  font-family: "IBM Plex Mono", ui-monospace, monospace;
  font-size: 13px;
  color: var(--muted);
}}
.group {{
  border: 1px solid var(--line);
  padding: 0 6px;
  font-size: 12px;
  color: var(--muted);
}}
.heatline {{ display: flex; align-items: center; gap: 10px; margin: 8px 0 10px; }}
.bar {{ flex: 1; height: 4px; background: #e6dfd2; }}
.bar span {{ display: block; height: 100%; background: var(--heat); }}
.score {{
  font-family: "Fraunces", Palatino, serif;
  font-style: italic;
  font-size: 22px;
  min-width: 4.5ch;
  text-align: right;
}}
.delta {{ font-variant-numeric: tabular-nums; font-size: 13px; }}
.delta.up {{ color: var(--up); }}
.delta.down {{ color: var(--down); }}
.delta.flat {{ color: var(--muted); }}
.highlights {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  margin: 0 0 10px;
}}
.highlights div {{ min-width: 5.5rem; }}
.highlights dt {{ color: var(--muted); font-size: 12px; }}
.highlights dd {{ margin: 0; font-variant-numeric: tabular-nums; font-weight: 500; }}
blockquote {{
  margin: 0;
  color: var(--ink);
}}
blockquote p {{ margin: 0; overflow-wrap: anywhere; }}
blockquote footer {{ margin-top: 4px; color: var(--muted); font-size: 13px; }}
blockquote a {{ text-underline-offset: 3px; }}
.note {{ color: var(--muted); font-size: 14px; }}
.scroll {{ overflow-x: auto; border: 1px solid var(--line); background: var(--sheet); }}
table {{ border-collapse: collapse; width: 100%; font-size: 13px; font-variant-numeric: tabular-nums; }}
th, td {{ padding: 8px 10px; border-bottom: 1px solid var(--line); text-align: right; white-space: nowrap; }}
th {{ font-weight: 500; color: var(--muted); background: var(--sheet); }}
th .en, td.who .en {{ display: block; font-weight: 400; font-size: 11px; color: var(--muted); }}
td.who, th.who {{ text-align: left; position: sticky; left: 0; background: var(--sheet); }}
td.who {{ font-weight: 500; }}
.sections {{ display: grid; grid-template-columns: 1.3fr 1fr 1fr; gap: 18px; }}
.sections section {{ background: var(--sheet); border: 1px solid var(--line); padding: 8px 16px 16px; }}
.sections h3 {{ margin: 8px 0; font-size: 16px; }}
.sections .empty {{ color: var(--muted); }}
.method {{ color: var(--muted); font-size: 14px; }}
.method code {{ font-family: "IBM Plex Mono", ui-monospace, monospace; font-size: 12px; }}
footer.colophon {{ margin-top: 28px; color: var(--muted); font-size: 13px; }}
@media (max-width: 800px) {{
  .summary, .sections {{ grid-template-columns: 1fr 1fr; }}
  header.top {{ flex-direction: column; align-items: flex-start; }}
  .week {{ text-align: left; }}
}}
@media (max-width: 640px) {{
  .summary, .sections {{ grid-template-columns: 1fr; }}
  .person {{ grid-template-columns: 1fr; }}
  .rank {{ font-size: 32px; }}
}}
@media print {{
  body {{ max-width: none; }}
  a {{ text-decoration: none; }}
}}
</style>
</head>
<body>
{"".join(body)}
<footer class="colophon">Crystal Chang · AI 圈 X 熱度儀表板 · 這份頁面由快照產生，改 config 後重跑即可。</footer>
</body>
</html>
"""


def _header_html(snapshot: dict) -> str:
    meta = snapshot["meta"]
    start = _short_when(meta["window_start"])
    end = _short_when(meta["window_end"])
    example = ""
    if meta.get("example_data"):
        example = (
            '<p class="example">範例資料 · Example data. '
            "這些數字是虛構的，用來跑通骨架，不是從 X 量到的。</p>"
        )
    return f"""
<header class="top">
  <div>
    <p class="kicker">AI leaders on X</p>
    <h1>AI 圈 X 熱度儀表板</h1>
  </div>
  <p class="week">
    <strong>{html.escape(start)} → {html.escape(end)}</strong>
    <span>{html.escape(meta["timezone"])} · {html.escape(meta["week_id"])}</span>
  </p>
</header>
{example}
"""


def _summary_html(snapshot: dict, diff: dict | None) -> str:
    meta = snapshot["meta"]
    scored = [row for row in snapshot["accounts"] if row["heat"] is not None]
    leader = max(scored, key=lambda row: row["heat"]) if scored else None
    views = _sum_metric(snapshot, "total_views")
    leader_html = "—"
    if leader:
        leader_html = (
            f"{html.escape(leader['display_name'])}"
            f"<em> {leader['heat']:.2f}</em>"
        )
    mover = _top_mover(diff)
    mover_html = "—" if mover is None else html.escape(mover)
    return f"""
<section class="summary">
  <article><p>列入熱度</p><strong>{meta["accounts_scored"]}<em> / {meta["accounts_posted"]} 有發文</em></strong></article>
  <article><p>本週最高</p><strong>{leader_html}</strong></article>
  <article><p>窗口總瀏覽</p><strong>{html.escape(_format_metric(views, "integer", posted=True, compact=True))}</strong></article>
  <article><p>熱度上升最多</p><strong>{mover_html}</strong></article>
</section>
"""


def _ranking_html(snapshot: dict, diff_rows: dict) -> str:
    parts = ['<h2>排名</h2>']
    ranked = [row for row in snapshot["accounts"] if row["heat"] is not None]
    silent = [row for row in snapshot["accounts"] if not row["posted"]]
    blocked = [row for row in snapshot["accounts"] if row["posted"] and row["heat"] is None]
    if not ranked:
        parts.append('<p class="note">這個窗口沒有人進入熱度計算。</p>')
    for row in ranked:
        parts.append(_person_html(snapshot, row, diff_rows.get(row["handle"].casefold())))
    if blocked:
        parts.append("<h2>有發文，但沒有熱度</h2>")
        for row in blocked:
            parts.append(
                f'<p class="note">{html.escape(row["display_name"])}（@{html.escape(row["handle"])}）'
                f"：{html.escape(row['heat_note'] or '')}</p>"
            )
    if silent:
        parts.append("<h2>本週未發文</h2>")
        parts.append('<p class="note">仍在追蹤名單裡。沒有計入的貼文，熱度留空，也不會拉動其他人的分數。</p>')
        for row in silent:
            followers = _format_metric(_metric(row, "followers"), "integer", posted=True, compact=True)
            parts.append(
                "<p>"
                f"<strong>{html.escape(row['display_name'])}</strong> "
                f'<span class="handle">@{html.escape(row["handle"])}</span> '
                f'<span class="group">{html.escape(row["group_label_zh"])}</span> '
                f'<span class="note">追蹤數 {html.escape(followers)}</span>'
                "</p>"
            )
    return "\n".join(parts)


def _person_html(snapshot: dict, row: dict, diff_row: dict | None) -> str:
    rank = row["heat_rank"]
    rank_text = f"{rank:02d}" if isinstance(rank, int) else "—"
    lead = " lead" if rank == 1 else ""
    width = _bar_width(row["heat"], snapshot["meta"]["heat"]["scale"])
    delta = ""
    if diff_row and diff_row["heat"]["delta"] is not None:
        delta = _heat_delta_html(diff_row["heat"]["delta"])
    highlights = []
    for column in snapshot["columns"]:
        if not column["highlight"]:
            continue
        shown = _format_metric(
            _metric(row, column["id"]),
            column["format"],
            posted=row["posted"],
            compact=True,
        )
        highlights.append(
            "<div>"
            f"<dt>{html.escape(column['label_zh'])}</dt>"
            f"<dd title=\"{html.escape(column['label_en'])}\">{html.escape(shown)}</dd>"
            "</div>"
        )
    quote = ""
    top = row.get("top_post")
    if top:
        text = html.escape(_truncate(top.get("text") or ""))
        url = html.escape(top["url"], quote=True)
        views = _format_metric(top.get("views"), "integer", posted=True, compact=True)
        quote = (
            "<blockquote>"
            f'<p><a href="{url}">{text}</a></p>'
            f"<footer>{html.escape(top['type_label_zh'])} · 瀏覽 {html.escape(views)} · "
            f'<a href="{url}">在 X 上開啟</a></footer>'
            "</blockquote>"
        )
    return f"""
<article class="person{lead}">
  <div class="rank" aria-label="名次 {rank_text}">{rank_text}</div>
  <div>
    <header>
      <h3>{html.escape(row["display_name"])}</h3>
      <span class="handle">@{html.escape(row["handle"])}</span>
      <span class="group">{html.escape(row["group_label_zh"])}</span>
    </header>
    <div class="heatline">
      <div class="bar" aria-hidden="true"><span style="width:{width:.2f}%"></span></div>
      <div class="score">{row["heat"]:.2f}</div>
      {delta}
    </div>
    <dl class="highlights">{"".join(highlights)}</dl>
    {quote}
  </div>
</article>
"""


def _ledger_html(snapshot: dict) -> str:
    head = ['<th class="who">名字</th>']
    for column in snapshot["columns"]:
        head.append(
            "<th>"
            f"{html.escape(column['label_zh'])}"
            f'<span class="en">{html.escape(column["label_en"])}</span>'
            "</th>"
        )
    body = []
    for row in snapshot["accounts"]:
        rank = row["heat_rank"]
        rank_text = str(rank) if rank is not None else "—"
        cells = [
            '<td class="who">'
            f"{html.escape(rank_text)} {html.escape(row['display_name'])}"
            f'<span class="en">@{html.escape(row["handle"])}</span>'
            "</td>"
        ]
        for column in snapshot["columns"]:
            blank_posts = column["id"] != "followers"
            shown = _format_metric(
                _metric(row, column["id"]),
                column["format"],
                posted=row["posted"] or not blank_posts,
                compact=False,
            )
            cells.append(f"<td>{html.escape(shown)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return (
        "<h2>完整指標</h2>"
        '<div class="scroll"><table><thead><tr>'
        + "".join(head)
        + "</tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
    )


def _diff_html(snapshot: dict, diff: dict | None) -> str:
    if not diff:
        return (
            "<h2>與上週相比</h2>"
            '<p class="note">沒有上一週的快照，所以這次沒有週對週比較。</p>'
        )
    previous = html.escape(diff["previous_week_id"])
    rows = []
    for account in diff["accounts"]:
        heat = account["heat"]
        rank = account["rank"]
        followers = (account["metrics"].get("followers") or {}).get("delta")
        views = (account["metrics"].get("total_views") or {}).get("delta")
        rows.append(
            "<tr>"
            f'<td class="who">{html.escape(account["display_name"])}</td>'
            f"<td>{_num(heat['current'], heat=True)}</td>"
            f"<td>{_signed(heat['delta'], places=2)}</td>"
            f"<td>{_signed(rank['delta'], places=0, suffix='')}</td>"
            f"<td>{_signed(followers, places=0)}</td>"
            f"<td>{_signed(views, places=0)}</td>"
            "</tr>"
        )
    extra = []
    if diff.get("entered"):
        names = ", ".join(item["display_name"] for item in diff["entered"])
        extra.append(f"<p>本週新列入名單：{html.escape(names)}</p>")
    if diff.get("exited"):
        names = ", ".join(item["display_name"] for item in diff["exited"])
        extra.append(f"<p>本週移出名單：{html.escape(names)}</p>")
    left = [row["display_name"] for row in diff["accounts"] if row["left_cohort"]]
    joined = [row["display_name"] for row in diff["accounts"] if row["entered_cohort"]]
    if left:
        extra.append(f"<p>上週有熱度、本週沒有：{html.escape('、'.join(left))}</p>")
    if joined:
        extra.append(f"<p>本週新進入熱度：{html.escape('、'.join(joined))}</p>")
    return (
        f"<h2>與上週相比</h2><p class=\"note\">對照 {previous}。名次變化是上週名次減本週名次，正數代表上升。</p>"
        + "".join(extra)
        + '<div class="scroll"><table><thead><tr>'
        '<th class="who">名字</th><th>熱度</th><th>熱度差</th><th>名次變化</th>'
        "<th>追蹤數差</th><th>總瀏覽差</th></tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def _notes_html(snapshot: dict) -> str:
    notes = snapshot.get("notes") or {}
    path = html.escape(notes.get("path") or "")
    blocks = [
        ("本週話題", notes.get("topics_md") or ""),
        ("重點", notes.get("takeaways_md") or ""),
        ("設計靈感", notes.get("design_md") or ""),
    ]
    sections = []
    for title, body in blocks:
        sections.append(
            "<section>"
            f"<h3>{title}</h3>"
            f"{_markdown_fragment(body)}"
            "</section>"
        )
    hint = "這一段是人工或 AI 的週記，不進入熱度。"
    if not notes.get("present"):
        hint = f"本週還沒有筆記。建立 {path} 後重跑 report。"
    return (
        "<h2>週記</h2>"
        f'<p class="note">{html.escape(hint)}</p>'
        f'<div class="sections">{"".join(sections)}</div>'
    )


def _method_html(snapshot: dict) -> str:
    return (
        '<h2>怎麼算</h2>'
        f'<div class="method"><p>{html.escape(_formula(snapshot))}</p>'
        f"<p>{html.escape(_rules(snapshot))}</p></div>"
    )


def _markdown_fragment(source: str) -> str:
    if not source.strip():
        return '<p class="empty">尚未填寫。</p>'
    parts: list[str] = []
    paragraph: list[str] = []
    items: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            parts.append(f"<p>{_inline(' '.join(paragraph))}</p>")
            paragraph.clear()

    def flush_items() -> None:
        if items:
            lis = "".join(f"<li>{_inline(item)}</li>" for item in items)
            parts.append(f"<ul>{lis}</ul>")
            items.clear()

    for line in source.splitlines():
        stripped = line.strip()
        if not stripped:
            flush_paragraph()
            flush_items()
            continue
        if stripped.startswith("- "):
            flush_paragraph()
            items.append(stripped[2:].strip())
            continue
        flush_items()
        paragraph.append(stripped)
    flush_paragraph()
    flush_items()
    return "".join(parts)


def _inline(text: str) -> str:
    escaped = html.escape(text)
    escaped = _LINK.sub(
        lambda match: (
            f'<a href="{html.escape(match.group(2), quote=True)}">{match.group(1)}</a>'
        ),
        escaped,
    )
    return _BOLD.sub(r"<strong>\1</strong>", escaped)


def _markdown_table(snapshot: dict, diff: dict | None) -> str:
    diff_rows = {}
    if diff:
        diff_rows = {row["handle"].casefold(): row for row in diff["accounts"]}
    header = "| 名次 | 名字 | 群組 | 熱度 | 熱度差 |"
    keys = []
    for column in snapshot["columns"]:
        if column["highlight"]:
            header += f" {column['label_zh']} |"
            keys.append(column)
    header += " 代表貼文 |"
    align = "| --- | --- | --- | ---: | ---: |" + " ---: |" * len(keys) + " --- |"
    lines = [header, align]
    for row in snapshot["accounts"]:
        if row["heat"] is None and row["posted"]:
            continue
        if not row["posted"]:
            continue
        delta = ""
        diff_row = diff_rows.get(row["handle"].casefold())
        if diff_row and diff_row["heat"]["delta"] is not None:
            delta = f"{diff_row['heat']['delta']:+.2f}"
        cells = [
            str(row["heat_rank"]),
            f"{row['display_name']} (@{row['handle']})",
            row["group_label_zh"],
            f"{row['heat']:.2f}",
            delta or "—",
        ]
        for column in keys:
            cells.append(
                _format_metric(
                    _metric(row, column["id"]),
                    column["format"],
                    posted=True,
                    compact=True,
                )
            )
        top = row.get("top_post")
        cells.append(top["url"] if top else "—")
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _ledger_markdown(snapshot: dict) -> str:
    headers = ["名字"] + [column["label_zh"] for column in snapshot["columns"]]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in snapshot["accounts"]:
        cells = [f"{row['display_name']} (@{row['handle']})"]
        for column in snapshot["columns"]:
            cells.append(
                _format_metric(
                    _metric(row, column["id"]),
                    column["format"],
                    posted=row["posted"] or column["id"] == "followers",
                    compact=False,
                )
            )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def _diff_markdown(snapshot: dict, diff: dict | None) -> list[str]:
    if not diff:
        return ["## 與上週相比", "", "沒有上一週的快照。", ""]
    lines = [
        "## 與上週相比",
        "",
        f"對照 {diff['previous_week_id']}。名次變化 = 上週名次 − 本週名次，正數代表上升。",
        "",
    ]
    left = [row["display_name"] for row in diff["accounts"] if row["left_cohort"]]
    if left:
        lines.append("上週有熱度、本週沒有：" + "、".join(left))
        lines.append("")
    lines.append("| 名字 | 熱度 | 熱度差 | 名次變化 | 追蹤數差 | 總瀏覽差 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
    for account in diff["accounts"]:
        lines.append(
            "| "
            + " | ".join(
                [
                    account["display_name"],
                    _num(account["heat"]["current"], heat=True),
                    _signed(account["heat"]["delta"], places=2),
                    _signed(account["rank"]["delta"], places=0),
                    _signed((account["metrics"].get("followers") or {}).get("delta"), places=0),
                    _signed((account["metrics"].get("total_views") or {}).get("delta"), places=0),
                ]
            )
            + " |"
        )
    lines.append("")
    return lines


def _notes_markdown(snapshot: dict) -> list[str]:
    notes = snapshot.get("notes") or {}
    lines = [
        "## 本週話題",
        "",
        notes.get("topics_md") or "尚未填寫。",
        "",
        "## 重點",
        "",
        notes.get("takeaways_md") or "尚未填寫。",
        "",
        "## 設計靈感",
        "",
        notes.get("design_md") or "尚未填寫。",
        "",
    ]
    if not notes.get("present"):
        lines.insert(0, f"週記檔：`{notes.get('path')}`（目前沒有這個檔）")
        lines.insert(1, "")
    return lines


def _formula(snapshot: dict) -> str:
    meta = snapshot["meta"]["heat"]
    parts = []
    for component in meta["components"]:
        percent = component["weight"] * 100
        if abs(percent - round(percent)) < 1e-6:
            weight = f"{percent:.0f}%"
        else:
            weight = f"{percent:.1f}%"
        label = component["source_label_zh"]
        if component["transform"] == "log":
            parts.append(f"{weight} × 正規化 ln({label})")
        else:
            parts.append(f"{weight} × 正規化 {label}")
    scale = meta["scale"]
    joined = " + ".join(parts)
    return (
        f"熱度 = {scale:g} ×（{joined}）。"
        "只在本週有計入貼文的人之間做 min-max。"
        "某一分量全員相同時，值不是 0 就給 1，值是 0 就給 0。"
        "ln 使用自然對數，ln(max(x, 1))，所以底數不影響分數，0 也不會壞掉。"
        "互動率是空值時，這個分量按 0。"
    )


def _rules(snapshot: dict) -> str:
    meta = snapshot["meta"]
    rules = meta["rules"]
    counted = "、".join(rules["counted_labels_zh"])
    excluded = "、".join(rules["excluded_labels_zh"]) or "無"
    filtered = meta.get("filtered") or {}
    return (
        f"計入{counted}，排除{excluded}。"
        "窗口起點包含、終點不包含，時間用 "
        f"{meta['timezone']}。"
        f"本週排除轉發 {filtered.get('excluded_type', 0)} 則、"
        f"窗口外 {filtered.get('outside_window', 0)} 則。"
        "互動率 = 總互動 / 總瀏覽；總瀏覽為 0 時互動率留空。"
        "瀏覽來自 public_metrics.impression_count。"
        "同時是回覆又是引用的貼文，算回覆。"
    )


def _metric(row: dict, metric_id: str):
    return (row.get("metrics") or {}).get(metric_id)


def _sum_metric(snapshot: dict, metric_id: str) -> float | None:
    total = 0.0
    saw = False
    for row in snapshot["accounts"]:
        if not row["posted"]:
            continue
        value = _metric(row, metric_id)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += float(value)
            saw = True
    return total if saw else None


def _format_metric(value, fmt: str, *, posted: bool, compact: bool) -> str:
    if not posted or value is None:
        return "—"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "—"
    if fmt == "percent":
        return f"{float(value) * 100:.2f}%"
    if compact:
        return _compact_zh(float(value))
    if fmt == "integer":
        return f"{int(round_half_up(float(value), 0)):,}"
    if isinstance(value, float) and not float(value).is_integer():
        return f"{value:,.2f}"
    return f"{int(round(float(value))):,}"


def _compact_zh(value: float) -> str:
    sign = "−" if value < 0 else ""
    number = abs(value)
    if number >= 100_000_000:
        return sign + _trim(number / 100_000_000) + "億"
    if number >= 10_000:
        scaled = number / 10_000
        if scaled >= 100 and abs(scaled - round(scaled)) < 1e-9:
            return sign + f"{scaled:,.0f}萬"
        return sign + _trim(scaled) + "萬"
    if float(number).is_integer():
        return sign + f"{int(number):,}"
    return sign + f"{number:,.1f}"


def _trim(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _truncate(text: str, limit: int = 180) -> str:
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1].rstrip() + "…"


def _bar_width(heat: float, scale: float) -> float:
    if scale <= 0:
        return 0
    return max(0.0, min(100.0, float(heat) / float(scale) * 100))


def _heat_delta_html(delta: float) -> str:
    if delta > 0:
        return f'<span class="delta up">▲ {delta:.2f}</span>'
    if delta < 0:
        return f'<span class="delta down">▼ {abs(delta):.2f}</span>'
    return '<span class="delta flat">持平</span>'


def _top_mover(diff: dict | None) -> str | None:
    if not diff:
        return None
    best = None
    for row in diff.get("accounts") or []:
        delta = row["heat"]["delta"]
        if not isinstance(delta, (int, float)):
            continue
        if best is None or delta > best[0]:
            best = (delta, row["display_name"])
    if best is None or best[0] <= 0:
        return None
    return f"{best[1]} {best[0]:+.2f}"


def _num(value, *, heat: bool = False) -> str:
    if value is None:
        return "—"
    if heat:
        return f"{float(value):.2f}"
    return f"{value}"


def _signed(value, *, places: int, suffix: str = "") -> str:
    if value is None:
        return "—"
    number = float(value)
    if number == 0:
        return "持平"
    if places <= 0 and float(number).is_integer():
        return f"{int(number):+,}{suffix}"
    return f"{number:+.{places}f}{suffix}"


def _short_when(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return value
    return parsed.strftime("%Y-%m-%d %H:%M")
