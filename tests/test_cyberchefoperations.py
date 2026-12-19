#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import httpx
import pytest

from cyberchef_api_mcp_server import cyberchefoperations
from cyberchef_api_mcp_server.cyberchefoperations import CyberChefOperations

CATEGORIES = [
    {"name": "Data format", "ops": ["To Hex", "From Hex"]},
    {"name": "Hashing", "ops": ["MD5", "SHA1"]},
]


@pytest.fixture
def github(monkeypatch):
    """Serve CATEGORIES in place of the Categories.json file on GitHub"""
    def fake_get(url, **kwargs):
        return httpx.Response(200, json=CATEGORIES, request=httpx.Request("GET", url))

    monkeypatch.setattr(cyberchefoperations.httpx, "get", fake_get)


def test_get_all_data(github):
    assert CyberChefOperations().get_all_data() == CATEGORIES


def test_get_all_categories(github):
    assert CyberChefOperations().get_all_categories() == ["Data format", "Hashing"]


def test_get_all_operations(github):
    assert CyberChefOperations().get_all_operations() == ["To Hex", "From Hex", "MD5", "SHA1"]


def test_get_all_operations_by_category_pass(github):
    assert CyberChefOperations().get_operations_by_category(category="data FORMAT") == ["To Hex", "From Hex"]


def test_get_all_operations_by_category_fail(github):
    assert CyberChefOperations().get_operations_by_category(category="Not A Category") == []


def test_fetch_failure_raises(monkeypatch):
    def fake_get(url, **kwargs):
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(cyberchefoperations.httpx, "get", fake_get)

    with pytest.raises(httpx.HTTPError):
        CyberChefOperations().get_all_categories()
