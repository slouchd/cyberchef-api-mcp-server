#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import httpx
import pytest

from cyberchef_api_mcp_server import server
from cyberchef_api_mcp_server.config import Settings


@pytest.mark.anyio
@pytest.mark.parametrize("api_url, expected", [
    ("http://127.0.0.1:3000", "http://127.0.0.1:3000/bake"),
    ("http://127.0.0.1:3000/", "http://127.0.0.1:3000/bake"),
    # CyberChef-server behind a reverse proxy path
    ("https://tools.example/cyberchef/", "https://tools.example/cyberchef/bake"),
])
async def test_api_requests_join_the_base_url(monkeypatch, api_url, expected):
    monkeypatch.setenv("CYBERCHEF_API_URL", api_url)
    requested = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(200, json={"ok": True})

    settings = Settings.from_env()
    async with httpx.AsyncClient(base_url=settings.api_url, transport=httpx.MockTransport(handler)) as client:
        response = await server.CyberChefAPI(settings=settings, client=client).post("bake", {"input": "flag"})

    assert response == {"ok": True}
    assert requested == [expected]


@pytest.mark.anyio
async def test_http_client_uses_the_configured_url_and_timeout():
    async with server.create_http_client(Settings(api_url="http://cyberchef.test/api", timeout=42.0)) as client:
        assert client.timeout == httpx.Timeout(42.0)
        assert str(client.base_url) == "http://cyberchef.test/api/"


def test_main_runs_stdio_by_default(monkeypatch):
    runs = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: runs.append(kwargs))

    server.main([])

    assert runs == [{"transport": "stdio"}]


def test_main_runs_streamable_http(monkeypatch):
    runs = []
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: runs.append(kwargs))

    server.main(["--transport", "streamable-http", "--host", "0.0.0.0", "--port", "9000"])

    assert runs == [{"transport": "streamable-http", "host": "0.0.0.0", "port": 9000}]


def test_main_reports_invalid_settings_before_starting(monkeypatch, capsys):
    monkeypatch.setenv("CYBERCHEF_API_TIMEOUT", "soon")
    monkeypatch.setattr(server.mcp, "run", lambda **kwargs: pytest.fail("the server should not start"))

    with pytest.raises(SystemExit):
        server.main([])

    assert "CYBERCHEF_API_TIMEOUT must be a number" in capsys.readouterr().err
