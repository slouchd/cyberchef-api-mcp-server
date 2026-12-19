#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Exercise the server through the MCP protocol with an in-process client, without a live CyberChef API"""

import json

import httpx
import pytest
from mcp import Client

from cyberchef_api_mcp_server import cyberchefoperations, server

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


def fake_cyberchef(monkeypatch, status_code: int, body):
    """Replace httpx.post so the CyberChef API answers with the given status code and body"""
    content = body if isinstance(body, str) else json.dumps(body)

    def fake_post(url, **kwargs):
        return httpx.Response(status_code, text=content, request=httpx.Request("POST", url))

    monkeypatch.setattr(server.httpx, "post", fake_post)


async def test_lists_tools_and_resources():
    async with Client(server.mcp) as client:
        tools = {tool.name for tool in (await client.list_tools()).tools}
        resources = [str(resource.uri) for resource in (await client.list_resources()).resources]
        templates = [template.uri_template for template in (await client.list_resource_templates()).resource_templates]

    assert tools == {"bake_recipe", "batch_bake_recipe", "perform_magic_operation"}
    assert resources == ["data://cyberchef-operations-categories"]
    assert templates == ["data://cyberchef-operations-by-category/{category}"]


async def test_bake_recipe_returns_value(monkeypatch):
    fake_cyberchef(monkeypatch, 200, {"value": "test", "type": "string"})

    async with Client(server.mcp) as client:
        result = await client.call_tool("bake_recipe", {"input_data": "dGVzdA==", "recipe": [{"op": "From Base64"}]})

    assert not result.is_error
    assert json.loads(result.content[0].text) == {"value": "test", "type": "string"}


async def test_cyberchef_error_message_reaches_the_model(monkeypatch):
    fake_cyberchef(monkeypatch, 400, "Couldn't find an operation with name 'From Hexx'.")

    async with Client(server.mcp) as client:
        result = await client.call_tool("bake_recipe", {"input_data": "abc", "recipe": [{"op": "From Hexx"}]})

    assert result.is_error
    assert "Couldn't find an operation with name 'From Hexx'." in result.content[0].text


async def test_batch_bake_recipe_returns_list(monkeypatch):
    fake_cyberchef(monkeypatch, 200, [
        {"success": True, "value": "test", "type": "string"},
        {"success": False, "error": "Invalid Base64 input"},
    ])

    async with Client(server.mcp) as client:
        result = await client.call_tool(
            "batch_bake_recipe",
            {"batch_input_data": ["dGVzdA==", "zz"], "recipe": [{"op": "From Base64"}]},
        )

    assert not result.is_error
    assert [json.loads(block.text) for block in result.content] == [
        {"success": True, "value": "test", "type": "string"},
        {"success": False, "error": "Invalid Base64 input"},
    ]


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
