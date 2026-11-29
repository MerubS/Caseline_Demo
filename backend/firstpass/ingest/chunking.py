"""Page text -> overlapping chunks for retrieval (RET-1)."""
import re


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Chunks of at most `size` characters overlapping by about `overlap`, cut at whitespace where possible."""
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    if not 0 <= overlap < size:
        raise ValueError("overlap must be at least 0 and smaller than size")
    out, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = max(text.rfind(" ", start + size // 2, end), text.rfind("\n", start + size // 2, end))
            end = cut if cut > start else end
        piece = text[start:end].strip()
        if piece:
            out.append(piece)
        if end >= len(text):
            break
        nxt = max(end - overlap, start + 1)
        space = text.find(" ", nxt, end)  # start the next chunk on a word boundary
        start = space + 1 if 0 <= space < end else nxt
    return out
