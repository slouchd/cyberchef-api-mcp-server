#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Exercise the server through the MCP protocol with an in-process client, without a live CyberChef API"""

import base64
import json

import httpx
import pytest
from mcp import Client
from mcp.shared.exceptions import MCPError

from cyberchef_api_mcp_server import cyberchefoperations, server

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def cyberchef(monkeypatch):
    """
    Replace the CyberChef API with a fake whose behaviour each test sets via `cyberchef.handler`.

    The handler takes (endpoint, payload) and returns (status_code, body) or raises an httpx exception.
    Every request is recorded in `cyberchef.requests`.
    """
    class FakeCyberChef:
        def __init__(self):
            self.requests = []
            self.handler = lambda endpoint, payload: (200, {"value": "", "type": "string"})

        def post(self, url, **kwargs):
            endpoint = url.removeprefix(server.cyberchef_api_url.rstrip("/") + "/")
            payload = kwargs["json"]
            self.requests.append((endpoint, payload))
            status_code, body = self.handler(endpoint, payload)
            content = body if isinstance(body, str) else json.dumps(body)
            return httpx.Response(status_code, text=content, request=httpx.Request("POST", url))

    fake = FakeCyberChef()
    monkeypatch.setattr(server, "cyberchef_api_url", "http://cyberchef.test")
    monkeypatch.setattr(server.httpx, "post", fake.post)
    return fake


async def call(tool: str, arguments: dict):
    async with Client(server.mcp) as client:
        return await client.call_tool(tool, arguments)


def result_json(result) -> dict | list:
    if len(result.content) == 1:
        return json.loads(result.content[0].text)
    return [json.loads(block.text) for block in result.content]


async def test_lists_tools_and_resources():
    async with Client(server.mcp) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        resources = [str(resource.uri) for resource in (await client.list_resources()).resources]
        templates = [template.uri_template for template in (await client.list_resource_templates()).resource_templates]

    assert tools == {"bake_recipe", "batch_bake_recipe", "perform_magic_operation"}
    assert resources == ["data://cyberchef-operations-categories"]
    assert templates == ["data://cyberchef-operations-by-category/{category}"]


async def test_bake_recipe_returns_value(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (200, {"value": "test", "type": "string"})

    result = await call("bake_recipe", {"input_data": "dGVzdA==", "recipe": [{"op": "From Base64"}]})

    assert not result.is_error
    assert result_json(result) == {"value": "test", "type": "string"}
    assert cyberchef.requests == [("bake", {"input": "dGVzdA==", "recipe": [{"op": "From Base64", "args": None}]})]


async def test_cyberchef_error_message_reaches_the_model(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (400, "Couldn't find an operation with name 'From Hexx'.")

    result = await call("bake_recipe", {"input_data": "abc", "recipe": [{"op": "From Hexx"}]})

    assert result.is_error
    assert "Couldn't find an operation with name 'From Hexx'." in result.content[0].text


async def test_server_error_hints_at_unsupported_operations(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (500, "Internal Server Error")

    result = await call("bake_recipe", {"input_data": "a", "recipe": [{"op": "Fork"}]})

    assert result.is_error
    assert "Fork" in result.content[0].text


async def test_unreachable_api_is_reported_as_tool_error(cyberchef):
    def refuse(endpoint, payload):
        raise httpx.ConnectError("Connection refused")
    cyberchef.handler = refuse

    result = await call("bake_recipe", {"input_data": "a", "recipe": [{"op": "To Hex"}]})

    assert result.is_error
    assert "Could not reach the CyberChef API" in result.content[0].text


async def test_timeout_is_reported_as_tool_error(cyberchef):
    def time_out(endpoint, payload):
        raise httpx.ReadTimeout("timed out")
    cyberchef.handler = time_out

    result = await call("perform_magic_operation", {"input_data": "a", "intensive_mode": True})

    assert result.is_error
    assert "did not respond within" in result.content[0].text


async def test_requests_use_the_configured_timeout(monkeypatch):
    captured = {}

    def fake_post(url, **kwargs):
        captured.update(kwargs)
        return httpx.Response(200, json={"value": "", "type": "string"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(server.httpx, "post", fake_post)
    monkeypatch.setattr(server, "cyberchef_api_timeout", 42.0)

    server.create_api_request(endpoint="bake", request_data={})

    assert captured["timeout"] == 42.0


async def test_utf8_byte_array_is_decoded_to_text(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (200, {"value": list("héllo".encode()), "type": "byteArray"})

    result = await call("bake_recipe", {"input_data": "68 c3 a9 6c 6c 6f", "recipe": [{"op": "From Hex"}]})

    assert result_json(result) == {"value": "héllo", "type": "string"}


async def test_binary_byte_array_is_returned_as_base64(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (200, {"value": [255, 254, 128], "type": "byteArray"})

    result = await call("bake_recipe", {"input_data": "ff fe 80", "recipe": [{"op": "From Hex"}]})

    assert not result.is_error
    output = result_json(result)
    assert base64.b64decode(output["value"]) == b"\xff\xfe\x80"
    assert output["encoding"] == "base64"


async def test_array_buffer_result_is_refetched_as_bytes(cyberchef):
    gzip_bytes = [31, 139, 8, 0]

    def handler(endpoint, payload):
        if payload.get("outputType") == "byteArray":
            return 200, {"value": gzip_bytes, "type": "byteArray"}
        # This is how the API serialises an ArrayBuffer, the bytes are lost
        return 200, {"value": {}, "type": "ArrayBuffer"}
    cyberchef.handler = handler

    result = await call("bake_recipe", {"input_data": "hello", "recipe": [{"op": "Gzip"}]})

    assert base64.b64decode(result_json(result)["value"]) == bytes(gzip_bytes)
    assert [payload.get("outputType") for _, payload in cyberchef.requests] == [None, "byteArray"]


@pytest.mark.parametrize("tool, arguments", [
    ("bake_recipe", {"input_data": "", "recipe": [{"op": "To Hex"}]}),
    ("perform_magic_operation", {"input_data": ""}),
])
async def test_empty_input_is_rejected_without_calling_the_api(cyberchef, tool, arguments):
    result = await call(tool, arguments)

    assert result.is_error
    assert "must not be empty" in result.content[0].text
    assert cyberchef.requests == []


async def test_magic_sends_positional_args(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (200, {"value": [], "type": 6})

    await call("perform_magic_operation", {
        "input_data": "ZmxhZw==", "depth": 4, "intensive_mode": True,
        "extensive_language_support": True, "crib_str": "flag",
    })

    # CyberChef only matches named args against full argument names, so snake_case keys were silently ignored
    assert cyberchef.requests == [("magic", {"input": "ZmxhZw==", "args": [4, True, True, "flag"]})]


async def test_batch_bakes_each_item_and_reports_failures_individually(cyberchef):
    def handler(endpoint, payload):
        if payload["input"] == "zz":
            return 400, "Invalid Base64 input length"
        return 200, {"value": "test", "type": "string"}
    cyberchef.handler = handler

    result = await call("batch_bake_recipe", {"batch_input_data": ["dGVzdA==", "zz"], "recipe": [{"op": "From Base64"}]})

    assert not result.is_error
    assert result_json(result) == [
        {"success": True, "value": "test", "type": "string"},
        {"success": False, "error": "CyberChef API error (HTTP 400): Invalid Base64 input length"},
    ]
    # The API's /batch/bake endpoint is broken upstream and can crash the CyberChef server
    assert [endpoint for endpoint, _ in cyberchef.requests] == ["bake", "bake"]


async def test_batch_rejects_an_empty_batch(cyberchef):
    result = await call("batch_bake_recipe", {"batch_input_data": [], "recipe": [{"op": "To Hex"}]})

    assert result.is_error
    assert cyberchef.requests == []


async def test_operations_by_category_resource_accepts_encoded_category(monkeypatch):
    categories = [
        {"name": "Encryption / Encoding", "ops": ["AES Encrypt", "AES Decrypt"]},
        {"name": "Hashing", "ops": ["MD5"]},
    ]

    def fake_get(url, **kwargs):
        return httpx.Response(200, json=categories, request=httpx.Request("GET", url))

    monkeypatch.setattr(cyberchefoperations.httpx, "get", fake_get)

    async with Client(server.mcp) as client:
        result = await client.read_resource("data://cyberchef-operations-by-category/Encryption%20%2F%20Encoding")

    assert json.loads(result.contents[0].text) == ["AES Encrypt", "AES Decrypt"]


async def test_categories_resource_reports_fetch_failure(monkeypatch):
    def fake_get(url, **kwargs):
        return httpx.Response(503, request=httpx.Request("GET", url))

    monkeypatch.setattr(cyberchefoperations.httpx, "get", fake_get)

    async with Client(server.mcp) as client:
        with pytest.raises(MCPError, match="Could not fetch the CyberChef categories"):
            await client.read_resource("data://cyberchef-operations-categories")
