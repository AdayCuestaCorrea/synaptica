"""Europe PMC with the S1 fixture behind ``httpx.MockTransport`` (no network)."""

import datetime as dt
import json
from urllib.parse import parse_qs

import httpx

from synaptica.config import project_root
from synaptica.http import Throttle, make_client
from synaptica.ingest import europepmc

FIXTURE = project_root() / "tests" / "fixtures" / "europepmc" / "search_core.json"
DAY = dt.date(2026, 11, 9)
NO_WAIT = Throttle(1000, sleep=lambda _: None)


class FakeEuropePmc:
    """First page: the S1 fixture (10 records); then an empty page. Full text: a tiny XML
    for PMC13730387, 404 for anything else."""

    def __init__(self):
        self.calls = []

    def __call__(self, request):
        self.calls.append(request)
        if request.url.path.endswith("/fullTextXML"):
            if "PMC13730387" in request.url.path:
                return httpx.Response(200, text="<article>body</article>")
            return httpx.Response(404, text="not found")
        params = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        body = json.loads(FIXTURE.read_text(encoding="utf-8"))
        if params["cursorMark"] != "*":
            body["resultList"]["result"] = []
        return httpx.Response(200, json=body)


def run(tmp_path, fake, today=DAY):
    with make_client(transport=httpx.MockTransport(fake)) as client:
        return europepmc.ingest(client, today=today, raw_root=tmp_path, throttle=NO_WAIT)


def test_open_access_records_indexed_in_the_window_are_trimmed_and_stored(tmp_path):
    fake = FakeEuropePmc()
    result = run(tmp_path, fake)
    assert (result.found, result.new_versions) == (10, 10)
    params = parse_qs(fake.calls[0].url.query.decode())
    assert params["query"][0].endswith("OPEN_ACCESS:y AND FIRST_IDATE:[2026-11-06 TO 2026-11-09]")
    assert params["resultType"] == ["core"] and "@" in params["email"][0]
    assert len(fake.calls) == 1  # a short page is the last one; no full text requested

    record = europepmc.store(tmp_path).read_day(DAY)["MED:42976197"]
    assert record["doi"] == "10.1371/journal.pone.0362090"
    assert record["pmcid"] == "PMC13730387" and record["license"] == "cc by"
    assert record["is_open_access"] and record["first_indexed"] == "2026-11-04"
    assert record["journal"] == "PloS one" and "Cerebral Cortex" in record["mesh"]
    assert record["authors"][0] == "Lachinova DA"


def test_full_pages_follow_the_cursor(tmp_path, monkeypatch):
    monkeypatch.setattr(europepmc, "PAGE", 10)
    fake = FakeEuropePmc()
    run(tmp_path, fake)
    cursors = [parse_qs(c.url.query.decode())["cursorMark"][0] for c in fake.calls]
    assert cursors == ["*", "AoIIQD1OJSg1Njg0NDcyMg=="]


def test_reruns_write_nothing(tmp_path):
    run(tmp_path, FakeEuropePmc())
    before = europepmc.store(tmp_path).path(DAY).read_bytes()
    assert run(tmp_path, FakeEuropePmc()).new_versions == 0
    assert europepmc.store(tmp_path).path(DAY).read_bytes() == before
    next_day = DAY + dt.timedelta(days=1)
    assert run(tmp_path, FakeEuropePmc(), today=next_day).new_versions == 0


def test_publisher_text_never_reaches_the_store(tmp_path):
    run(tmp_path, FakeEuropePmc())
    text = europepmc.store(tmp_path).path(DAY).read_text(encoding="utf-8")
    assert "abstract" not in text.lower() and "REDACTED" not in text and "affiliation" not in text


def test_full_text_on_demand_goes_to_the_cache_once(tmp_path):
    fake = FakeEuropePmc()
    with make_client(transport=httpx.MockTransport(fake)) as client:
        xml = europepmc.fetch_fulltext(client, "PMC13730387", cache_root=tmp_path)
        again = europepmc.fetch_fulltext(client, "PMC13730387", cache_root=tmp_path)
        missing = europepmc.fetch_fulltext(client, "PMC1", cache_root=tmp_path)
    assert xml == again == "<article>body</article>" and missing is None
    assert len(fake.calls) == 2  # the second read came from the cache
    assert europepmc.fulltext_path(tmp_path, "PMC13730387").exists()
    assert not (tmp_path / "raw").exists()


def test_has_new_records(tmp_path):
    body = {"resultList": {"result": [{"source": "MED", "id": "1"}]}}
    handler = httpx.MockTransport(lambda r: httpx.Response(200, json=body))
    with make_client(transport=handler) as client:
        assert europepmc.has_new_records(client, today=DAY, raw_root=tmp_path)
        europepmc.store(tmp_path).save({"MED:1": {"id": "1"}}, DAY)
        assert not europepmc.has_new_records(client, today=DAY, raw_root=tmp_path)


# ---- Methods search (v261) ------------------------------------------------------------

METHODS_HIT = {"source": "MED", "id": "41000001", "pmid": "41000001", "pmcid": "PMC13000001",
               "doi": "10.1/PERF", "title": "Astrocytes after stroke",
               "abstractText": "never stored"}  # fmt: skip


class FakeMethods:
    """One article for any methods query, or a 503 when ``down``."""

    def __init__(self, down=False):
        self.queries, self.down = [], down

    def __call__(self, request):
        params = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        self.queries.append(params)
        if self.down:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json={"hitCount": 1, "resultList": {"result": [METHODS_HIT]}})


def run_methods(tmp_path, fake, today=dt.date(2026, 12, 2)):
    with make_client(transport=httpx.MockTransport(fake)) as client:
        return europepmc.ingest_methods(
            client,
            {"perfusion": ["transcardially perfused", "perfusion fixation"]},
            today=today,
            raw_root=tmp_path,
            throttle=NO_WAIT,
        )


def test_methods_search_backfills_then_keeps_only_identifiers(tmp_path):
    fake = FakeMethods()
    assert run_methods(tmp_path, fake) == {"perfusion": 1}
    q = fake.queries[0]["query"]
    assert q == (
        '(METHODS:"transcardially perfused" OR METHODS:"perfusion fixation") '
        "AND OPEN_ACCESS:y AND FIRST_IDATE:[2026-11-13 TO 2026-12-02]"
    )  # backfill
    assert fake.queries[0]["resultType"] == "lite"
    assert europepmc.load_methods(tmp_path, "perfusion") == [
        {"source": "MED", "id": "41000001", "pmid": "41000001", "pmcid": "PMC13000001",
         "doi": "10.1/perf"}]  # fmt: skip
    text = europepmc.methods_path(tmp_path, "perfusion").read_text()
    assert "never stored" not in text and "Astrocytes" not in text
    # Next day: only the recent window, and the article is not stored twice.
    assert run_methods(tmp_path, fake, today=dt.date(2026, 12, 3)) == {"perfusion": 1}
    assert "FIRST_IDATE:[2026-11-28 TO 2026-12-03]" in fake.queries[1]["query"]


def test_a_failed_methods_query_never_fails_the_ingest_nor_loses_the_file(tmp_path, monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _: None)  # the retry's backoff
    run_methods(tmp_path, FakeMethods())
    before = europepmc.methods_path(tmp_path, "perfusion").read_text()
    down = FakeMethods(down=True)
    assert run_methods(tmp_path, down) == {"perfusion": None}
    assert len(down.queries) == 1 + europepmc.METHODS_RETRIES
    assert europepmc.methods_path(tmp_path, "perfusion").read_text() == before
