"""Neuro Diseases, the data side (v267): trials in Spain from ClinicalTrials.gov and REec
joined by EU number, and the timeline (PubMed counts per year, the most cited). No network:
the fixtures are spike S6's, personal data already redacted."""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path

import httpx

from synaptica.diseases import table, timeline, trials
from synaptica.http import Throttle, make_client

FIX = Path(__file__).parent / "fixtures" / "diseases"
CTGOV = json.loads((FIX / "ctgov_studies_parkinson_es.json").read_text())
SEARCH = json.loads((FIX / "reec_search_parkinson_recruiting.json").read_text())
DETAIL = json.loads((FIX / "reec_detail_2023-503713-29-00.json").read_text())
PARKINSON = next(d for d in table.diseases() if d["id"] == "parkinson")


def no_wait() -> Throttle:
    return Throttle(1000, clock=lambda: 0.0, sleep=lambda _s: None)


# ---- the table and the matching rule -----------------------------------------------------


def test_the_table_and_its_terms() -> None:
    assert [d["id"] for d in table.diseases()] == [
        "alzheimer", "parkinson", "multiple-sclerosis", "epilepsy"]  # fmt: skip
    epilepsy = next(d for d in table.diseases() if d["id"] == "epilepsy")
    terms = table.terms_for(epilepsy)
    assert "Epilepsy" in terms and "focal onset seizures" in terms  # MeSH + measured extras
    assert table.terms_for(PARKINSON, Path("/nonexistent.json")) is None


def test_the_rule_reads_reec_spellings_and_drops_other_diseases() -> None:
    """Measured 2026-12-05: REec writes «Parkinson&acute;s», «Parkinson's» and «Parkinsons»;
    its free search for multiple sclerosis brings ALS and a heart attack."""
    pd = table.terms_for(PARKINSON)
    for text in [
        "Fatigue symptoms associated with Parkinson&acute;s Disease.<br/>",
        "Parkinsons disease (PD)",
        "Early stages of idiopathic Parkinson's disease",
    ]:
        assert trials.names_disease({"indicacion_en": text}, pd), text
    ms = table.terms_for(next(d for d in table.diseases() if d["id"] == "multiple-sclerosis"))
    assert trials.names_disease({"indicacion_en": "Relapsing remitting multiple sclerosis"}, ms)
    for text in [
        "Sporadic amyotrophic lateral sclerosis",
        "Acute myocardial infarction",
        "Nervous system diseases",
        "Sclerosis, Disseminated",
        "",
    ]:
        assert not trials.names_disease({"indicacion_en": text}, ms), text
    # Whole words only: a word that merely contains the term does not count.
    assert not table.matcher(["MS"]).search(table.normalise("Systems biology"))


# ---- trials ----------------------------------------------------------------------------


def test_ctgov_record_keeps_spanish_recruiting_sites_and_the_eu_number() -> None:
    t = trials.trim_ctgov(CTGOV["studies"][0])
    assert t["nct"] == "NCT07174310" and t["eu"] == "2025-522683-32-00"
    assert t["phases"] == ["3"] and t["status"] == "RECRUITING"
    assert t["last_update"] == "2026-11-05" and t["mesh"] == ["Parkinson Disease"]
    assert {s["town"] for s in t["sites"]} == {"Elche", "Sant Cugat del Vallès",
                                               "Donostia / San Sebastian"}  # fmt: skip
    assert trials.trim_ctgov(CTGOV["studies"][1])["eu"] is None


def test_reec_record_has_no_personal_data() -> None:
    t = trials.trim_reec(DETAIL)
    assert t["eu"] == "2023-503713-29-00" and t["phases"] == ["4"]
    assert t["start"] == "2023-12-13"
    assert t["indication_en"] == "Fatigue symptoms associated with Parkinson's Disease."
    assert t["sites"][0] == {"name": "Complexo Hospitalario Universitario A Coruna",
                             "town": "A Coruna", "province": "CORUÑA"}  # fmt: skip
    text = json.dumps(t, ensure_ascii=False)
    assert "REDACTED" not in text and "investigador" not in text and "domicilio" not in text


def transport(ctgov_pages: list[dict], seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        url = str(request.url)
        if url.startswith(trials.CTGOV):
            token = request.url.params.get("pageToken")
            return httpx.Response(200, json=ctgov_pages[int(token) if token else 0])
        if url.startswith(trials.REEC_SEARCH):
            return httpx.Response(200, json=SEARCH)
        eu = url.rsplit("/", 1)[-1]
        return httpx.Response(200, json=DETAIL | {"identificador": eu})

    return httpx.MockTransport(handler)


def test_build_joins_by_eu_number_and_pages_through_ctgov() -> None:
    both = copy.deepcopy(CTGOV["studies"][0])
    both["protocolSection"]["identificationModule"]["secondaryIdInfos"] = [
        {"id": "2024-510959-35-00", "type": "CTIS"}]  # fmt: skip
    pages = [{"studies": [both], "nextPageToken": "1"}, {"studies": [CTGOV["studies"][1]]}]
    seen: list[httpx.Request] = []
    with make_client(transport(pages, seen)) as client:
        body = trials.build(client, PARKINSON, table.terms_for(PARKINSON),
                            dt.date(2026, 12, 5), no_wait())  # fmt: skip
    assert body["counts"] == {"ctgov": 2, "reec_search": 3, "reec_kept": 3, "both": 1}
    rows = {(r["nct"], r["eu"]): r for r in body["trials"]}
    joined = rows[("NCT07174310", "2024-510959-35-00")]
    assert joined["sources"] == ["reec", "ctgov"]
    assert joined["url"] == "https://clinicaltrials.gov/study/NCT07174310"
    assert joined["title_es"].startswith("Ensayo clínico")  # REec's Spanish title
    assert rows[("NCT02982512", None)]["sources"] == ["ctgov"]
    reec_only = rows[(None, "2023-503713-29-00")]
    assert reec_only["sources"] == ["reec"] and reec_only["url"] == trials.REEC_PAGE
    adv = seen[0].url.params["filter.advanced"]
    assert 'AREA[ConditionMeshTerm]"Parkinson Disease"' in adv and "Spain" in adv
    assert seen[1].url.params["pageToken"] == "1"


# ---- timeline --------------------------------------------------------------------------


def test_counts_per_year_mark_the_last_two_years_partial() -> None:
    terms: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        terms.append(request.url.params["term"])
        assert request.url.params["rettype"] == "count"
        return httpx.Response(200, json={"esearchresult": {"count": "7"}})

    with make_client(httpx.MockTransport(handler)) as client:
        years = timeline.yearly_counts(client, "Parkinson Disease", dt.date(2026, 12, 5),
                                       {"db": "pubmed"}, no_wait())  # fmt: skip
    assert years[0] == {"year": 1990, "studies": 7, "partial": False}
    assert [y["year"] for y in years if y["partial"]] == [2025, 2026]
    assert terms[-1] == '"Parkinson Disease"[Majr] AND 2026[pdat]'


def work(n: int, pmid: str | None, retracted: bool = False) -> dict:
    return {"id": f"https://openalex.org/W{n}", "display_name": f"Work {n}",
            "ids": {"pmid": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}"} if pmid else {},
            "doi": f"https://doi.org/10.1/W{n}", "publication_year": 2000 + n,
            "cited_by_count": 1000 - n, "is_retracted": retracted}  # fmt: skip


def test_most_cited_keeps_only_works_pubmed_indexes_under_the_disease() -> None:
    """«Cancer statistics» under Alzheimer's (S6) is what the MeSH step drops."""
    asked: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.openalex.org":
            asked["filter"] = request.url.params["filter"]
            return httpx.Response(200, json={"results": [
                work(1, "11"), work(2, "22"), work(3, None), work(4, "44", retracted=True),
                work(5, "55")]})  # fmt: skip
        asked["term"] = request.url.params["term"]
        return httpx.Response(200, json={"esearchresult": {"idlist": ["55", "11", "44"]}})

    with make_client(httpx.MockTransport(handler)) as client:
        top = timeline.most_cited(client, PARKINSON, {"db": "pubmed"}, no_wait())
    assert [w["pmid"] for w in top] == ["11", "55"]  # OpenAlex's order, by citations
    assert top[0] == {"pmid": "11", "doi": "10.1/w1", "title": "Work 1", "year": 2001,
                      "cited_by": 999}  # fmt: skip
    assert asked["filter"] == ("concepts.wikidata:https://www.wikidata.org/wiki/Q11085,"
                               "type:article")  # fmt: skip
    assert asked["term"] == '(11[uid] OR 22[uid] OR 55[uid]) AND "Parkinson Disease"[Majr]'


# ---- recent studies from the warehouse (v268) --------------------------------------------


def test_recent_studies_by_mesh_or_by_text(tmp_path: Path) -> None:
    """Half the recent records have no MeSH yet (S6): the title or keywords also count, and
    the MeSH descriptors under the disease's (relapsing-remitting MS) count as it."""
    import duckdb

    from synaptica.diseases import studies

    path = tmp_path / "w.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("""create table dim_study (study_id varchar, pmid varchar, doi varchar,
            pmcid varchar, sources varchar[], title varchar, entered_on date,
            published_on date, is_neuro boolean, news_type varchar)""")
        con.execute("create table int_pubmed__records (pmid varchar, mesh_uis varchar[], "
                    "keywords varchar[])")  # fmt: skip
        d = dt.date(2026, 12, 1)
        con.executemany("insert into dim_study values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            ("s1", "1", None, None, ["pubmed"], "Dopamine and gait", d, d, True, None),
            ("s2", "2", None, None, ["pubmed"], "Early Parkinson's disease biomarkers", d, d,
             True, None),
            ("s3", "3", None, None, ["pubmed"], "Relapses over ten years", d, d, True, None),
            ("s4", "4", None, None, ["pubmed"], "Parkinson's disease, noise", d, d, True,
             "noise"),
            ("s5", "5", None, None, ["pubmed"], "Focal onset seizures in adults", d, d, True,
             None),
        ])  # fmt: skip
        con.executemany("insert into int_pubmed__records values (?, ?, ?)", [
            ("1", ["D010300"], []),  # Parkinson Disease
            ("2", [], []),
            ("3", ["D020529"], []),  # Multiple Sclerosis, Relapsing-Remitting
        ])  # fmt: skip
    found = studies.disease_studies(path, ("study_id", "title", "pmid", "doi", "pmcid",
                                           "sources"), abstract=lambda *a, **k: None)  # fmt: skip
    assert [(s["study_id"], s["basis"]) for s in found["parkinson"]] == [
        ("s1", "mesh"), ("s2", "text")]  # fmt: skip
    assert [s["study_id"] for s in found["multiple-sclerosis"]] == ["s3"]
    assert [s["study_id"] for s in found["epilepsy"]] == ["s5"]  # a measured extra term
    assert studies.counts(found)["parkinson"] == {"studies": 2, "mesh": 1, "text": 1}
