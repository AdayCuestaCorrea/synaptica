"""S6 probe: open clinical trials in Spain for Neuro Diseases (throwaway spike code).

Asks three registries how many trials are recruiting in Spain today for four example
diseases, with few, identified and cached requests (generic User-Agent from S1, no
e-mail). Responses are cached under $S6_CACHE so a re-run sends nothing.

    S6_CACHE=<scratchpad>/s6 uv run python spikes/s6/probe.py

Prints one table per registry; the README of this folder keeps the numbers.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "s1"))
from common import client, get

CACHE = Path(os.environ["S6_CACHE"])
CACHE.mkdir(parents=True, exist_ok=True)

# Example diseases: (key, ClinicalTrials.gov condition, free text for REec/CTIS).
DISEASES = [
    ("alzheimer", "Alzheimer Disease", "alzheimer"),
    ("parkinson", "Parkinson Disease", "parkinson"),
    ("ms", "Multiple Sclerosis", "esclerosis multiple"),
    ("epilepsy", "Epilepsy", "epilepsia"),
]

CTGOV = "https://clinicaltrials.gov/api/v2/studies"
REEC = "https://reec.aemps.es/reec-services/busquedaestudios"
CTIS = "https://euclinicaltrials.eu/ctis-public-api/search"


def cached(name: str, fetch: Any) -> tuple[int, str]:
    """Return (status, body) from the cache, or fetch once and store it."""
    path = CACHE / f"{name}.json"
    if path.exists():
        saved = json.loads(path.read_text())
        return saved["status"], saved["body"]
    r = fetch()
    path.write_text(json.dumps({"status": r.status_code, "body": r.text}))
    return r.status_code, r.text


def key(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:10]


def ctgov(c: Any) -> None:
    print("\nClinicalTrials.gov API v2")
    for k, cond, _ in DISEASES:
        # (a) overall status RECRUITING + any site in Spain; (b) a Spanish site recruiting.
        variants = {
            "overall": {
                "query.cond": cond,
                "query.locn": "Spain",
                "filter.overallStatus": "RECRUITING",
            },
            "site_es": {
                "query.cond": cond,
                "filter.advanced": "AREA[LocationCountry]Spain AND AREA[LocationStatus]RECRUITING",
            },
        }
        counts = {}
        for name, params in variants.items():
            p = {**params, "countTotal": "true", "pageSize": "1", "fields": "NCTId"}
            st, body = cached(f"ctgov-{k}-{name}", lambda p=p: get(c, CTGOV, params=p))
            counts[name] = json.loads(body).get("totalCount") if st == 200 else f"HTTP {st}"
        print(f"  {k:10} overall={counts['overall']}  site_es={counts['site_es']}")


def reec(c: Any) -> None:
    print("\nREec (AEMPS) busquedaestudios, estado=2 (reclutando)")
    for k, _, text in DISEASES:
        p = {"multiple": text, "estado": "2", "xml": "0"}
        st, body = cached(f"reec-{k}", lambda p=p: get(c, REEC, params=p, pause=1.0))
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            print(f"  {k:10} HTTP {st}, not JSON: {body[:120]!r}")
            continue
        rows = data if isinstance(data, list) else data.get("estudios", data)
        n = len(rows) if isinstance(rows, list) else "?"
        print(f"  {k:10} HTTP {st} studies={n}  type={type(data).__name__}")


def ctis(c: Any) -> None:
    print("\nCTIS public portal (undocumented search endpoint behind the web page)")
    for k, _, text in DISEASES:
        body = {
            "pagination": {"page": 1, "size": 1},
            "sort": {"property": "decisionDate", "direction": "DESC"},
            "searchCriteria": {"containAll": text, "msc": [724], "status": [2]},
        }
        name = f"ctis-{k}-{key(json.dumps(body, sort_keys=True))}"
        st, raw = cached(name, lambda b=body: c.post(CTIS, json=b))
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            print(f"  {k:10} HTTP {st}, not JSON: {raw[:120]!r}")
            continue
        total = data.get("pagination", {}).get("totalRecords", "?") if st == 200 else raw[:160]
        print(f"  {k:10} HTTP {st} total={total}")


FIELDS = (
    "NCTId,BriefTitle,OverallStatus,Phase,StudyType,Condition,ConditionMeshTerm,"
    "SecondaryIdInfo,StartDate,LastUpdatePostDate,LocationCountry,LocationStatus,"
    "LocationCity,LocationFacility"
)


def ctgov_list(c: Any) -> None:
    """All Spanish recruiting sites per disease, few fields, to cross with REec by EU number."""
    print("\nClinicalTrials.gov, full lists (site in Spain recruiting)")
    for k, cond, _ in DISEASES:
        p = {
            "query.cond": cond,
            "filter.advanced": "AREA[LocationCountry]Spain AND AREA[LocationStatus]RECRUITING",
            "pageSize": "100",
            "fields": FIELDS,
        }
        st, body = cached(f"ctgov-{k}-list", lambda p=p: get(c, CTGOV, params=p))
        print(f"  {k:10} HTTP {st} studies={len(json.loads(body).get('studies', []))}")


def reec_detail(c: Any) -> None:
    eu = "2023-503713-29-00"
    url = f"https://reec.aemps.es/reec-services/json/detalle/{eu}"
    st, body = cached(f"reec-detail-{eu}", lambda: get(c, url, pause=1.0))
    print(f"\nREec detail {eu}: HTTP {st}, {len(body)} B")


def ctis_status(c: Any) -> None:
    """Which undocumented status code means recruiting? Parkinson only, codes 3 and 4."""
    for code in (3, 4):
        body = {
            "pagination": {"page": 1, "size": 3},
            "sort": {"property": "decisionDate", "direction": "DESC"},
            "searchCriteria": {"containAll": "parkinson", "msc": [724], "status": [code]},
        }
        name = f"ctis-parkinson-{key(json.dumps(body, sort_keys=True))}"
        st, raw = cached(name, lambda b=body: c.post(CTIS, json=b))
        data = json.loads(raw)
        total = data["pagination"]["totalRecords"]
        sample = [(d["ctNumber"], d["ctStatus"]) for d in data["data"]]
        print(f"  status={code}: HTTP {st} total={total} sample={sample}")


def ctgov_strict(c: Any) -> None:
    """Exact MeSH condition + overall RECRUITING + a Spanish site RECRUITING (counts only)."""
    print("\nClinicalTrials.gov, strict filter")
    for k, cond, _ in DISEASES:
        adv = (
            f'AREA[ConditionMeshTerm]"{cond}" AND AREA[OverallStatus]RECRUITING AND '
            "SEARCH[Location](AREA[LocationCountry]Spain AND "
            "AREA[LocationStatus]RECRUITING)"
        )
        p = {"filter.advanced": adv, "countTotal": "true", "pageSize": "1", "fields": "NCTId"}
        st, body = cached(f"ctgov-{k}-strict", lambda p=p: get(c, CTGOV, params=p))
        print(f"  {k:10} HTTP {st} total={json.loads(body).get('totalCount')}")


ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
OPENALEX = "https://api.openalex.org/works"


def timeline(c: Any) -> None:
    """History the warehouse lacks: PubMed counts per year (count only) and top-cited works."""
    print("\nPubMed esearch counts, [MeSH Major Topic] by publication year")
    for k, cond, _ in DISEASES:
        row = []
        for year in (1995, 2005, 2015, 2025):
            p = {
                "db": "pubmed",
                "term": f'"{cond}"[MeSH Major Topic] AND {year}[pdat]',
                "rettype": "count",
                "retmode": "json",
                "tool": "synaptica",
            }
            _st, body = cached(f"esearch-{k}-{year}", lambda p=p: get(c, ESEARCH, params=p))
            row.append(f"{year}={json.loads(body)['esearchresult']['count']}")
        print(f"  {k:10} " + "  ".join(row))
    p = {
        "search": "alzheimer disease",
        "sort": "cited_by_count:desc",
        "per-page": "5",
        "select": "id,doi,title,publication_year,cited_by_count",
    }
    _st, body = cached("openalex-alzheimer-top", lambda: get(c, OPENALEX, params=p))
    print("\nOpenAlex, most cited for 'alzheimer disease'")
    for w in json.loads(body)["results"]:
        print(f"  {w['publication_year']} {w['cited_by_count']:>6}  {w['title'][:80]}")


EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
NEUROMYTH_PAPERS = [
    "PMC3475349",
    "PMC5554523",
    "PMC10776319",
    "10.3389/fpsyg.2020.591923",
    "10.3389/feduc.2021.665752",
]
WIKI = {
    "en": ["Neuromyth", "List of common misconceptions about science, technology, and mathematics"],
    "es": ["Neuromito"],
}


def neuromyths(c: Any) -> None:
    """Licence of candidate seed sources for the neuromyths section (no text is kept)."""
    print("\nEurope PMC licence of neuromyth papers")
    for ref in NEUROMYTH_PAPERS:
        field = "PMCID" if ref.startswith("PMC") else "DOI"
        p = {"query": f"{field}:{ref}", "format": "json", "resultType": "core"}
        _st, body = cached(f"epmc-{key(p['query'])}", lambda p=p: get(c, EPMC, params=p))
        hits = json.loads(body)["resultList"]["result"]
        for h in hits[:1]:
            print(
                f"  {ref:28} {h.get('license', '?'):10} {h.get('pubYear')} "
                f"{h.get('journalInfo', {}).get('journal', {}).get('title', '')[:30]} | "
                f"{h.get('title', '')[:70]}"
            )
    print("\nWikipedia pages (exists, last revision, brain sections)")
    for lang, titles in WIKI.items():
        api = f"https://{lang}.wikipedia.org/w/api.php"
        for t in titles:
            p = {
                "action": "parse",
                "page": t,
                "prop": "sections|revid",
                "format": "json",
                "redirects": "1",
            }
            _st, body = cached(f"wiki-{lang}-{key(t)}", lambda p=p, a=api: get(c, a, params=p))
            d = json.loads(body)
            if "error" in d:
                print(f"  {lang}:{t}: {d['error'].get('code')}")
                continue
            secs = [
                x["line"]
                for x in d["parse"]["sections"]
                if any(w in x["line"].lower() for w in ("brain", "neuro", "cereb", "mito"))
            ]
            print(f"  {lang}:{d['parse']['title']} rev={d['parse']['revid']} sections={secs[:8]}")


if __name__ == "__main__":
    with client() as c:
        for step in sys.argv[1:] or ["ctgov", "reec", "ctis"]:
            globals()[step](c)
