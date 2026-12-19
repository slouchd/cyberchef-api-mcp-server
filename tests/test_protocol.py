#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Exercise the server through the MCP protocol with an in-process client, without a live CyberChef API"""

import base64
import json
from importlib.metadata import version

import anyio
import httpx
import pytest
from mcp import Client

from cyberchef_api_mcp_server import server

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def cyberchef(monkeypatch):
    """
    Replace the CyberChef API with a fake whose behaviour each test sets via `cyberchef.handler`, for every test so
    none reach a real API.

    The handler takes (endpoint, payload) and returns (status_code, body) or raises an httpx exception, it may be async.
    Every request apart from health checks is recorded in `cyberchef.requests`.
    """
    class FakeCyberChef:
        def __init__(self):
            self.requests = []
            self.handler = lambda endpoint, payload: (200, {"value": "", "type": "string"})
            self.healthy = True

        async def handle(self, request: httpx.Request) -> httpx.Response:
            endpoint = request.url.path.removeprefix("/")
            if endpoint == "health":
                if not self.healthy:
                    raise httpx.ConnectError("Connection refused")
                return httpx.Response(200, json={"message": "OK"})

            payload = json.loads(request.content)
            self.requests.append((endpoint, payload))
            outcome = self.handler(endpoint, payload)
            status_code, body = await outcome if hasattr(outcome, "__await__") else outcome
            return httpx.Response(status_code, text=body if isinstance(body, str) else json.dumps(body))

    fake = FakeCyberChef()
    monkeypatch.setenv("CYBERCHEF_API_URL", "http://cyberchef.test")
    monkeypatch.setattr(server, "create_http_client", lambda settings: httpx.AsyncClient(
        base_url=settings.api_url, transport=httpx.MockTransport(fake.handle)
    ))
    return fake


async def call(tool: str, arguments: dict):
    async with Client(server.mcp) as client:
        return await client.call_tool(tool, arguments)


def result_json(result) -> dict | list:
    if len(result.content) == 1:
        return json.loads(result.content[0].text)
    return [json.loads(block.text) for block in result.content]


async def test_reports_the_package_version():
    async with Client(server.mcp) as client:
        assert client.server_info.version == version("cyberchef-api-mcp-server")


async def test_lists_tools_and_resources():
    async with Client(server.mcp) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        resources = [str(resource.uri) for resource in (await client.list_resources()).resources]
        templates = [template.uri_template for template in (await client.list_resource_templates()).resource_templates]

    assert tools == {
        "search_operations", "get_operation_details", "bake_recipe", "batch_bake_recipe", "perform_magic_operation"
    }
    assert resources == ["data://cyberchef-operations-categories"]
    assert templates == ["data://cyberchef-operations-by-category/{category}"]


async def test_bake_recipe_returns_value(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (200, {"value": "test", "type": "string"})

    result = await call("bake_recipe", {"input_data": "dGVzdA==", "recipe": [{"op": "From Base64"}]})

    assert not result.is_error
    assert result_json(result) == {"value": "test", "type": "string"}
    assert cyberchef.requests == [("bake", {"input": "dGVzdA==", "recipe": [{"op": "From Base64", "args": None}]})]


async def test_cyberchef_error_message_reaches_the_model_with_suggestions(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (400, "Couldn't find an operation with name 'From Hexx'.")

    result = await call("bake_recipe", {"input_data": "abc", "recipe": [{"op": "From Hexx"}]})

    assert result.is_error
    assert "Couldn't find an operation with name 'From Hexx'." in result.content[0].text
    assert "did you mean 'From Hex'" in result.content[0].text


async def test_operations_missing_from_the_snapshot_are_still_sent(cyberchef):
    # The API may run a newer CyberChef than the snapshot
    await call("bake_recipe", {"input_data": "abc", "recipe": [{"op": "Brand New Operation", "args": {"Level": 3}}]})

    assert cyberchef.requests == [
        ("bake", {"input": "abc", "recipe": [{"op": "Brand New Operation", "args": {"Level": 3}}]})
    ]


async def test_recipe_uses_canonical_names_and_exact_argument_names(cyberchef):
    await call("bake_recipe", {"input_data": "abc", "recipe": [{"op": "to hex", "args": {"delimiter": "Colon"}}]})

    assert cyberchef.requests == [
        ("bake", {"input": "abc", "recipe": [{"op": "To Hex", "args": {"Delimiter": "Colon"}}]})
    ]


async def test_recipe_uses_the_name_the_api_knows_an_operation_by(cyberchef):
    await call("bake_recipe", {"input_data": " ", "recipe": [{"op": "Pseudo-Random Prime Generator"}]})

    assert cyberchef.requests[0][1]["recipe"] == [{"op": "GeneratePrime", "args": None}]


@pytest.mark.parametrize("operation, reason", [
    ("Fork", "leaves it out"),
    ("Argon2", "crashes"),
    ("PEM to JWK", "runs 'JWK to PEM'"),
])
async def test_unsupported_operations_are_rejected_without_calling_the_api(cyberchef, operation, reason):
    result = await call("bake_recipe", {"input_data": "a", "recipe": [{"op": operation}]})

    assert result.is_error
    assert reason in result.content[0].text
    assert cyberchef.requests == []


async def test_invalid_arguments_are_rejected_without_calling_the_api(cyberchef):
    result = await call(
        "bake_recipe", {"input_data": "a", "recipe": [{"op": "AES Encrypt", "args": {"Key": "secret"}}]}
    )

    assert result.is_error
    assert "needs its format" in result.content[0].text
    assert cyberchef.requests == []


async def test_server_error_suggests_unsuitable_input(cyberchef):
    cyberchef.handler = lambda endpoint, payload: (500, "Internal Server Error")

    result = await call("bake_recipe", {"input_data": "not gzip", "recipe": [{"op": "Gunzip"}]})

    assert result.is_error
    assert "input is not in the form an operation expects" in result.content[0].text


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


async def test_server_starts_when_the_api_is_unreachable(cyberchef):
    cyberchef.healthy = False

    async with Client(server.mcp) as client:
        tools = (await client.list_tools()).tools

    assert tools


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


async def test_magic_returns_a_summary(cyberchef):
    result = {
        "recipe": [{"op": "From Base64", "args": []}], "data": "flag{test}", "isUTF8": True, "entropy": 3.0,
        "useful": True, "languageScores": [{"lang": "en", "score": 1.0, "probability": 0}] * 40, "matchingOps": [],
    }
    cyberchef.handler = lambda endpoint, payload: (200, {"value": [result] * 8, "type": 6})

    output = result_json(await call("perform_magic_operation", {"input_data": "ZmxhZ3t0ZXN0fQ==", "max_results": 2}))

    assert output["total_results"] == 8
    assert [summary["data"] for summary in output["results"]] == ["flag{test}", "flag{test}"]
    assert "languageScores" not in output["results"][0]


async def test_long_output_is_truncated(cyberchef, monkeypatch):
    monkeypatch.setenv("CYBERCHEF_MAX_OUTPUT_CHARS", "10")
    cyberchef.handler = lambda endpoint, payload: (200, {"value": "abcdefghijklmnop", "type": "string"})

    output = result_json(await call("bake_recipe", {"input_data": "a", "recipe": [{"op": "To Hex"}]}))

    assert output["value"] == "abcdefghij"
    assert output["truncated"] is True


async def test_batch_bakes_each_item_and_reports_failures_individually(cyberchef):
    def handler(endpoint, payload):
        if payload["input"] == "zz":
            return 400, "Invalid Base64 input length"
        return 200, {"value": "test", "type": "string"}
    cyberchef.handler = handler

    result = await call(
        "batch_bake_recipe", {"batch_input_data": ["dGVzdA==", "zz"], "recipe": [{"op": "From Base64"}]}
    )

    assert not result.is_error
    assert result_json(result) == [
        {"success": True, "value": "test", "type": "string"},
        {"success": False, "error": "CyberChef API error (HTTP 400): Invalid Base64 input length"},
    ]
    # The API's /batch/bake endpoint is broken upstream and can crash the CyberChef server
    assert [endpoint for endpoint, _ in cyberchef.requests] == ["bake", "bake"]


async def test_batch_with_invalid_recipe_fails_as_a_whole(cyberchef):
    result = await call("batch_bake_recipe", {"batch_input_data": ["a", "b"], "recipe": [{"op": "Fork"}]})

    assert result.is_error
    assert cyberchef.requests == []


async def test_batch_runs_items_concurrently_up_to_the_limit_and_keeps_their_order(cyberchef, monkeypatch):
    monkeypatch.setenv("CYBERCHEF_BATCH_CONCURRENCY", "2")
    in_flight, most_in_flight = 0, 0

    async def handler(endpoint, payload):
        nonlocal in_flight, most_in_flight
        in_flight += 1
        most_in_flight = max(most_in_flight, in_flight)
        # Later items finish first, so the results only line up if their order is kept
        await anyio.sleep(0.05 / int(payload["input"]))
        in_flight -= 1
        return 200, {"value": payload["input"], "type": "string"}
    cyberchef.handler = handler

    inputs = [str(n) for n in range(1, 7)]
    result = await call("batch_bake_recipe", {"batch_input_data": inputs, "recipe": [{"op": "To Hex"}]})

    assert [item["value"] for item in result_json(result)] == inputs
    assert most_in_flight == 2


async def test_batch_rejects_an_empty_batch(cyberchef):
    result = await call("batch_bake_recipe", {"batch_input_data": [], "recipe": [{"op": "To Hex"}]})

    assert result.is_error
    assert cyberchef.requests == []


async def test_search_operations():
    result = result_json(await call("search_operations", {"query": "base64"}))

    assert result["operations"][0]["name"] in ("From Base64", "To Base64")


async def test_search_operations_without_filters_lists_categories():
    result = result_json(await call("search_operations", {}))

    assert result["categories"]["Hashing"] > 0


async def test_search_operations_unknown_category():
    result = await call("search_operations", {"category": "Not A Category"})

    assert result.is_error
    assert "Data format" in result.content[0].text


async def test_get_operation_details():
    result = result_json(await call("get_operation_details", {"names": ["aes decrypt", "From Hexx", "Fork"]}))

    assert [op["name"] for op in result["operations"]] == ["AES Decrypt"]
    assert result["not_found"][0]["name"] == "From Hexx"
    assert result["not_found"][0]["did_you_mean"][0] == "From Hex"
    assert "leaves it out" in result["not_found"][1]["reason"]


async def test_operations_by_category_resource_accepts_encoded_category():
    async with Client(server.mcp) as client:
        result = await client.read_resource("data://cyberchef-operations-by-category/Encryption%20%2F%20Encoding")

    assert "AES Encrypt" in json.loads(result.contents[0].text)


async def test_categories_resource():
    async with Client(server.mcp) as client:
        result = await client.read_resource("data://cyberchef-operations-categories")

    assert "Data format" in json.loads(result.contents[0].text)
