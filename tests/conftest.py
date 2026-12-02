"""Tests never use the network (CLAUDE.md): any internet socket connection fails loudly."""

import socket

import pytest


class NetworkBlockedError(RuntimeError):
    pass


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    real_connect = socket.socket.connect

    def guarded_connect(self, address):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            raise NetworkBlockedError(f"tests must not use the network (tried {address!r})")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)


# Tests that compare her whole queue were written before the pair grade cards (v265); they
# leave them out. tests/test_atlas_equivalence.py checks the cards themselves.
QUEUES_WITHOUT_PAIRS = {"test_glossary_queue", "test_lab", "test_news_labels", "test_classics",
                        "test_region_terms_queue", "test_review_collect"}  # fmt: skip


@pytest.fixture(autouse=True)
def _no_pair_cards(request, monkeypatch):
    if request.module.__name__.rsplit(".", 1)[-1] in QUEUES_WITHOUT_PAIRS:
        monkeypatch.setattr("synaptica.atlas.equivalence.review_items", lambda *a, **k: [])
