#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import base64
import httpx
import logging
from typing import Optional
from pydantic import BaseModel
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ResourceError, ToolError
from cyberchef_api_mcp_server.cyberchefoperations import CyberChefOperations

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

# Create an MCP server
mcp = MCPServer("CyberChef API MCP Server")

# Determine the CyberChef API URL
cyberchef_api_url = os.getenv("CYBERCHEF_API_URL")
if cyberchef_api_url is None:
    log.warning("There is no environment variable CYBERCHEF_API_URL defaulting to http://localhost:3000/")
    cyberchef_api_url = "http://localhost:3000/"

# Seconds to wait for the CyberChef API, intensive magic operations can take a while
cyberchef_api_timeout = float(os.getenv("CYBERCHEF_API_TIMEOUT", "60"))

EMPTY_INPUT_ERROR = (
    "Input data must not be empty, the CyberChef API rejects empty input. Operations that generate data "
    "(e.g. 'Generate UUID') ignore their input, so pass any placeholder such as a single space."
)


class CyberChefRecipeOperation(BaseModel):
    """Model for a recipe operation with or without arguments"""
    op: str
    args: Optional[list] = None


def create_api_request(endpoint: str, request_data: dict) -> dict:
    """
    Send a POST request to one of the CyberChef API endpoints to process request data and retrieve the response

    :param endpoint: API endpoint to retrieve data from
    :param request_data: data to send with the POST request
    :return: dict object of response data
    :raises ToolError: if the request fails, with CyberChef's own error message when it gives one
    """
    api_url = f"{cyberchef_api_url.rstrip('/')}/{endpoint.lstrip('/')}"
    request_headers = {
        "Accept": "application/json",
        "Content-Type": "application/json"
    }

    try:
        log.info(f"Attempting to send POST request to {api_url}")
        response = httpx.post(
            url=api_url,
            headers=request_headers,
            json=request_data,
            timeout=cyberchef_api_timeout
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as status_exc:
        # CyberChef puts the useful explanation (e.g. an unknown operation name) in the response body
        status_code = status_exc.response.status_code
        detail = status_exc.response.text.strip() or status_exc.response.reason_phrase
        if status_code >= 500:
            # Operations excluded from CyberChef's Node API fail with a bare 500
            detail += (
                ". The recipe may use an operation the CyberChef API cannot run, flow control operations "
                "such as Fork, Merge, Jump, Conditional Jump, Label and Comment are not supported"
            )
        log.error(f"CyberChef API returned HTTP {status_code} for {api_url} - {detail}")
        raise ToolError(f"CyberChef API error (HTTP {status_code}): {detail}") from status_exc
    except httpx.TimeoutException as timeout_exc:
        log.error(f"HTTP POST request to {api_url} timed out after {cyberchef_api_timeout}s - {timeout_exc}")
        raise ToolError(
            f"CyberChef API did not respond within {cyberchef_api_timeout} seconds, "
            f"try a smaller input or less intensive options"
        ) from timeout_exc
    except httpx.RequestError as req_exc:
        log.error(f"Exception raised during HTTP POST request to {api_url} - {req_exc}")
        raise ToolError(f"Could not reach the CyberChef API at {api_url} - {req_exc}") from req_exc


def decode_byte_array(response_data: dict) -> dict:
    """
    Convert a byteArray result into text when it is valid UTF-8, otherwise into base64

    :param response_data: a bake result with 'value' and 'type' keys
    :return: the bake result with a JSON friendly value
    """
    if response_data.get("type") != "byteArray":
        return response_data

    raw_bytes = bytes(response_data["value"])
    try:
        return {"value": raw_bytes.decode("utf-8"), "type": "string"}
    except UnicodeDecodeError:
        return {
            "value": base64.b64encode(raw_bytes).decode("ascii"),
            "type": "byteArray",
            "encoding": "base64",
            "note": (
                "The output is binary data that is not valid UTF-8, so the value is base64 encoded. "
                "To use it as input to another recipe, start that recipe with a 'From Base64' operation."
            )
        }


def bake(input_data: str, recipe: list[CyberChefRecipeOperation]) -> dict:
    """
    Bake a recipe through the CyberChef API, returning a JSON friendly result

    :param input_data: the data in which to perform the recipe operation(s) on
    :param recipe: operations to 'bake'/execute on the input data
    :return: dict with the baked 'value' and its 'type'
    """
    if input_data == "":
        raise ToolError(EMPTY_INPUT_ERROR)

    request_data = {
        "input": input_data,
        "recipe": [op.model_dump() for op in recipe]
    }
    response_data = create_api_request(endpoint="bake", request_data=request_data)

    # The API serialises ArrayBuffer results as an empty object, so ask for the bytes instead
    if response_data.get("type") == "ArrayBuffer":
        response_data = create_api_request(endpoint="bake", request_data={**request_data, "outputType": "byteArray"})

    return decode_byte_array(response_data)


@mcp.resource("data://cyberchef-operations-categories")
def get_cyberchef_operations_categories() -> list:
    """Get updated Cyber Chef categories for additional context / selection of the correct operations"""
    cyberchef_ops = CyberChefOperations()
    try:
        return cyberchef_ops.get_all_categories()
    except httpx.HTTPError as http_exc:
        raise ResourceError(f"Could not fetch the CyberChef categories - {http_exc}") from http_exc


@mcp.resource("data://cyberchef-operations-by-category/{category}")
def get_cyberchef_operation_by_category(category: str) -> list:
    """
    Get list of Cyber Chef operations for a selected category

    :param category: cyber chef category to get operations for
    :return:
    """
    cyberchef_ops = CyberChefOperations()
    try:
        return cyberchef_ops.get_operations_by_category(category=category)
    except httpx.HTTPError as http_exc:
        raise ResourceError(f"Could not fetch the CyberChef operations - {http_exc}") from http_exc


@mcp.tool()
def bake_recipe(input_data: str, recipe: list[CyberChefRecipeOperation]) -> dict:
    """
    Bake (execute) a recipe (a list of operations) in order to derive an outcome from the input data

    :param input_data: the data in which to perform the recipe operation(s) on
    :param recipe: a pydantic model of operations to 'bake'/execute on the input data
    :return:
    """
    return bake(input_data=input_data, recipe=recipe)


@mcp.tool()
def batch_bake_recipe(batch_input_data: list[str], recipe: list[CyberChefRecipeOperation]) -> list[dict]:
    """
    Bake (execute) a recipe (a list of operations) in order to derive an outcome from a batch of input data

    :param batch_input_data: the batch of data in which to perform the recipe operation(s) on
    :param recipe: a list of operations to 'bake'/execute on the input data
    :return:
    """
    if not batch_input_data:
        raise ToolError("batch_input_data must contain at least one item")

    # Each item is baked on its own, the API's batch endpoint is unreliable and a failing item can crash it
    results = []
    for input_data in batch_input_data:
        try:
            results.append({"success": True, **bake(input_data=input_data, recipe=recipe)})
        except ToolError as tool_exc:
            results.append({"success": False, "error": str(tool_exc)})

    return results


@mcp.tool()
def perform_magic_operation(
        input_data: str,
        depth: int = 3,
        intensive_mode: bool = False,
        extensive_language_support: bool = False,
        crib_str: str = ""
) -> dict:
    """
    CyberChef's magic operation is designed to automatically detect how your data is encoded and which operations can be
    used to decode it

    :param input_data: the data in which to perform the magic operation on
    :param depth: how many levels of recursion to attempt pattern matching and speculative execution on the input data
    :param intensive_mode: optional argument which will run additional operations and take considerably longer to run
    :param extensive_language_support: if this is true all 284 languages are supported opposed to the top 40 by default
    :param crib_str: argument for any known plaintext string or regex
    :return:
    """
    if input_data == "":
        raise ToolError(EMPTY_INPUT_ERROR)

    request_data = {
        "input": input_data,
        # Positional, in the order the Magic operation declares them, CyberChef only matches named args against the
        # full argument names (e.g. 'Crib (known plaintext string or regex)')
        "args": [depth, intensive_mode, extensive_language_support, crib_str]
    }
    return create_api_request(endpoint="magic", request_data=request_data)


def main():
    """Initialize and run the server"""
    log.info("Starting the CyberChef MCP server")
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
