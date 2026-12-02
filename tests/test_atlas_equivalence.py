"""Her grade of each rat ↔ human pair (v265): one card per pair, and the site shows the
grade she gave to the pair as it is today, her note in Spanish with the English as a gap."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from synaptica.atlas import equivalence
from synaptica.review.models import Action, Decision, ItemType


def _grade(review: Path, item, grade: str, note: str | None) -> None:
    review.mkdir(parents=True, exist_ok=True)
    d = Decision(item_type=item.item_type, item_id=item.item_id,
                 content_sha256=item.content_sha256, action=Action.SET_GRADE,
                 payload={"grade": grade, "note_es": note}, reviewed_by="sofia",
                 reviewed_at=dt.datetime(2026, 12, 3, 9, tzinfo=dt.UTC),
                 source="issue#9")  # fmt: skip
    with (review / "decisions.jsonl").open("a") as f:
        f.write(d.model_dump_json() + "\n")


def test_one_card_per_pair_in_her_order() -> None:
    items = equivalence.review_items()
    pairs = equivalence.built_pairs()
    assert [i.item_id for i in items] == [f"waxholm-{p['waxholm']['id']}" for p in pairs]
    assert {i.item_type for i in items} == {ItemType.EQUIVALENCE}
    assert items[0].title_es == "Caudate putamen (rata) ↔ Caudate, Putamen"


def test_graded_only_for_the_pair_as_it_is_today(tmp_path: Path) -> None:
    review = tmp_path / "review"
    assert equivalence.graded(review) == {}
    item = equivalence.review_items()[0]
    _grade(review, item, "partial", "El caudado y el putamen están separados en el humano.")
    assert equivalence.graded(review) == {
        "striatum": {
            "grade": "partial",
            "note_es": "El caudado y el putamen están separados en el humano.",
            "reviewed_at": "2026-12-03",
        }
    }
    # Another human area in the pair: a new hash, so her grade no longer counts.
    path = tmp_path / "pairs.json"
    data = {"pairs": equivalence.built_pairs()}
    data["pairs"][0]["human"] = data["pairs"][0]["human"][:1]
    path.write_text(json.dumps(data))
    assert equivalence.graded(review, path) == {}


def test_her_queue_has_the_pairs_until_she_grades_them(tmp_path: Path) -> None:
    from synaptica.review.collect import collect

    def queue():
        return collect(tmp_path / "none.duckdb", tmp_path / "derived", tmp_path / "review",
                       dt.date(2026, 12, 3), glossary=[], lab_texts=[], atlas_texts=[],
                       region_terms=[], labels=[])  # fmt: skip

    pairs = [i for i in queue().items if i.item_type is ItemType.EQUIVALENCE]
    assert len(pairs) == len(equivalence.built_pairs())
    _grade(tmp_path / "review", pairs[0], "clear", None)
    left = [i for i in queue().items if i.item_type is ItemType.EQUIVALENCE]
    assert [i.item_id for i in left] == [i.item_id for i in pairs[1:]]


def test_the_site_shows_her_grade_and_her_note(tmp_path: Path) -> None:
    from synaptica.site.build import SiteBuilder
    from synaptica.site.check import check_site

    data, site = tmp_path / "data", tmp_path / "site"
    licensed = {"hero": {"files": [], "author": "Sofía", "licence": "CC BY-SA 4.0"}}
    item = equivalence.review_items()[0]
    _grade(data / "review", item, "partial", "El caudado y el putamen, juntos.")
    SiteBuilder(site, images=licensed, data_dir=data).build()
    assert check_site(site).passed
    es = (site / "es" / "atlas" / "regiones" / "waxholm-caudate-putamen.html").read_text()
    en = (site / "en" / "atlas" / "regions" / "waxholm-caudate-putamen.html").read_text()
    assert "<strong>parcial</strong>" in es and "El caudado y el putamen, juntos." in es
    assert "<strong>partial</strong>" in en and "juntos" not in en
    assert 'href="#gap-pair_note_en"' in en and "gap-pair_note_en" not in es
    atlas = (site / "es" / "atlas.html").read_text()
    assert ">parcial</span>" in atlas
