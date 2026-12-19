#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Tests for scripts/update_operations.py, which generates the vendored operations snapshot"""

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "update_operations.py"
spec = importlib.util.spec_from_file_location("update_operations", SCRIPT)
update_operations = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_operations)


def test_html_to_text():
    description = "Decodes data.<br><br><b>Key:</b> sizes<ul><li>16 bytes</li><li>32 bytes</li></ul>Use &amp; enjoy"

    expected = "Decodes data.\n\nKey: sizes\n- 16 bytes\n- 32 bytes\nUse & enjoy"
    assert update_operations.html_to_text(description) == expected


def test_describe_option_arg_drops_subheadings():
    arg = {"name": "Format", "type": "option", "value": ["[Common]", "Hex", "Base64", "[Other]", "Raw"]}

    assert update_operations.describe_arg(arg) == {
        "name": "Format", "type": "option", "options": ["Hex", "Base64", "Raw"], "default": "Hex"
    }


def test_describe_option_arg_default_index():
    arg = {"name": "Format", "type": "option", "value": ["Hex", "Base64"], "defaultIndex": 1}

    assert update_operations.describe_arg(arg)["default"] == "Base64"


def test_describe_toggle_string_arg():
    arg = {"name": "Key", "type": "toggleString", "value": "", "toggleValues": ["Hex", "UTF8"]}

    assert update_operations.describe_arg(arg) == {
        "name": "Key", "type": "toggleString", "formats": ["Hex", "UTF8"], "default": {"option": "Hex", "string": ""}
    }


@pytest.mark.parametrize("value", [
    [{"name": "Decode", "value": "decode"}, {"name": "Decode Object", "value": "object"}],
    # Rison Decode lists plain strings
    ["decode", "object"],
])
def test_describe_editable_option_arg(value):
    arg = {"name": "Mode", "type": "editableOption", "value": value}

    assert update_operations.describe_arg(arg)["default"] in ("decode", "Decode")


def test_describe_number_arg_keeps_limits():
    arg = {"name": "Width", "type": "number", "value": 16, "min": 1, "max": 64}

    assert update_operations.describe_arg(arg) == {
        "name": "Width", "type": "number", "default": 16, "min": 1, "max": 64
    }


def operation_source(class_name: str, shown_name: str) -> str:
    return f'class {class_name} extends Operation {{\n    constructor() {{\n        this.name = "{shown_name}";\n'


def test_resolve_api_names():
    # Mirrors CyberChef 11.7.0: JWKToPem.mjs declares class PEMToJWK, so the API runs 'JWK to PEM' when asked for
    # 'PEM to JWK', and GeneratePrime's class name differs from its shown name
    files = {
        "src/core/operations/index.mjs": "\n".join([
            'import FromHex from "./FromHex.mjs";',
            'import GeneratePrime from "./GeneratePrime.mjs";',
            'import JWKToPem from "./JWKToPem.mjs";',
            'import PEMToJWK from "./PEMToJWK.mjs";',
        ]),
        "src/core/operations/FromHex.mjs": operation_source("FromHex", "From Hex"),
        "src/core/operations/GeneratePrime.mjs": operation_source("GeneratePrime", "Pseudo-Random Prime Generator"),
        "src/core/operations/JWKToPem.mjs": operation_source("PEMToJWK", "JWK to PEM"),
        "src/core/operations/PEMToJWK.mjs": operation_source("PEMToJWK", "PEM to JWK"),
        "src/node/index.mjs": "\n".join([
            '        "fromHex": _wrap(core_FromHex),',
            '        "generatePrime": _wrap(core_GeneratePrime),',
            '        "JWKToPem": _wrap(core_JWKToPem),',
            '        "PEMToJWK": _wrap(core_PEMToJWK),',
            '        "fork": _explainExcludedFunction("Fork"),',
            "const fromHex = chef.fromHex;",
            "const generatePrime = chef.generatePrime;",
            "const JWKToPem = chef.JWKToPem;",
            "const PEMToJWK = chef.PEMToJWK;",
            "const operations = [\n    fork,\n    fromHex,\n    generatePrime,\n    JWKToPem,\n    PEMToJWK,\n];",
        ]),
    }

    api_names, unreachable = update_operations.resolve_api_names(files)

    assert api_names == {
        "From Hex": "From Hex",
        "Pseudo-Random Prime Generator": "GeneratePrime",
        "JWK to PEM": "PEMToJWK",
    }
    assert unreachable == {"PEM to JWK": "the CyberChef API runs 'JWK to PEM' when asked for it"}
