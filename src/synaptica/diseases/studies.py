"""The recent studies of each disease, from the warehouse (ADR D11, option B: the timeline's
newest part; v268).

The same matcher as Neuro Atlas's pairs and Neuro Lab's techniques
(:class:`synaptica.atlas.studies.Matcher`): a study is the disease's when its MeSH holds the
disease's descriptor or one under it, or when its title or keywords name it (or its abstract,
from the cache only, twice). Like a technique, the text is read for every study, with or
without MeSH: S6 found that 46 % of the warehouse's recent records had no MeSH yet, and
the disease in the title or keywords of those doubled what MeSH alone finds.

Nothing is published: :func:`counts` is the measure, and the sheet that lists them needs
Sofía's approval.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from synaptica.atlas import studies as atlas_studies
from synaptica.diseases.table import diseases, mesh_rows
from synaptica.narrative.sources import abstract_for


def matcher(path: Path | None = None) -> atlas_studies.Matcher:
    rows = [r for rs in mesh_rows(path).values() for r in rs]
    roots = {d["id"]: [d["mesh"]] for d in diseases()}
    extra = {d["id"]: list(d.get("extra_terms", [])) for d in diseases()}
    return atlas_studies.Matcher(rows, roots, extra)


def disease_studies(
    warehouse: Path,
    columns: tuple[str, ...],
    *,
    cache_root: Path | None = None,
    abstract: Callable[..., Any] = abstract_for,
    match: atlas_studies.Matcher | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """Disease id → its neuroscience studies that are not noise (``columns`` of
    ``dim_study`` plus ``basis``: ``mesh`` when MeSH gives it, else ``text``), newest
    first. Abstracts only from the cache: never the network."""
    match = match or matcher()
    out: dict[str, list[dict[str, Any]]] = {}
    for row, uis, kw, mesh_names in atlas_studies._rows(warehouse, columns):
        by_mesh = match.mesh(uis, mesh_names)
        text = abstract({k: row.get(k) for k in ("pmid", "doi", "pmcid", "sources")},
                        cache_root=cache_root)  # fmt: skip
        by_text = match.text(" ".join([row["title"] or "", *kw]), text[0] if text else "")
        for did in sorted(by_mesh | by_text):
            out.setdefault(did, []).append(row | {"basis": "mesh" if did in by_mesh else "text"})
    return out


def counts(found: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, int]]:
    out = {}
    for d in diseases():
        mine = found.get(d["id"], [])
        n = {b: sum(s["basis"] == b for s in mine) for b in ("mesh", "text")}
        out[d["id"]] = {"studies": len(mine), **n}
    return out
