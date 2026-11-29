"""Reads the interfaces in frontend/src/lib/types.ts: name -> (all keys, required keys)."""
import re
from pathlib import Path

TYPES_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "types.ts"


def _strip_nested(body: str) -> str:
    """Removes inner { ... } groups (inline object types) so only top-level keys remain."""
    prev = None
    while prev != body:
        prev, body = body, re.sub(r"\{[^{}]*\}", "", body)
    return body


def interfaces() -> dict[str, tuple[set[str], set[str]]]:
    src = re.sub(r"/\*.*?\*/|//[^\n]*", "", TYPES_TS.read_text(encoding="utf-8"), flags=re.S)
    out = {}
    for m in re.finditer(r"interface\s+(\w+)\s*\{", src):
        depth, i = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(src[i], 0)
            i += 1
        body = _strip_nested(src[m.end():i - 1])
        keys = re.findall(r"(\w+)(\??)\s*:", body)
        out[m.group(1)] = ({k for k, _ in keys}, {k for k, opt in keys if not opt})
    return out
