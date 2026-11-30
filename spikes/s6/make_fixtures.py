"""Build the S6 fixtures from the probe cache, without network (throwaway spike code).

    S6_CACHE=<scratchpad>/s6 uv run python spikes/s6/make_fixtures.py

Fixtures are small (a few records) and carry no personal data: REec contact fields
(person, phone, e-mail, fax, address) and each centre's principal investigator are
replaced by REDACTED. Facility names, cities and regions stay: they are institutions.
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path

CACHE = Path(os.environ["S6_CACHE"])
OUT = Path(__file__).parent / "fixtures"
REDACTED = "[REDACTED in fixture: personal data]"
PERSONAL = {"personaContacto", "telefono", "mail", "fax", "domicilio", "investigador"}


def body(name: str) -> dict:
    return json.loads(json.loads((CACHE / f"{name}.json").read_text())["body"])


def scrub(obj: object) -> object:
    if isinstance(obj, dict):
        return {k: (REDACTED if k in PERSONAL and v else scrub(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(x) for x in obj]
    return obj


def write(name: str, data: object) -> None:
    path = OUT / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    print(f"  {path.relative_to(OUT.parent)}  {path.stat().st_size} B")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    # ClinicalTrials.gov: a count response and two studies (one carries an EU CT number).
    write("ctgov_count_parkinson_strict.json", body("ctgov-parkinson-strict"))
    studies = body("ctgov-parkinson-list")["studies"]
    with_eu = [
        s
        for s in studies
        if any(
            "-" in x.get("id", "") and x.get("id", "")[:2] == "20"
            for x in s["protocolSection"]["identificationModule"].get("secondaryIdInfos", [])
        )
    ]
    without = [s for s in studies if s not in with_eu]
    picked = json.loads(json.dumps(with_eu[:1] + without[:1]))
    for s in picked:  # keep Spanish sites only: the rest is size, not shape
        locs = s["protocolSection"]["contactsLocationsModule"]
        locs["locations"] = [x for x in locs["locations"] if x.get("country") == "Spain"][:3]
    write("ctgov_studies_parkinson_es.json", {"studies": picked})
    # REec: a search page cut to three studies and one detail, without personal data.
    found = body("reec-parkinson")
    write("reec_search_parkinson_recruiting.json", {"estudio": found["estudio"][:3]})
    detail = scrub(body("reec-detail-2023-503713-29-00"))
    detail["centros"]["centro"] = detail["centros"]["centro"][:2]
    write("reec_detail_2023-503713-29-00.json", detail)
    # CTIS: the undocumented search response, one record.
    ctis = [p for p in glob.glob(str(CACHE / "ctis-parkinson-*.json"))]
    smallest = min(ctis, key=lambda p: json.loads(Path(p).read_text())["body"].count("ctNumber"))
    one = json.loads(json.loads(Path(smallest).read_text())["body"])
    write("ctis_search_parkinson_es.json", one)
    # PubMed: one esearch count (history per year for the timeline).
    write("esearch_count_parkinson_2025.json", body("esearch-parkinson-2025"))


if __name__ == "__main__":
    main()
