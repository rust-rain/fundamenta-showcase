from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from fundamenta.api.app import create_app
from fundamenta.pipeline import Screener, Universe
from fundamenta.storage.repository import Repository


@pytest.fixture(autouse=True)
def block_network(monkeypatch, tmp_path):
    def blocked(*args, **kwargs):
        pytest.fail("Tests must inject providers and stay offline")

    monkeypatch.setattr("socket.socket.connect", blocked)
    monkeypatch.setattr("socket.socket.connect_ex", blocked)
    monkeypatch.setenv("FUNDAMENTA_DATA_DIR", str(tmp_path / "default-runtime"))


@pytest.fixture
def fixtures_dir():
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def engine(tmp_path):
    providers = {name: Mock(side_effect=AssertionError("unexpected provider call"))
                 for name in ("company_fetch", "issuer_fetch", "partial_fetch", "fx_fetch")}
    instance = Screener(Repository(tmp_path / "runtime"), Universe((), ("NVDA",), {}),
                       pause=lambda _: None, **providers)
    yield instance
    instance.close()


@pytest.fixture
def client(engine):
    app = create_app(engine, allowed_hosts=("testserver", "localhost"))
    with TestClient(app) as local:
        yield local
