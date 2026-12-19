#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import base64
import json

from cyberchef_api_mcp_server.results import (
    MAGIC_DATA_PREVIEW_CHARS, html_to_text, shape_bake_result, summarise_magic_result
)


def test_html_to_text():
    description = "Decodes data.<br><br><b>Key:</b> sizes<ul><li>16 bytes</li><li>32 bytes</li></ul>Use &amp; enjoy"

    assert html_to_text(description) == "Decodes data.\n\nKey: sizes\n- 16 bytes\n- 32 bytes\nUse & enjoy"


def test_html_to_text_tables():
    # As returned by e.g. Parse IPv4 header
    table = "<table class='table'><tr><th>Field</th><th>Value</th></tr><tr><td>Version</td><td>4</td></tr></table>"

    assert html_to_text(table) == "Field | Value\nVersion | 4"


def test_string_result_unchanged():
    result = shape_bake_result({"value": "hello", "type": "string"}, max_chars=100)

    assert result == {"value": "hello", "type": "string"}


def test_utf8_byte_array_becomes_text():
    result = shape_bake_result({"value": list("héllo".encode()), "type": "byteArray"}, max_chars=100)

    assert result == {"value": "héllo", "type": "string"}


def test_binary_byte_array_becomes_base64():
    result = shape_bake_result({"value": [255, 254, 128], "type": "byteArray"}, max_chars=100)

    assert base64.b64decode(result["value"]) == b"\xff\xfe\x80"
    assert result["encoding"] == "base64"
    assert "truncated" not in result


def test_long_binary_is_truncated_on_a_byte_boundary():
    raw_bytes = bytes(range(256)) * 4

    result = shape_bake_result({"value": list(raw_bytes), "type": "byteArray"}, max_chars=100)

    assert len(result["value"]) <= 100
    assert base64.b64decode(result["value"]) == raw_bytes[:75]
    assert result["truncated"] is True
    assert "75 of 1024 bytes" in result["note"]


def test_html_result_becomes_text():
    result = shape_bake_result({"value": "<span class='hl5'>green</span> &amp; red", "type": "html"}, max_chars=100)

    assert result == {"value": "green & red", "type": "text"}


def test_long_text_is_truncated_with_a_note():
    result = shape_bake_result({"value": "x" * 150, "type": "string"}, max_chars=100)

    assert result["value"] == "x" * 100
    assert result["truncated"] is True
    assert "100 of 150 characters" in result["note"]
    assert "Take bytes" in result["note"]


def test_numbers_and_json_are_kept():
    assert shape_bake_result({"value": 2.84, "type": "JSON"}, max_chars=100) == {"value": 2.84, "type": "JSON"}
    assert shape_bake_result({"value": {"a": [1, 2]}, "type": "JSON"}, max_chars=100) == {
        "value": {"a": [1, 2]}, "type": "JSON"
    }


def test_long_json_is_truncated_as_text():
    value = {"percentages": list(range(100))}

    result = shape_bake_result({"value": value, "type": "JSON"}, max_chars=50)

    assert result["value"] == json.dumps(value)[:50]
    assert result["truncated"] is True


def magic_result(data: str, **overrides) -> dict:
    return {
        "recipe": [{"op": "From Base64", "args": ["A-Za-z0-9+/=", True, False]}],
        "data": data,
        "languageScores": [{"lang": "en", "score": 10.5, "probability": 0.0}] * 40,
        "fileType": None,
        "isUTF8": True,
        "entropy": 3.418295834054489,
        "matchingOps": [{"op": "From Base64", "pattern": {}, "args": []}] * 5,
        "useful": False,
        "matchesCrib": None,
        **overrides,
    }


def test_magic_summary_drops_bulky_fields():
    response = {"value": [magic_result("flag{test}")], "type": 6}

    assert summarise_magic_result(response, max_results=5) == {
        "results": [{
            "recipe": [{"op": "From Base64", "args": ["A-Za-z0-9+/=", True, False]}],
            "data": "flag{test}",
            "useful": False,
            "is_utf8": True,
            "entropy": 3.418,
        }],
        "total_results": 1,
    }


def test_magic_summary_limits_results_and_previews_data():
    response = {"value": [magic_result("y" * 2000)] + [magic_result(str(n)) for n in range(9)]}

    summary = summarise_magic_result(response, max_results=3)

    assert len(summary["results"]) == 3
    assert summary["total_results"] == 10
    assert len(summary["results"][0]["data"]) == MAGIC_DATA_PREVIEW_CHARS
    assert summary["results"][0]["data_length"] == 2000


def test_magic_summary_keeps_confident_language_file_type_and_crib():
    result = magic_result(
        "hello", languageScores=[{"lang": "en", "score": 1.2, "probability": 0.98765}],
        fileType={"mime": "application/gzip", "extension": "gz"}, matchesCrib=True,
    )

    summary = summarise_magic_result({"value": [result]}, max_results=5)["results"][0]

    assert summary["likely_language"] == {"lang": "en", "probability": 0.988}
    assert summary["file_type"] == {"mime": "application/gzip", "extension": "gz"}
    assert summary["matches_crib"] is True
