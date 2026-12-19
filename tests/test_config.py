#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import pytest

from cyberchef_api_mcp_server.config import Settings

VARIABLES = ["CYBERCHEF_API_URL", "CYBERCHEF_API_TIMEOUT", "CYBERCHEF_MAX_OUTPUT_CHARS", "CYBERCHEF_BATCH_CONCURRENCY"]


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for variable in VARIABLES:
        monkeypatch.delenv(variable, raising=False)


def test_defaults():
    assert Settings.from_env() == Settings(
        api_url="http://localhost:3000", timeout=60.0, max_output_chars=20000, batch_concurrency=4
    )


def test_reads_environment(monkeypatch):
    monkeypatch.setenv("CYBERCHEF_API_URL", " https://cyberchef.example/api/ ")
    monkeypatch.setenv("CYBERCHEF_API_TIMEOUT", "2.5")
    monkeypatch.setenv("CYBERCHEF_MAX_OUTPUT_CHARS", "500")
    monkeypatch.setenv("CYBERCHEF_BATCH_CONCURRENCY", "8")

    assert Settings.from_env() == Settings(
        api_url="https://cyberchef.example/api", timeout=2.5, max_output_chars=500, batch_concurrency=8
    )


def test_empty_values_use_defaults(monkeypatch):
    monkeypatch.setenv("CYBERCHEF_API_TIMEOUT", "")

    assert Settings.from_env().timeout == 60.0


@pytest.mark.parametrize("variable, value, message", [
    ("CYBERCHEF_API_URL", "localhost:3000", "must be an http:// or https:// URL"),
    ("CYBERCHEF_API_TIMEOUT", "soon", "must be a number"),
    ("CYBERCHEF_MAX_OUTPUT_CHARS", "1.5", "must be a whole number"),
    ("CYBERCHEF_BATCH_CONCURRENCY", "0", "must be greater than 0"),
])
def test_invalid_values(monkeypatch, variable, value, message):
    monkeypatch.setenv(variable, value)

    with pytest.raises(ValueError, match=f"{variable} {message}"):
        Settings.from_env()
