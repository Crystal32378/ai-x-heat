"""Weekly editorial notes. They are a slot for a human or an AI pass.

Topics, takeaways, and design picks are stored next to the numbers and are
never inputs to the heat score.
"""

from __future__ import annotations

import re
from pathlib import Path

from ai_x_heat.compute import empty_notes
from ai_x_heat.labels import NOTE_SECTIONS

_HEADING = re.compile(r"^#{1,3}\s+(.+?)\s*$")


def load_notes(path: Path) -> dict:
    if not path.is_file():
        return empty_notes(path.as_posix())
    text = path.read_text(encoding="utf-8")
    sections = parse_note_sections(text)
    return {
        "present": True,
        "path": path.as_posix(),
        "topics_md": sections["topics"],
        "takeaways_md": sections["takeaways"],
        "design_md": sections["design"],
    }


def parse_note_sections(text: str) -> dict[str, str]:
    aliases = {}
    for key, names in NOTE_SECTIONS:
        for name in names:
            aliases[name.casefold()] = key
    buckets = {key: [] for key, _names in NOTE_SECTIONS}
    current: str | None = None
    for line in text.splitlines():
        heading = _HEADING.match(line.strip())
        if heading:
            current = aliases.get(heading.group(1).strip().casefold())
            continue
        if current is not None:
            buckets[current].append(line)
    return {key: "\n".join(lines).strip() for key, lines in buckets.items()}
