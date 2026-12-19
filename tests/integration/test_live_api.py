#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Run the tools against a live CyberChef API, see cyberchef-server.Dockerfile for a pinned server to test against.

    uv run pytest -m integration
"""

import json
import os

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from cyberchef_api_mcp_server import server
from cyberchef_api_mcp_server.server import (
    bake_recipe, batch_bake_recipe, perform_magic_operation, CyberChefRecipeOperation
)

pytestmark = pytest.mark.integration

CYBERCHEF_API_URL = os.getenv("CYBERCHEF_API_URL", "http://localhost:3000")


@pytest.fixture(scope="module", autouse=True)
def live_api():
    """Point the server at the live API, failing early with a clear message when it is not running"""
    try:
        httpx.get(f"{CYBERCHEF_API_URL.rstrip('/')}/health", timeout=5).raise_for_status()
    except httpx.HTTPError as http_exc:
        pytest.fail(
            f"No CyberChef API at {CYBERCHEF_API_URL} ({http_exc}), see tests/integration/cyberchef-server.Dockerfile"
        )

    original_url = server.cyberchef_api_url
    server.cyberchef_api_url = CYBERCHEF_API_URL
    yield
    server.cyberchef_api_url = original_url


def test_bake_recipe():
    test_input = "64 47 56 7a 64 41 3d 3d"
    test_recipe = [
        CyberChefRecipeOperation(op="From Hex", args=["Auto"]),
        CyberChefRecipeOperation(op="From Base64")
    ]
    recipe_response = bake_recipe(input_data=test_input, recipe=test_recipe)

    assert recipe_response["value"] == "test"


def test_bake_recipe_unknown_operation_reports_cyberchef_error():
    with pytest.raises(ToolError, match="Couldn't find an operation with name 'From Hexx'"):
        bake_recipe(input_data="abc", recipe=[CyberChefRecipeOperation(op="From Hexx")])


def test_bake_recipe_binary_output_round_trips():
    compressed = bake_recipe(input_data="hello", recipe=[CyberChefRecipeOperation(op="Gzip")])
    assert compressed["encoding"] == "base64"

    decompressed = bake_recipe(
        input_data=compressed["value"],
        recipe=[CyberChefRecipeOperation(op="From Base64"), CyberChefRecipeOperation(op="Gunzip")]
    )
    assert decompressed["value"] == "hello"


def test_batch_bake_recipe():
    test_input = [
        "64 47 56 7a 64 41 3d 3d",
        "64 47 56 7a 64 44 49 3d"
    ]
    test_recipe = [
        CyberChefRecipeOperation(op="From Hex", args=["Auto"]),
        CyberChefRecipeOperation(op="From Base64")
    ]
    recipe_response = batch_bake_recipe(batch_input_data=test_input, recipe=test_recipe)
    recipe_response_parse = [value.get("value") for value in recipe_response]

    assert recipe_response_parse == ["test", "test2"]


def test_batch_bake_recipe_failing_item_does_not_take_down_the_api():
    strict_base64 = CyberChefRecipeOperation(op="From Base64", args=["A-Za-z0-9+/=", True, True])
    recipe_response = batch_bake_recipe(batch_input_data=["dGVzdA==", "abcde"], recipe=[strict_base64])

    assert [result["success"] for result in recipe_response] == [True, False]
    httpx.get(f"{CYBERCHEF_API_URL.rstrip('/')}/health", timeout=5).raise_for_status()


def test_perform_magic_operation():
    test_input = "64 47 56 7a 64 41 3d 3d"
    recipe_response = perform_magic_operation(input_data=test_input)

    assert "test" in [result["data"] for result in recipe_response["results"]]


def test_perform_magic_operation_honours_crib():
    flag = "ZmxhZ3t0ZXN0fQ=="

    assert perform_magic_operation(input_data=flag, crib_str="flag")["results"]
    assert perform_magic_operation(input_data=flag, crib_str="no such plaintext")["results"] == []


def test_perform_magic_operation_intensive_response_is_compact():
    # The raw API response for this is around 480 KB, mostly per language scores
    recipe_response = perform_magic_operation(input_data="U2FsdGVkX1" * 5, intensive_mode=True)

    assert recipe_response["total_results"] > 5
    assert len(json.dumps(recipe_response)) < 10_000


def test_html_output_is_returned_as_text():
    recipe_response = bake_recipe(
        input_data="45 00 00 34 00 00 40 00 40 06 00 00 c0 a8 00 01 c0 a8 00 02",
        recipe=[CyberChefRecipeOperation(op="Parse IPv4 header")]
    )

    assert recipe_response["type"] == "text"
    assert "<" not in recipe_response["value"]
    assert "Version | 4" in recipe_response["value"]


def test_named_toggle_string_args_round_trip():
    # The recipe from issue #1, which failed when the model had to guess argument positions and formats. The issue's
    # IV is 8 bytes, which CyberChef rejects with a bare 500, so this uses a 16 byte one
    key = {"option": "UTF8", "string": "1234567890000000"}
    iv = {"option": "Hex", "string": "12345678900000000000000000000000"}
    encrypted = bake_recipe(input_data="- . ... -", recipe=[
        CyberChefRecipeOperation(op="From Morse Code"),
        CyberChefRecipeOperation(op="AES Encrypt", args={"key": key, "iv": iv, "mode": "CBC", "output": "Hex"}),
    ])

    decrypted = bake_recipe(input_data=encrypted["value"], recipe=[
        CyberChefRecipeOperation(op="AES Decrypt", args={"key": key, "iv": iv, "mode": "CBC", "input": "Hex"}),
    ])

    assert decrypted["value"] == "TEST"


def test_operation_whose_api_name_differs_runs_by_its_shown_name():
    result = bake_recipe(input_data=" ", recipe=[CyberChefRecipeOperation(op="Pseudo-Random Prime Generator")])

    assert int(result["value"]) > 1


def test_shadowed_operation_is_refused_rather_than_running_the_wrong_one():
    with pytest.raises(ToolError, match="runs 'JWK to PEM'"):
        bake_recipe(input_data="-----BEGIN PUBLIC KEY-----", recipe=[CyberChefRecipeOperation(op="PEM to JWK")])
