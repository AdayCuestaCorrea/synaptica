"""Open clinical trials in Spain for a Neuro Diseases sheet (ADR D11, option C; v267).

Two registries, joined by the EU trial number (``2023-503713-29-00``):

* **ClinicalTrials.gov** API v2, with the strict filter of spike S6: the disease's exact
  MeSH condition, the trial still recruiting overall and a Spanish site recruiting. Every
  kind of trial (drugs, devices, behaviour). Its terms (2023-01-31) ask to cite it, keep it
  current, show the date it processed the data and state every modification: each record
  keeps its ``last_update`` and nothing is translated here.
* **REec** (AEMPS): drug trials authorised in Spain, with title and indication in Spanish
  and English. Its free search drags in other diseases (S6: ALS and a heart attack under
  multiple sclerosis), so a trial is kept only when its **English indication** names the
  disease by a MeSH entry term (:func:`synaptica.diseases.table.matcher`); the measure of
  that rule is in ``docs/fases/fase-3-datos.md``.

No personal data, ever: REec's sponsor contact, each site's principal investigator and its
street address are never read into a record; sites keep the institution and the town.
REec has no link per trial (S6): a trial links to ClinicalTrials.gov when it is there with
its EU number, else to REec's search with the number shown.

Written by ``syn diseases trials`` to ``raw/diseases/trials/<id>.json``, by hand while
Phase 1 keeps ``pipeline.yml`` closed. Nothing is published: trials go only on sheets
Sofía approved, with the notice that the list is informative and not a recommendation.
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

import httpx

from synaptica.diseases.table import matcher, normalise
from synaptica.http import Throttle, get_json

CTGOV = "https://clinicaltrials.gov/api/v2/studies"
REEC_SEARCH = "https://reec.aemps.es/reec-services/busquedaestudios"
REEC_DETAIL = "https://reec.aemps.es/reec-services/json/detalle/{eu}"
REEC_PAGE = "https://reec.aemps.es/reec/public/web.html"  # its search; no page per trial
CTGOV_PAGE = "https://clinicaltrials.gov/study/{nct}"
CTGOV_FIELDS = (
    "NCTId,BriefTitle,OverallStatus,Phase,StudyType,ConditionMeshTerm,SecondaryIdInfo,"
    "StartDate,LastUpdatePostDate,LocationCountry,LocationStatus,LocationCity,LocationFacility"
)
PAGE_SIZE = 100
EU_NUMBER = re.compile(r"^\d{4}-\d{6}-\d{2}-\d{2}$")
REEC_RECRUITING = "2"
PHASES = {"faseUno": "1", "faseDos": "2", "faseTres": "3", "faseCuatro": "4"}


def path(raw_root: Path, disease_id: str) -> Path:
    return raw_root / "diseases" / "trials" / f"{disease_id}.json"


def strict_filter(mesh_name: str) -> str:
    spain = "AREA[LocationCountry]Spain AND AREA[LocationStatus]RECRUITING"
    return (
        f'AREA[ConditionMeshTerm]"{mesh_name}" AND AREA[OverallStatus]RECRUITING AND '
        f"SEARCH[Location]({spain})"
    )


# ---- ClinicalTrials.gov ---------------------------------------------------------------


def trim_ctgov(study: dict[str, Any]) -> dict[str, Any]:
    p = study.get("protocolSection", {})
    ident, status = p.get("identificationModule", {}), p.get("statusModule", {})
    eu = [s["id"] for s in ident.get("secondaryIdInfos", []) if EU_NUMBER.match(s.get("id", ""))]
    sites = [
        {"name": loc.get("facility"), "town": loc.get("city")}
        for loc in p.get("contactsLocationsModule", {}).get("locations", [])
        if loc.get("country") == "Spain" and loc.get("status") == "RECRUITING"
    ]
    meshes = study.get("derivedSection", {}).get("conditionBrowseModule", {}).get("meshes", [])
    return {
        "nct": ident["nctId"],
        "eu": eu[0] if eu else None,
        "title_en": ident.get("briefTitle"),
        "phases": [
            ph.removeprefix("PHASE")
            for ph in p.get("designModule", {}).get("phases", [])
            if ph.startswith("PHASE")
        ],
        "type": p.get("designModule", {}).get("studyType"),
        "status": status.get("overallStatus"),
        "start": status.get("startDateStruct", {}).get("date"),
        "last_update": status.get("lastUpdatePostDateStruct", {}).get("date"),
        "mesh": [m["term"] for m in meshes],
        "sites": sorted(sites, key=lambda s: (s["town"] or "", s["name"] or "")),
    }


def ctgov_trials(
    client: httpx.Client,
    mesh_name: str,
    throttle: Throttle,
) -> list[dict[str, Any]]:
    out, token = [], None
    while True:
        throttle.wait()
        params = {
            "filter.advanced": strict_filter(mesh_name),
            "fields": CTGOV_FIELDS,
            "pageSize": PAGE_SIZE,
            **({"pageToken": token} if token else {}),
        }
        body = get_json(client, CTGOV, params=params)
        out += [trim_ctgov(s) for s in body.get("studies", [])]
        token = body.get("nextPageToken")
        if not token:
            return sorted(out, key=lambda t: t["nct"])


# ---- REec -----------------------------------------------------------------------------


def reec_search(client: httpx.Client, text: str, throttle: Throttle) -> list[dict[str, Any]]:
    throttle.wait()
    body = get_json(
        client, REEC_SEARCH, params={"multiple": text, "estado": REEC_RECRUITING, "xml": "0"}
    )
    rows = body.get("estudio", []) if isinstance(body, dict) else body
    return rows if isinstance(rows, list) else [rows]


def names_disease(row: dict[str, Any], terms: list[str]) -> bool:
    """Its English indication names the disease (S6: the free search is not enough)."""
    return bool(matcher(terms).search(normalise(row.get("indicacion_en") or "")))


def _plain(text: str | None) -> str | None:
    if not text:
        return None
    for k, v in {"&acute;": "'", "&amp;": "&", "&#39;": "'"}.items():
        text = text.replace(k, v)
    return re.sub(r"\s+", " ", re.sub(r"<br\s*/?>", " ", text, flags=re.I)).strip() or None


def trim_reec(detail: dict[str, Any]) -> dict[str, Any]:
    """Only what a sheet shows: never ``investigador``, ``domicilio`` or the sponsor's
    contact (personal data)."""
    info, cal = detail.get("informacion", {}), detail.get("calendario", {})
    prop = detail.get("proposito", {}) or {}
    sites = (detail.get("centros") or {}).get("centro", [])
    if isinstance(sites, dict):
        sites = [sites]
    start = cal.get("fechaInicioReal") or ""
    return {
        "eu": detail["identificador"],
        "title_es": _plain(info.get("tituloPublico")),
        "title_en": _plain(info.get("tituloPublico_en")),
        "indication_es": _plain(info.get("indicacionPublica")),
        "indication_en": _plain(info.get("indicacionPublica_en")),
        "phases": [v for k, v in PHASES.items() if str(prop.get(k, "0")) == "1"],
        "start": "-".join(reversed(start.split("-"))) if start else None,  # dd-mm-yyyy
        "sites": sorted(
            (
                {
                    "name": s.get("nombre"),
                    "town": s.get("localidad"),
                    "province": s.get("provincia"),
                }
                for s in sites
            ),
            key=lambda s: (s["town"] or "", s["name"] or ""),
        ),
    }


def reec_trials(
    client: httpx.Client, disease: dict[str, Any], terms: list[str], throttle: Throttle
) -> tuple[list[dict[str, Any]], int]:
    """The REec trials of the disease and how many its free search returned."""
    found = reec_search(client, disease["reec_search"], throttle)
    out = []
    for row in found:
        if not names_disease(row, terms):
            continue
        throttle.wait()
        out.append(trim_reec(get_json(client, REEC_DETAIL.format(eu=row["identificador"]))))
    return sorted(out, key=lambda t: t["eu"]), len(found)


# ---- the join --------------------------------------------------------------------------


def join(ctgov: list[dict[str, Any]], reec: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per trial. A trial in both keeps REec's Spanish title and indication and
    ClinicalTrials.gov's link; REec's sites when it has them (the authorised Spanish ones),
    else ClinicalTrials.gov's recruiting Spanish sites."""
    by_eu = {t["eu"]: t for t in ctgov if t["eu"]}
    rows, used = [], set()
    for r in reec:
        c = by_eu.get(r["eu"])
        if c:
            used.add(c["nct"])
        rows.append(
            {
                "eu": r["eu"],
                "nct": c["nct"] if c else None,
                "title_es": r["title_es"],
                "title_en": r["title_en"] or (c or {}).get("title_en"),
                "indication_es": r["indication_es"],
                "indication_en": r["indication_en"],
                "phases": r["phases"] or (c or {}).get("phases", []),
                "sites": r["sites"] or (c or {}).get("sites", []),
                "last_update": (c or {}).get("last_update"),
                "sources": ["reec", "ctgov"] if c else ["reec"],
                "url": CTGOV_PAGE.format(nct=c["nct"]) if c else REEC_PAGE,
            }
        )
    for c in ctgov:
        if c["nct"] in used:
            continue
        rows.append(
            {
                "eu": c["eu"],
                "nct": c["nct"],
                "title_es": None,
                "title_en": c["title_en"],
                "indication_es": None,
                "indication_en": None,
                "phases": c["phases"],
                "sites": c["sites"],
                "last_update": c["last_update"],
                "sources": ["ctgov"],
                "url": CTGOV_PAGE.format(nct=c["nct"]),
            }
        )
    return sorted(rows, key=lambda t: (t["nct"] or "", t["eu"] or ""))


def build(
    client: httpx.Client,
    disease: dict[str, Any],
    terms: list[str],
    today: dt.date,
    throttle: Throttle,
) -> dict[str, Any]:
    ctgov = ctgov_trials(client, disease["mesh_name"], throttle)
    reec, searched = reec_trials(client, disease, terms, throttle)
    return {
        "disease": disease["id"],
        "as_of": today.isoformat(),  # the date ClinicalTrials.gov's data were processed
        "counts": {
            "ctgov": len(ctgov),
            "reec_search": searched,
            "reec_kept": len(reec),
            "both": sum(1 for r in reec if r["eu"] in {c["eu"] for c in ctgov}),
        },
        "trials": join(ctgov, reec),
    }
