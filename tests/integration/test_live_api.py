#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Run the tools through the MCP protocol against a live CyberChef API at CYBERCHEF_API_URL (default
http://localhost:3000), see docker/cyberchef-server.Dockerfile for a pinned server to test against.

    uv run pytest -m integration
"""

import json
import os

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

CYBERCHEF_API_URL = os.getenv("CYBERCHEF_API_URL", "http://localhost:3000").rstrip("/")


def check_api_is_up():
    httpx.get(f"{CYBERCHEF_API_URL}/health", timeout=5).raise_for_status()


@pytest.fixture(scope="module", autouse=True)
def live_api():
    """Fail early with a clear message when the live API is not running"""
    try:
        check_api_is_up()
    except httpx.HTTPError as http_exc:
        pytest.fail(
            f"No CyberChef API at {CYBERCHEF_API_URL} ({http_exc}), see docker/cyberchef-server.Dockerfile"
        )


async def test_bake_recipe(run_tool):
    recipe_response = await run_tool("bake_recipe", {
        "input_data": "64 47 56 7a 64 41 3d 3d",
        "recipe": [{"op": "From Hex", "args": ["Auto"]}, {"op": "From Base64"}],
    })

    assert recipe_response["value"] == "test"


async def test_bake_recipe_unknown_operation_reports_cyberchef_error(run_tool):
    with pytest.raises(ToolError, match="Couldn't find an operation with name 'From Hexx'.*did you mean 'From Hex'"):
        await run_tool("bake_recipe", {"input_data": "abc", "recipe": [{"op": "From Hexx"}]})


async def test_bake_recipe_binary_output_round_trips(run_tool):
    compressed = await run_tool("bake_recipe", {"input_data": "hello", "recipe": [{"op": "Gzip"}]})
    assert compressed["encoding"] == "base64"

    decompressed = await run_tool("bake_recipe", {
        "input_data": compressed["value"], "recipe": [{"op": "From Base64"}, {"op": "Gunzip"}]
    })
    assert decompressed["value"] == "hello"


async def test_batch_bake_recipe(run_tool):
    recipe_response = await run_tool("batch_bake_recipe", {
        "batch_input_data": ["64 47 56 7a 64 41 3d 3d", "64 47 56 7a 64 44 49 3d"],
        "recipe": [{"op": "From Hex", "args": ["Auto"]}, {"op": "From Base64"}],
    })

    assert [value.get("value") for value in recipe_response] == ["test", "test2"]


async def test_batch_bake_recipe_failing_item_does_not_take_down_the_api(run_tool):
    recipe_response = await run_tool("batch_bake_recipe", {
        "batch_input_data": ["dGVzdA==", "abcde"],
        "recipe": [{"op": "From Base64", "args": ["A-Za-z0-9+/=", True, True]}],
    })

    assert [result["success"] for result in recipe_response] == [True, False]
    check_api_is_up()


async def test_perform_magic_operation(run_tool):
    recipe_response = await run_tool("perform_magic_operation", {"input_data": "64 47 56 7a 64 41 3d 3d"})

    assert "test" in [result["data"] for result in recipe_response["results"]]


async def test_perform_magic_operation_honours_crib(run_tool):
    flag = "ZmxhZ3t0ZXN0fQ=="

    assert (await run_tool("perform_magic_operation", {"input_data": flag, "crib_str": "flag"}))["results"]
    assert (await run_tool(
        "perform_magic_operation", {"input_data": flag, "crib_str": "no such plaintext"}
    ))["results"] == []


async def test_perform_magic_operation_intensive_response_is_compact(run_tool):
    # The raw API response for this is around 480 KB, mostly per language scores
    recipe_response = await run_tool(
        "perform_magic_operation", {"input_data": "U2FsdGVkX1" * 5, "intensive_mode": True}
    )

    assert recipe_response["total_results"] > 5
    assert len(json.dumps(recipe_response)) < 10_000


async def test_html_output_is_returned_as_text(run_tool):
    recipe_response = await run_tool("bake_recipe", {
        "input_data": "45 00 00 34 00 00 40 00 40 06 00 00 c0 a8 00 01 c0 a8 00 02",
        "recipe": [{"op": "Parse IPv4 header"}],
    })

    assert recipe_response["type"] == "text"
    assert "<" not in recipe_response["value"]
    assert "Version | 4" in recipe_response["value"]


async def test_named_toggle_string_args_round_trip(run_tool):
    # The recipe from issue #1, which failed when the model had to guess argument positions and formats. The issue's
    # IV is 8 bytes, which CyberChef rejects with a bare 500, so this uses a 16 byte one
    key = {"option": "UTF8", "string": "1234567890000000"}
    iv = {"option": "Hex", "string": "12345678900000000000000000000000"}
    encrypted = await run_tool("bake_recipe", {"input_data": "- . ... -", "recipe": [
        {"op": "From Morse Code"},
        {"op": "AES Encrypt", "args": {"key": key, "iv": iv, "mode": "CBC", "output": "Hex"}},
    ]})

    decrypted = await run_tool("bake_recipe", {"input_data": encrypted["value"], "recipe": [
        {"op": "AES Decrypt", "args": {"key": key, "iv": iv, "mode": "CBC", "input": "Hex"}},
    ]})

    assert decrypted["value"] == "TEST"


@pytest.mark.parametrize("args", [{"Size": 256}, {"Size": "256"}, [256]])
async def test_numeric_option_args_give_the_right_digest(run_tool, args):
    # A numeric Size silently ran SHA-256 with SHA-512's 160 rounds, found by the cybersouschef eval
    digest = await run_tool("bake_recipe", {
        "input_data": "cybersouschef eval 2026 - mise en place",
        "recipe": [{"op": "SHA2", "args": args}],
    })

    assert digest["value"] == "7f39cf8b0803359bfb0ffcae48ad43df1016131b7ecbfc7ea39ba83c15b7cd2f"


async def test_operation_whose_api_name_differs_runs_by_its_shown_name(run_tool):
    result = await run_tool("bake_recipe", {"input_data": " ", "recipe": [{"op": "Pseudo-Random Prime Generator"}]})

    assert int(result["value"]) > 1


async def test_shadowed_operation_is_refused_rather_than_running_the_wrong_one(run_tool):
    with pytest.raises(ToolError, match="runs 'JWK to PEM'"):
        await run_tool("bake_recipe", {"input_data": "-----BEGIN PUBLIC KEY-----", "recipe": [{"op": "PEM to JWK"}]})
