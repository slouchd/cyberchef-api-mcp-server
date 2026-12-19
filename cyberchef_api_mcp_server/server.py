#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import anyio
import httpx
import logging
import argparse
from importlib.metadata import version
from dataclasses import dataclass
from typing import Annotated
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from pydantic import BaseModel, Field
from mcp_types import ToolAnnotations
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from cyberchef_api_mcp_server.config import Settings
from cyberchef_api_mcp_server.cyberchefoperations import CyberChefOperations, OperationArgumentError
from cyberchef_api_mcp_server.results import shape_bake_result, summarise_magic_result

log = logging.getLogger(__name__)

EMPTY_INPUT_ERROR = (
    "Input data must not be empty, the CyberChef API rejects empty input. Operations that generate data "
    "(e.g. 'Generate UUID') ignore their input, so pass any placeholder such as a single space."
)

# None of the tools change anything, and a CyberChef API only computes over the data it is given
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

cyberchef_ops = CyberChefOperations()


class CyberChefRecipeOperation(BaseModel):
    """Model for a recipe operation with or without arguments"""
    op: str = Field(description="Operation name, e.g. 'From Base64'. Case and spacing are ignored.")
    args: list | dict | None = Field(
        default=None,
        description=(
            "Optional arguments, any not given keep their defaults. Either by name, e.g. {\"Delimiter\": \"Colon\"}, "
            "or as a list in the operation's argument order. Arguments of type toggleString need a format and a "
            "value, e.g. {\"Key\": {\"option\": \"UTF8\", \"string\": \"secret\"}}."
        )
    )


def create_http_client(settings: Settings) -> httpx.AsyncClient:
    """Create the HTTP client for the CyberChef API, shared by every tool call while the server runs"""
    return httpx.AsyncClient(
        base_url=settings.api_url,
        timeout=settings.timeout,
        headers={"Accept": "application/json", "Content-Type": "application/json"},
    )


@dataclass
class CyberChefAPI:
    """The CyberChef API the tools call, with the settings the server started with"""
    settings: Settings
    client: httpx.AsyncClient

    async def post(self, endpoint: str, request_data: dict) -> dict:
        """
        Send a POST request to one of the CyberChef API endpoints to process request data and retrieve the response

        :param endpoint: API endpoint to retrieve data from
        :param request_data: data to send with the POST request
        :return: dict object of response data
        :raises ToolError: if the request fails, with CyberChef's own error message when it gives one
        """
        api_url = f"{self.settings.api_url}/{endpoint.lstrip('/')}"
        try:
            log.debug(f"Attempting to send POST request to {api_url}")
            response = await self.client.post(endpoint.lstrip("/"), json=request_data)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as status_exc:
            # CyberChef puts the useful explanation (e.g. an unknown operation name) in the response body
            status_code = status_exc.response.status_code
            detail = status_exc.response.text.strip() or status_exc.response.reason_phrase
            if status_code >= 500:
                # CyberChef only reports its own validation errors, anything else is a bare 500
                detail += (
                    ". CyberChef failed without saying why, usually because the input is not in the form an "
                    "operation expects (e.g. Gunzip on data that is not gzip compressed) or an argument value is "
                    "invalid"
                )
            log.error(f"CyberChef API returned HTTP {status_code} for {api_url} - {detail}")
            raise ToolError(f"CyberChef API error (HTTP {status_code}): {detail}") from status_exc
        except httpx.TimeoutException as timeout_exc:
            log.error(f"HTTP POST request to {api_url} timed out after {self.settings.timeout}s - {timeout_exc}")
            raise ToolError(
                f"CyberChef API did not respond within {self.settings.timeout} seconds, "
                f"try a smaller input or less intensive options"
            ) from timeout_exc
        except httpx.RequestError as req_exc:
            log.error(f"Exception raised during HTTP POST request to {api_url} - {req_exc}")
            raise ToolError(f"Could not reach the CyberChef API at {api_url} - {req_exc}") from req_exc

    async def check_health(self) -> bool:
        """Check the CyberChef API is reachable, logging a warning rather than failing when it is not"""
        try:
            response = await self.client.get("health")
            response.raise_for_status()
        except httpx.HTTPError as http_exc:
            log.warning(
                f"The CyberChef API at {self.settings.api_url} is not reachable ({http_exc!r}), "
                f"tools that run recipes will fail until it is. Set CYBERCHEF_API_URL to change where it is."
            )
            return False
        log.info(f"Using the CyberChef API at {self.settings.api_url}")
        return True


@asynccontextmanager
async def lifespan(server: MCPServer) -> AsyncIterator[CyberChefAPI]:
    """Read the settings and open the CyberChef API client for as long as the server runs"""
    settings = Settings.from_env()
    async with create_http_client(settings) as client:
        api = CyberChefAPI(settings=settings, client=client)
        await api.check_health()
        yield api


def cyberchef_api(ctx: Context) -> CyberChefAPI:
    return ctx.request_context.lifespan_context


# Create an MCP server
mcp = MCPServer(
    "CyberChef API MCP Server",
    version=version("cyberchef-api-mcp-server"),
    instructions=(
        "Runs CyberChef operations (encoding, decoding, encryption, hashing, compression, data extraction and more) "
        "through a CyberChef API. To build a recipe, find operations with search_operations, look up their arguments "
        "with get_operation_details, then run it with bake_recipe. When it is unclear how data is encoded, start with "
        "perform_magic_operation; each of its results includes a recipe that bake_recipe accepts."
    ),
    lifespan=lifespan,
)


def prepare_recipe(recipe: list[CyberChefRecipeOperation]) -> list[dict]:
    """
    Check a recipe against the known operations and convert it into the form the CyberChef API accepts

    Operations missing from the snapshot are sent unchanged, they may be newer than it, and CyberChef reports any that
    do not exist.

    :param recipe: operations to 'bake'/execute on the input data
    :return: recipe operations with canonical names and arguments keyed by their exact names
    :raises ToolError: if an operation cannot be run by the API or its arguments do not match it
    """
    prepared = []
    for step in recipe:
        unsupported_reason = cyberchef_ops.unsupported_reason(step.op)
        if unsupported_reason is not None:
            raise ToolError(unsupported_reason)

        name = cyberchef_ops.resolve_operation(step.op)
        if name is None:
            prepared.append(step.model_dump())
            continue

        try:
            prepared.append({"op": cyberchef_ops.api_name(name), "args": cyberchef_ops.prepare_args(name, step.args)})
        except OperationArgumentError as arg_exc:
            raise ToolError(str(arg_exc)) from arg_exc
    return prepared


async def bake(api: CyberChefAPI, input_data: str, recipe: list[dict]) -> dict:
    """
    Bake a prepared recipe through the CyberChef API, returning a JSON friendly result

    :param api: the CyberChef API to bake with
    :param input_data: the data in which to perform the recipe operation(s) on
    :param recipe: operations from prepare_recipe to 'bake'/execute on the input data
    :return: dict with the baked 'value' and its 'type', see shape_bake_result
    """
    if input_data == "":
        raise ToolError(EMPTY_INPUT_ERROR)

    request_data = {"input": input_data, "recipe": recipe}
    try:
        response_data = await api.post(endpoint="bake", request_data=request_data)

        # The API serialises ArrayBuffer results as an empty object, so ask for the bytes instead
        if response_data.get("type") == "ArrayBuffer":
            response_data = await api.post(endpoint="bake", request_data={**request_data, "outputType": "byteArray"})
    except ToolError as tool_exc:
        raise ToolError(f"{tool_exc}{suggest_for_unknown_operations(str(tool_exc), recipe)}") from tool_exc

    return shape_bake_result(response_data, max_chars=api.settings.max_output_chars)


def suggest_for_unknown_operations(error_message: str, recipe: list[dict]) -> str:
    """Suggest close operation names when CyberChef could not find an operation in the recipe"""
    if "Couldn't find an operation" not in error_message:
        return ""

    suggestions = []
    for step in recipe:
        if cyberchef_ops.resolve_operation(step["op"]) is None:
            close_matches = cyberchef_ops.suggest_operations(step["op"])
            if close_matches:
                suggestions.append(f"for '{step['op']}' did you mean {', '.join(repr(op) for op in close_matches)}?")
            else:
                suggestions.append(f"no operation is named like '{step['op']}', use search_operations to find one")
    return (" - " + "; ".join(suggestions)) if suggestions else ""


@mcp.resource("data://cyberchef-operations-categories")
def get_cyberchef_operations_categories() -> list:
    """Get Cyber Chef categories for additional context / selection of the correct operations"""
    return cyberchef_ops.get_all_categories()


@mcp.resource("data://cyberchef-operations-by-category/{category}")
def get_cyberchef_operation_by_category(category: str) -> list:
    """
    Get list of Cyber Chef operations for a selected category

    :param category: cyber chef category to get operations for
    :return:
    """
    return cyberchef_ops.get_operations_by_category(category=category)


@mcp.tool(annotations=READ_ONLY)
def search_operations(
        query: Annotated[str, Field(
            description="Words to look for in operation names and descriptions, e.g. 'base64' or 'xor brute'"
        )] = "",
        category: Annotated[str | None, Field(description="Only include operations in this category")] = None,
        limit: Annotated[int, Field(ge=1, le=100, description="The most operations to return")] = 20
) -> dict:
    """
    Find CyberChef operations by name or description, best matches first. With no query or category, lists the
    categories and how many operations each has. Use get_operation_details to see an operation's arguments.
    """
    if not query and not category:
        return {
            "categories": {name: len(ops) for name, ops in cyberchef_ops.categories.items()},
            "note": "Search with a query, a category or both to list operations",
        }

    if category and not cyberchef_ops.get_operations_by_category(category):
        raise ToolError(f"There is no category '{category}', the categories are {cyberchef_ops.get_all_categories()}")

    return {"operations": cyberchef_ops.search_operations(query=query, category=category, limit=limit)}


@mcp.tool(annotations=READ_ONLY)
def get_operation_details(
        names: Annotated[list[str], Field(
            min_length=1, description="Operation names, e.g. ['AES Decrypt', 'From Hex']. Case and spacing are ignored."
        )]
) -> dict:
    """
    Get what is needed to use CyberChef operations in a recipe: a description, the input and output types, and each
    argument's name, type, default and allowed options, with an example recipe step using the defaults.
    """
    operations = []
    not_found = []
    for name in names:
        details = cyberchef_ops.get_operation_details(name)
        if details is not None:
            operations.append(details)
        elif cyberchef_ops.unsupported_reason(name) is not None:
            not_found.append({"name": name, "reason": cyberchef_ops.unsupported_reason(name)})
        else:
            not_found.append({"name": name, "did_you_mean": cyberchef_ops.suggest_operations(name)})

    result = {"cyberchef_version": cyberchef_ops.cyberchef_version, "operations": operations}
    if not_found:
        result["not_found"] = not_found
    return result


@mcp.tool(annotations=READ_ONLY)
async def bake_recipe(
        input_data: Annotated[str, Field(description="The data to run the recipe on")],
        recipe: Annotated[list[CyberChefRecipeOperation], Field(
            min_length=1, description="Operations to apply to the data, in order"
        )],
        ctx: Context
) -> dict:
    """
    Bake (execute) a CyberChef recipe, a list of operations applied in order, on the input data and return the result.

    Each step is {"op": <operation name>, "args": <optional arguments>}, e.g.
    [{"op": "From Hex", "args": {"Delimiter": "Space"}}, {"op": "AES Decrypt", "args": {"Key": {"option": "UTF8",
    "string": "my secret key 16"}, "IV": {"option": "Hex", "string": "00000000000000000000000000000000"}}}].
    Use get_operation_details to see an operation's arguments.

    Output that is binary rather than text is returned base64 encoded, start a recipe with 'From Base64' to use it.
    Long output is truncated, with a note on how to see the rest.
    """
    return await bake(cyberchef_api(ctx), input_data=input_data, recipe=prepare_recipe(recipe))


@mcp.tool(annotations=READ_ONLY)
async def batch_bake_recipe(
        batch_input_data: Annotated[list[str], Field(min_length=1, description="The pieces of data to run it on")],
        recipe: Annotated[list[CyberChefRecipeOperation], Field(
            min_length=1, description="Operations to apply to each piece of data, in order, as for bake_recipe"
        )],
        ctx: Context
) -> list[dict]:
    """
    Bake (execute) the same CyberChef recipe on several pieces of data. Each result has 'success', and either the
    'value' and 'type' as bake_recipe returns them or the 'error' for that piece of data.
    """
    api = cyberchef_api(ctx)
    prepared_recipe = prepare_recipe(recipe)
    results = [None] * len(batch_input_data)
    limiter = anyio.CapacityLimiter(api.settings.batch_concurrency)

    # Each item is baked on its own, the API's batch endpoint is unreliable and a failing item can crash it
    async def bake_item(position: int, input_data: str):
        async with limiter:
            try:
                results[position] = {"success": True, **await bake(api, input_data=input_data, recipe=prepared_recipe)}
            except ToolError as tool_exc:
                results[position] = {"success": False, "error": str(tool_exc)}

    async with anyio.create_task_group() as task_group:
        for position, input_data in enumerate(batch_input_data):
            task_group.start_soon(bake_item, position, input_data)

    return results


@mcp.tool(annotations=READ_ONLY)
async def perform_magic_operation(
        ctx: Context,
        input_data: Annotated[str, Field(description="The data to analyse")],
        depth: Annotated[int, Field(
            ge=0, le=10,
            description="How many operations deep to try decoding, each level runs every matching operation"
        )] = 3,
        intensive_mode: Annotated[bool, Field(
            description="Also brute force XOR, bit rotations and character encodings on the first 100 bytes, slower"
        )] = False,
        extensive_language_support: Annotated[bool, Field(
            description="Compare against 284 languages rather than about 40 common ones, can match more noise"
        )] = False,
        crib_str: Annotated[str, Field(
            description="Known plaintext string or regex, only results containing it are returned"
        )] = "",
        max_results: Annotated[int, Field(ge=1, le=20, description="The most results to return, best first")] = 5
) -> dict:
    """
    Run CyberChef's Magic operation, which detects how data is encoded and which operations decode it. Use it when the
    encoding is unknown. Each result has the 'recipe' that produced its 'data' (a preview), which can be passed to
    bake_recipe to get the full output, and whether CyberChef judged it 'useful'.
    """
    if input_data == "":
        raise ToolError(EMPTY_INPUT_ERROR)

    request_data = {
        "input": input_data,
        # Positional, in the order the Magic operation declares them, CyberChef only matches named args against the
        # full argument names (e.g. 'Crib (known plaintext string or regex)')
        "args": [depth, intensive_mode, extensive_language_support, crib_str]
    }
    response_data = await cyberchef_api(ctx).post(endpoint="magic", request_data=request_data)
    return summarise_magic_result(response_data, max_results=max_results)


def main(argv: list[str] | None = None):
    """Initialize and run the server"""
    parser = argparse.ArgumentParser(
        prog="cyberchef-api-mcp-server",
        description="MCP server for the CyberChef API. Configure it with the CYBERCHEF_* environment variables, "
                    "see the README.",
    )
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio",
                        help="stdio for a client that launches the server (default), streamable-http to serve HTTP")
    parser.add_argument("--host", default="127.0.0.1",
                        help="address to serve HTTP on (default 127.0.0.1), there is no authentication")
    parser.add_argument("--port", type=int, default=8000, help="port to serve HTTP on (default 8000)")
    args = parser.parse_args(argv)

    # Report bad settings before starting, the lifespan reads them again when the server starts
    try:
        Settings.from_env()
    except ValueError as settings_exc:
        parser.error(str(settings_exc))

    log.info(f"Starting the CyberChef MCP server ({args.transport})")
    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.run(transport="streamable-http", host=args.host, port=args.port)


if __name__ == "__main__":
    main()
