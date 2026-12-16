"""JSON laid out for people: short values on one line, long ones broken up."""

from __future__ import annotations

import json

# Characters a value can take before it's broken up over several lines.
MAX_LINE = 120
# A list goes one item to a line when any item is longer than this, such as an
# encoded polyline. Lists of ids stay on one line, however many there are.
MAX_LISTED_ITEM = 30


def _breaks_up(value: object) -> bool:
    if isinstance(value, dict):
        return True
    return isinstance(value, list) and any(
        isinstance(item, dict) or (isinstance(item, str) and len(item) > MAX_LISTED_ITEM)
        for item in value)


def laid_out(value: object, indent: str = "") -> str:
    text = json.dumps(value, ensure_ascii=False)
    if not _breaks_up(value) or len(text) <= MAX_LINE:
        return text
    deeper = indent + " "
    if isinstance(value, dict):
        opening, closing = "{}"
        lines = [f"{json.dumps(key, ensure_ascii=False)}: {laid_out(item, deeper)}"
                 for key, item in value.items()]
    else:
        opening, closing = "[]"
        lines = [laid_out(item, deeper) for item in value]
    body = f",\n{deeper}".join(lines)
    return f"{opening}\n{deeper}{body}\n{indent}{closing}"


def serialize(document: dict) -> bytes:
    return (laid_out(document) + "\n").encode("utf-8")
