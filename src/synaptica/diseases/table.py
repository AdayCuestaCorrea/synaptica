"""The diseases table (``diseases.toml``) and the MeSH entry terms of each disease.

``mesh.json`` holds, per disease, the English entry terms of its descriptor and of every
descriptor under it in the MeSH tree (Relapsing-Remitting Multiple Sclerosis counts as
multiple sclerosis). REec's trials have no MeSH, only a free-text indication in Spanish and
in English; these terms decide on the English one (:mod:`.trials`). Fetched by hand with
``syn diseases mesh`` from NLM's SPARQL endpoint, like Neuro Lab's MeSH; never in the
pipeline. DeCS, the Spanish MeSH, was the plan of v263, but its data need a signed licence
agreement with BIREME (checked 2026-12-05), and the English indication makes it unnecessary
unless the measure says otherwise.
"""

from __future__ import annotations

import functools
import json
import re
import tomllib
from importlib import resources
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).parent
MESH = HERE / "mesh.json"
SPARQL = "https://id.nlm.nih.gov/mesh/sparql"


@functools.cache
def diseases() -> list[dict[str, Any]]:
    text = (resources.files("synaptica.diseases") / "diseases.toml").read_text("utf-8")
    rows = tomllib.loads(text)["disease"]
    want = {"id", "name_es", "name_en", "mesh", "mesh_name", "wikidata", "reec_search"}
    for r in rows:
        if not want <= set(r) <= want | {"extra_terms"}:
            raise ValueError(f"malformed disease row: {r}")
    return rows


def tree_numbers(client: httpx.Client, ui: str) -> list[str]:
    from synaptica.http import get_json

    query = f"""PREFIX meshv: <http://id.nlm.nih.gov/mesh/vocab#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?tn FROM <http://id.nlm.nih.gov/mesh> WHERE {{
  <http://id.nlm.nih.gov/mesh/{ui}> meshv:treeNumber ?t . ?t rdfs:label ?tn .
}} ORDER BY ?tn"""
    doc = get_json(client, SPARQL, params={"query": query, "format": "JSON"})
    return [b["tn"]["value"] for b in doc["results"]["bindings"]]


def fetch(client: httpx.Client) -> dict[str, dict[str, Any]]:
    """Disease id → the descriptors under any of its tree numbers (itself included), the
    sorted English entry terms of all of them, and their rows (``ui``, ``name``, ``tree``,
    ``term``) for matching the warehouse's studies (:mod:`.studies`)."""
    from synaptica.atlas.studies import fetch as fetch_tree

    out = {}
    for d in diseases():
        rows = [r for tn in tree_numbers(client, d["mesh"]) for r in fetch_tree(client, tn)]
        names = {r["ui"]: r["name"] for r in rows}
        if names.get(d["mesh"]) != d["mesh_name"]:
            raise ValueError(
                f"{d['id']}: MeSH {d['mesh']} is {names.get(d['mesh'])!r}, not {d['mesh_name']!r}"
            )
        terms = sorted({r["term"] for r in rows} | set(names.values()))
        unique = sorted({tuple(r[k] for k in ("ui", "name", "tree", "term")) for r in rows})
        out[d["id"]] = {
            "descriptors": sorted(names),
            "terms": terms,
            "rows": [dict(zip(("ui", "name", "tree", "term"), r, strict=True)) for r in unique],
        }
    return out


def write_mesh(body: dict[str, dict[str, Any]], path: Path | None = None) -> bool:
    from synaptica.wiki import write_json

    return write_json(
        path or MESH,
        {
            "note": "English entry terms of each disease's MeSH descriptor and those under it "
            "(NLM, public domain). Written by `syn diseases mesh`.",
            "diseases": body,
        },
    )


@functools.cache
def mesh_rows(path: Path | None = None) -> dict[str, list[dict[str, str]]]:
    p = path or MESH
    if not p.exists():
        return {}
    return {k: v["rows"] for k, v in json.loads(p.read_text("utf-8"))["diseases"].items()}


@functools.cache
def mesh_terms(path: Path | None = None) -> dict[str, list[str]]:
    p = path or MESH
    if not p.exists():
        return {}
    return {k: v["terms"] for k, v in json.loads(p.read_text("utf-8"))["diseases"].items()}


def terms_for(disease: dict[str, Any], path: Path | None = None) -> list[str] | None:
    """Its MeSH entry terms and the table's ``extra_terms``; None before ``syn diseases
    mesh`` has fetched the disease."""
    mesh = mesh_terms(path).get(disease["id"])
    return None if mesh is None else [*mesh, *disease.get("extra_terms", [])]


# ---- matching free text (REec's indications) ------------------------------------------

_ENTITIES = {"&acute;": "'", "&#39;": "'", "&apos;": "'", "&amp;": "&", "&nbsp;": " "}


def normalise(text: str) -> str:
    """Lower case, HTML breaks and the entities REec writes made plain, and no apostrophes:
    REec writes «Parkinson&acute;s», «Parkinson's» and «Parkinsons» (measured 2026-12-05)."""
    for k, v in _ENTITIES.items():
        text = text.replace(k, v)
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub("[\u2019\u00b4`']", "", text)  # «Alzheimer's» and «Alzheimers» alike
    return re.sub(r"\s+", " ", text).strip().lower()


def matcher(terms: list[str]) -> re.Pattern[str]:
    """Whole words, any case. Inverted MeSH forms («Sclerosis, Multiple») never appear in
    running text and are left out; a final -s also counts."""
    plain = sorted({normalise(t) for t in terms if ", " not in t}, key=len, reverse=True)
    body = "|".join(re.escape(t) for t in plain)
    return re.compile(rf"(?<![\w-])(?:{body})s?(?![\w-])")
