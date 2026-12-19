#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from cyberchef_api_mcp_server import server


def test_create_api_request_normalises_base_url(monkeypatch):
    captured = {}

    class DummyResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"ok": True}

    def fake_post(url, **kwargs):
        captured["url"] = url
        return DummyResponse()

    monkeypatch.setattr(server, "cyberchef_api_url", "http://127.0.0.1:3000")
    monkeypatch.setattr(server.httpx, "post", fake_post)

    response = server.create_api_request(endpoint="bake", request_data={"input": "flag", "recipe": []})

    assert response == {"ok": True}
    assert captured["url"] == "http://127.0.0.1:3000/bake"
