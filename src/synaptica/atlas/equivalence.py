"""Sofía's grade of each rat ↔ human pair of Neuro Atlas (SCOPE §7, «Rata ↔ humano»; v265).

One ``equivalence`` card per pair of ``site/static/atlas/pairs.json``, in its order (hers,
sheet row 10). The card, its controls on her page (clear, partial or disputed, and an
optional note) and the recording of her answer (``Action.SET_GRADE``, with the history of
every grade) were designed in spike S4; until v265 nothing generated the cards, so she was
asked in her sheet (rows 11 and 12) and the site showed every grade as pending.

The card holds only IDs and names, as ``pairs.json``: a new human area or another rat
region changes its hash and the pair comes back to her. The site shows her grade of the
pair as it is today (:func:`graded`); her note, in Spanish, goes on the Spanish page, and
the English page says its English version is pending (CLAUDE.md: nothing in one language
is filled by guess).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from synaptica.review.models import HumanArea, ItemType, PairContent, RatRegion, ReviewItem


def built_pairs(path: Path | None = None) -> list[dict[str, Any]]:
    """The pairs as the viewer has them (``syn atlas build``): IDs and names, no geometry."""
    if path is None:
        from synaptica.config import project_root

        path = project_root() / "site" / "static" / "atlas" / "pairs.json"
    return json.loads(path.read_text("utf-8"))["pairs"]


def item_id(pair: dict[str, Any]) -> str:
    return f"waxholm-{pair['waxholm']['id']}"  # as her search-terms and text cards


def review_items(path: Path | None = None) -> list[ReviewItem]:
    out = []
    for p in built_pairs(path):
        w = p["waxholm"]
        human = [HumanArea(area_id=h["area_id"], label=h["label"], name=h["name"])
                 for h in p["human"]]  # fmt: skip
        out.append(ReviewItem(
            item_type=ItemType.EQUIVALENCE, item_id=item_id(p),
            title_es=f"{w['name']} (rata) ↔ {', '.join(h.name for h in human)}",
            content=PairContent(rat=RatRegion(id=w["id"], acronym=w.get("acronym") or "",
                                              name=w["name"]), human=human),
        ))  # fmt: skip
    return out


def graded(review_dir: Path | None, path: Path | None = None) -> dict[str, dict[str, Any]]:
    """Pair kind → her grade of the pair as it is today: ``grade``, ``note_es`` (or None)
    and ``reviewed_at`` (a date). A pair she has not graded, or graded in another version,
    is left out: the site shows it as pending."""
    from synaptica.review.apply import read_log, state

    if review_dir is None or not review_dir.exists():
        return {}
    events = read_log(review_dir)
    kinds = {item_id(p): p["kind"] for p in built_pairs(path)}
    out = {}
    for item in review_items(path):
        st = state(item, events)
        if st.grade is not None and st.reviewed_at is not None:
            when = st.reviewed_at.date().isoformat()
            out[kinds[item.item_id]] = {"grade": st.grade, "note_es": st.grade_note_es,
                                        "reviewed_at": when}  # fmt: skip
    return out
