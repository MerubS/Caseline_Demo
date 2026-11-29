"""Grouping consecutive classified pages into documents (EXT-2). Code, no model."""
import re

from .types import DocGroup, PageClass

_LABEL = re.compile(r"(?:page|p\.?)\s*0*(\d+)\s*(?:of|/)\s*0*(\d+)|page\s*0*(\d+)\b", re.IGNORECASE)


def parse_label(label: str | None) -> tuple[int, int | None] | None:
    """'Page 2 of 3' -> (2, 3); 'P.002/003' -> (2, 3); 'Page 4' -> (4, None); otherwise None."""
    if not label:
        return None
    m = _LABEL.search(label)
    if not m:
        return None
    if m.group(1):
        return int(m.group(1)), int(m.group(2))
    return int(m.group(3)), None


def starts_new(prev: PageClass, cur: PageClass) -> bool:
    if not cur.continues_previous or cur.doc_type != prev.doc_type:
        return True
    lab, prev_lab = parse_label(cur.page_label), parse_label(prev.page_label)
    if lab and lab[0] == 1:
        return True
    return bool(prev_lab and prev_lab[1] is not None and prev_lab[0] >= prev_lab[1])  # "Page n of n" ended it


def group_pages(classes: list[PageClass]) -> list[DocGroup]:
    groups: list[DocGroup] = []
    for i, c in enumerate(classes):
        if i == 0 or starts_new(classes[i - 1], c):
            groups.append(DocGroup(pages=[i], doc_type=c.doc_type))
        else:
            groups[-1].pages.append(i)
    for g in groups:  # first stated value wins
        members = [classes[i] for i in g.pages]
        g.doc_date = next((c.doc_date for c in members if c.doc_date), None)
        g.author = next((c.author for c in members if c.author), None)
        g.author_facility = next((c.author_facility for c in members if c.author_facility), None)
    return groups
