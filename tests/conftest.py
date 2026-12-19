#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import json

import pytest
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from cyberchef_api_mcp_server import server


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def run_tool():
    """
    Call a tool through the MCP protocol with an in-process client, returning its parsed JSON result

    A list result arrives as one content block per item. A tool error is raised as a ToolError with its message.
    """
    async def run(tool: str, arguments: dict) -> dict | list:
        async with Client(server.mcp) as client:
            result = await client.call_tool(tool, arguments)
        if result.is_error:
            raise ToolError(result.content[0].text)
        if len(result.content) == 1:
            return json.loads(result.content[0].text)
        return [json.loads(block.text) for block in result.content]
    return run
