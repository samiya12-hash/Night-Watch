import json
import pathlib

import httpx
import pytest

import app.main
from tests.stub_compiler import stub_compile

ROOT = pathlib.Path(__file__).resolve().parent.parent
NIGHT0 = json.loads((ROOT / "spec" / "Night_Watch_Night_0.json").read_text(encoding="utf-8"))


@pytest.fixture
async def client(monkeypatch):
    monkeypatch.setattr(app.main, "compile_ruleset", stub_compile)
    app.main.nights.clear()
    transport = httpx.ASGITransport(app=app.main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=10) as c:
        yield c
    app.main.nights.clear()
