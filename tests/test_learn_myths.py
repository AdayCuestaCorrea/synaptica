"""Neuro Learn's neuromyth sources (v269): each Wikipedia section pinned to its revision,
fetched once and kept; nothing drafted. No network."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

from synaptica.http import Throttle, make_client
from synaptica.learn import myths


def test_sections_are_pinned_fetched_once_and_kept(tmp_path: Path) -> None:
    asked: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        params = request.url.params
        if params["prop"] == "sections":
            heads = [p.heading for p in myths.PINNED if p.revid == int(params["oldid"])]
            return httpx.Response(200, json={"parse": {"sections": [
                {"index": str(n + 1), "line": h} for n, h in enumerate(heads)]}})  # fmt: skip
        return httpx.Response(200, json={"parse": {"text": f"<p>Section {params['section']}.</p>"}})

    path = tmp_path / "myth_sources.json"
    throttle = Throttle(1000, clock=lambda: 0.0, sleep=lambda _s: None)
    with make_client(httpx.MockTransport(handler)) as client:
        fetched, failed = myths.update(client, path=path, throttle=throttle)
        assert (fetched, failed) == (len(myths.PINNED), [])
        n = len(asked)
        assert myths.update(client, path=path, throttle=throttle) == (0, [])
    assert len(asked) == n  # stored at its revision: never asked again
    body = json.loads(path.read_text())
    ten = body["sections"]["es-ten-percent"]
    assert ten["lang"] == "es" and ten["revid"] == 170822928 and ten["text"].startswith("Section")
    assert ten["url"] == "https://es.wikipedia.org/w/index.php?oldid=170822928"
    assert "CC BY-SA 4.0" in body["licence"]
    assert {r.url.host for r in asked} == {"es.wikipedia.org", "en.wikipedia.org"}


def test_a_heading_missing_from_its_revision_fails_loudly(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"parse": {"sections": []}})

    with make_client(httpx.MockTransport(handler)) as client:
        fetched, failed = myths.update(client, path=tmp_path / "m.json",
                                       throttle=Throttle(1000, clock=lambda: 0.0,
                                                         sleep=lambda _s: None))  # fmt: skip
    assert fetched == 0 and len(failed) == len(myths.PINNED)
