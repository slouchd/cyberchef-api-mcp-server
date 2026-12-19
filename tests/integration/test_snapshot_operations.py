#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Check the vendored operations snapshot against a live CyberChef API, by baking every operation with every argument
given by name at its default. Run this after regenerating the snapshot (scripts/update_operations.py).
"""

import os

import httpx
import pytest

from cyberchef_api_mcp_server.server import CyberChefRecipeOperation, cyberchef_ops, prepare_recipe

pytestmark = pytest.mark.integration

CYBERCHEF_API_URL = os.getenv("CYBERCHEF_API_URL", "http://localhost:3000").rstrip("/")

# Errors that mean the snapshot disagrees with the API, rather than "test" being unsuitable input for the operation
SNAPSHOT_ERRORS = ("Couldn't find an operation", "Unknown argument", "Duplicate argument", "Invalid arguments")


def test_every_operation_in_the_snapshot_runs_on_the_api():
    mismatches = []
    with httpx.Client(base_url=CYBERCHEF_API_URL, timeout=30) as client:
        for name in cyberchef_ops.get_all_operations():
            example = cyberchef_ops.get_operation_details(name)["example"]
            recipe = prepare_recipe([CyberChefRecipeOperation(op=name, args=example["args"] or None)])

            try:
                response = client.post("/bake", json={"input": "test", "recipe": recipe})
            except httpx.TransportError as transport_exc:
                pytest.fail(f"'{name}' took down the CyberChef API ({transport_exc}), add it to CRASHING_OPERATIONS")

            if response.status_code == 400 and response.text.startswith(SNAPSHOT_ERRORS):
                mismatches.append(f"{name}: {response.text}")

    assert mismatches == []
