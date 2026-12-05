"""Sources of Neuro Learn's neuromyths section (ADR D11, «Neuromitos»; v269).

Spike S6 found the open seeds: Spanish Wikipedia's «Neuromito» (one section per myth),
English Wikipedia's «Neuromyths» section of *Educational neuroscience* (one subsection per
myth) and the «Brain» section of *List of common misconceptions about science, technology,
and mathematics*, all CC BY-SA 4.0. Each section is pinned to the revision S6 read, so a
sentence drafted from it can be checked tomorrow against the same text, as with the Neuro
Atlas introduction.

Only the sources: nothing is drafted here (an LLM run needs Aday's OK) and nothing goes to
Sofía's queue or the site. Which myths the page covers, and how, is for when Phase 3 starts.
``syn learn myth-sources`` writes ``myth_sources.json`` next to this module; by hand, never
in the pipeline.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from synaptica.http import Throttle
from synaptica.store import utc_today
from synaptica.wiki import LICENCE, fetch_section, read_json, write_json

SOURCES = Path(__file__).with_name("myth_sources.json")


@dataclass(frozen=True)
class Pinned:
    id: str
    lang: str
    title: str
    revid: int
    heading: str


_ES, _ES_REV = "Neuromito", 170822928
_EN, _EN_REV = "Educational neuroscience", 1387279378
_LIST, _LIST_REV = (
    "List of common misconceptions about science, technology, and mathematics",
    1388541225,
)

PINNED = (
    *(Pinned(i, "es", _ES, _ES_REV, h) for i, h in (
        ("es-dominant-hemisphere", "Neuromito: hay un hemisferio cerebral dominante"),
        ("es-hemisphere-by-sex", "Neuromito: en los varones prevalece el hemisferio izquierdo "
                                 "y en las mujeres el derecho"),
        ("es-male-female-brain", "Neuromito: existe un cerebro masculino y un cerebro femenino"),
        ("es-learning-styles", "Neuromito: hay estilos de aprendizaje"),
        ("es-ten-percent", "Neuromito: usamos solo el 10% de nuestro cerebro"),
        ("es-first-language", "Neuromito: hablar un primer idioma antes de un segundo"),
        ("es-hardwired", "Neuromito del cerebro cableado"),
        ("es-brain-size", "Neuromito del tamaño del cerebro"),
        ("es-sleep", "Neuromito del cerebro inactivo durante el sueño"),
        ("es-older-learning", "Neuromito de la imposibilidad del aprendizaje en los ancianos"),
        ("es-before-three", "Neuromito del aprendizaje antes de los 3 años"),
        ("es-mozart", "Neuromito: escuchar música clásica nos hace más inteligentes"),
        ("es-decapitation", "Neuromito de los 30 segundos después de la decapitación"),
        ("es-permanent-damage", "Neuromito: el daño cerebral permanente"),
        ("es-brain-decides", "Neuromito: el cerebro es el que toma nuestras decisiones"),
        ("es-no-new-neurons", "Neuromito: las neuronas no se regeneran"),
        ("es-computer", "Neuromito: el cerebro trabaja como una computadora"),
        ("es-frontal-25", "Neuromito: El lóbulo frontal se desarrolla completamente hasta "
                          "los 25 años"),
    )),
    *(Pinned(i, "en", _EN, _EN_REV, h) for i, h in (
        ("en-left-right", "Left versus right brain"),
        ("en-critical-periods", "Critical periods"),
        ("en-enriched-environments", "Enriched environments"),
        ("en-synaptogenesis", "Synaptogenesis"),
        ("en-male-female", "Male versus female brain"),
        ("en-learning-styles", "Learning styles"),
    )),
    Pinned("en-misconceptions-brain", "en", _LIST, _LIST_REV, "Brain"),
)  # fmt: skip


def update(client: httpx.Client, *, path: Path | None = None,
           throttle: Throttle | None = None) -> tuple[int, list[str]]:  # fmt: skip
    """Store each pinned section's text, kept when already stored at its revision. Returns
    how many were fetched and what failed (a heading the revision lacks, or no prose)."""
    path = path or SOURCES
    stored = read_json(path, "sections")
    throttle = throttle or Throttle(1)
    out: dict[str, Any] = {}
    fetched, failed = 0, []
    for p in PINNED:
        old = stored.get(p.id) or {}
        if old.get("revid") == p.revid and old.get("heading") == p.heading:
            out[p.id] = old
            continue
        text = fetch_section(client, p.lang, p.revid, p.heading, throttle)
        if not text:
            failed.append(f"{p.id}: no section «{p.heading}» in revision {p.revid}")
            continue
        out[p.id] = {"lang": p.lang, "title": p.title, "heading": p.heading,
                     "revid": p.revid,
                     "url": f"https://{p.lang}.wikipedia.org/w/index.php?oldid={p.revid}",
                     "retrieved": utc_today().isoformat(), "text": text}  # fmt: skip
        fetched += 1
    write_json(path, {
        "note": "Sections the neuromyths of Neuro Learn may be drafted from: Wikipedia, each "
        "at a pinned revision. Not drafted, not published. Written by `syn learn "
        "myth-sources`; do not edit by hand.",
        "licence": LICENCE, "sections": out,
    })  # fmt: skip
    return fetched, failed
