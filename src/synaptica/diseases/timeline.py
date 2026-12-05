"""The timeline of studies of a Neuro Diseases sheet (ADR D11, option B; v263, v267).

The warehouse only holds studies since 2026-11-13 (D1), so the history comes from two
cheap sources, counts and metadata only, never a record or an abstract:

* **Studies per year**: PubMed ``esearch`` with ``rettype=count`` for
  ``"<MeSH>"[Majr] AND <year>[pdat]``, one request per year. The last two years come out
  low while MeSH indexing catches up (S6: 46 % of recent records had no MeSH yet), so they
  are marked ``partial`` and the sheet must say so.
* **The most cited** (v263: in place of milestones picked by Sofía, and labelled exactly
  so): OpenAlex has no MeSH filter (measured 2026-12-05), so the candidates are the most
  cited articles of the disease's OpenAlex concept (by its Wikidata item), and only those
  that PubMed indexes with the disease as a major MeSH topic are kept. The MeSH step drops
  what the concept drags in (S6: «Cancer statistics, 2019» under Alzheimer's). Retracted
  works never.

Written by ``syn diseases timeline`` to ``raw/diseases/timeline/<id>.json``, by hand while
Phase 1 keeps ``pipeline.yml`` closed; weekly is enough when it joins the pipeline.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import httpx

from synaptica.http import HttpError, Throttle, get_json

ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
WORKS = "https://api.openalex.org/works"
FIRST_YEAR = 1990
PARTIAL_YEARS = 2  # the current year and the one before: MeSH indexing still behind
CANDIDATES = 50  # most cited works of the concept asked to PubMed
TOP = 10
SELECT = "id,ids,doi,display_name,publication_year,cited_by_count,is_retracted"


def path(raw_root: Path, disease_id: str) -> Path:
    return raw_root / "diseases" / "timeline" / f"{disease_id}.json"


def _esearch(
    client: httpx.Client, params: dict[str, str], term: str, throttle: Throttle, **extra: Any
) -> dict[str, Any]:
    throttle.wait()
    body = get_json(client, ESEARCH, params={**params, "term": term, "retmode": "json", **extra})
    result = body.get("esearchresult", {})
    if "ERROR" in result:
        raise HttpError(f"PubMed esearch error: {result['ERROR']}")
    return result


def yearly_counts(
    client: httpx.Client, mesh_name: str, today: dt.date, params: dict[str, str], throttle: Throttle
) -> list[dict[str, Any]]:
    out = []
    for year in range(FIRST_YEAR, today.year + 1):
        term = f'"{mesh_name}"[Majr] AND {year}[pdat]'
        n = int(_esearch(client, params, term, throttle, rettype="count")["count"])
        out.append({"year": year, "studies": n, "partial": year > today.year - PARTIAL_YEARS})
    return out


def most_cited(
    client: httpx.Client,
    disease: dict[str, Any],
    params: dict[str, str],
    throttle: Throttle,
    openalex: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    concept = f"https://www.wikidata.org/wiki/{disease['wikidata']}"
    body = get_json(
        client,
        WORKS,
        params={
            **(openalex or {}),
            "filter": f"concepts.wikidata:{concept},type:article",
            "sort": "cited_by_count:desc",
            "per_page": CANDIDATES,
            "select": SELECT,
        },
    )
    works = []
    for w in body.get("results", []):
        pmid = ((w.get("ids") or {}).get("pmid") or "").rstrip("/").rsplit("/", 1)[-1]
        if pmid.isdigit() and not w.get("is_retracted"):
            works.append((pmid, w))
    if not works:
        return []
    ors = " OR ".join(f"{p}[uid]" for p, _ in works)
    term = f'({ors}) AND "{disease["mesh_name"]}"[Majr]'
    kept = set(_esearch(client, params, term, throttle, retmax=CANDIDATES)["idlist"])
    out = []
    for pmid, w in works:
        if pmid in kept:
            doi = (w.get("doi") or "").removeprefix("https://doi.org/").lower() or None
            out.append(
                {
                    "pmid": pmid,
                    "doi": doi,
                    "title": w["display_name"],
                    "year": w["publication_year"],
                    "cited_by": w["cited_by_count"],
                }
            )
        if len(out) == TOP:
            break
    return out


def build(
    client: httpx.Client,
    disease: dict[str, Any],
    today: dt.date,
    params: dict[str, str],
    throttle: Throttle,
    openalex: dict[str, str] | None = None,
) -> dict[str, Any]:
    return {
        "disease": disease["id"],
        "mesh": disease["mesh"],
        "as_of": today.isoformat(),
        "sources": {"counts": "PubMed esearch (NLM)", "most_cited": "OpenAlex (CC0) + PubMed"},
        "per_year": yearly_counts(client, disease["mesh_name"], today, params, throttle),
        "most_cited": most_cited(client, disease, params, throttle, openalex),
    }
