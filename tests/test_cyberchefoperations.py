#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
from pathlib import Path

import pytest

from cyberchef_api_mcp_server.cyberchefoperations import CyberChefOperations, OperationArgumentError, normalise

cyberchef_ops = CyberChefOperations()


def test_snapshot_lists_only_operations_the_api_can_run():
    assert cyberchef_ops.cyberchef_version
    assert len(cyberchef_ops.get_all_operations()) > 400
    for unsupported in ("Fork", "Merge", "Jump", "Label", "Argon2", "PEM to JWK"):
        assert unsupported not in cyberchef_ops.operations
        assert all(unsupported not in ops for ops in cyberchef_ops.categories.values())


def test_snapshot_matches_the_pinned_cyberchef_server():
    # CI's integration tests run against the version pinned in this Dockerfile
    dockerfile = Path(__file__).resolve().parent.parent / "docker" / "cyberchef-server.Dockerfile"
    pinned = re.search(r"^ARG CYBERCHEF_VERSION=(\S+)$", dockerfile.read_text(), re.MULTILINE).group(1)

    assert pinned == cyberchef_ops.cyberchef_version


def test_get_all_categories():
    categories = cyberchef_ops.get_all_categories()

    assert "Data format" in categories
    assert "Favourites" not in categories


def test_get_operations_by_category():
    assert "From Hex" in cyberchef_ops.get_operations_by_category(category="data FORMAT")
    assert cyberchef_ops.get_operations_by_category(category="Not A Category") == []


@pytest.mark.parametrize("name", ["From Hex", "from hex", "fromHex", "FROM_HEX"])
def test_resolve_operation_ignores_case_and_spacing(name):
    assert cyberchef_ops.resolve_operation(name) == "From Hex"


def test_resolve_operation_accepts_api_names():
    assert cyberchef_ops.resolve_operation("GeneratePrime") == "Pseudo-Random Prime Generator"
    assert cyberchef_ops.api_name("Pseudo-Random Prime Generator") == "GeneratePrime"
    assert cyberchef_ops.api_name("From Hex") == "From Hex"


def test_resolve_operation_unknown():
    assert cyberchef_ops.resolve_operation("Not An Operation") is None


def test_normalise_keeps_non_ascii_letters():
    # Colossus has arguments that differ only by a Greek letter
    assert normalise("QBusΧ") != normalise("QBusΨ")


@pytest.mark.parametrize("name, reason", [
    ("Fork", "leaves it out"),
    ("conditionalJump", "leaves it out"),
    ("Argon2", "crashes"),
    ("PEM to JWK", "runs 'JWK to PEM'"),
])
def test_unsupported_reason(name, reason):
    assert reason in cyberchef_ops.unsupported_reason(name)


def test_unsupported_reason_for_supported_operation():
    assert cyberchef_ops.unsupported_reason("From Hex") is None


def test_suggest_operations():
    assert "From Hex" in cyberchef_ops.suggest_operations("From Hexx")


def test_search_ranks_name_matches_first():
    results = cyberchef_ops.search_operations(query="base64")

    assert results[0]["name"] in ("From Base64", "To Base64")
    assert all({"name", "categories", "summary"} == result.keys() for result in results)


def test_search_requires_every_word():
    names = [result["name"] for result in cyberchef_ops.search_operations(query="xor brute")]

    assert names[0] == "XOR Brute Force"


def test_search_by_category():
    results = cyberchef_ops.search_operations(category="hashing", limit=100)

    assert {"MD5", "SHA2"} <= {result["name"] for result in results}
    assert all("Hashing" in result["categories"] for result in results)


def test_search_without_matches():
    assert cyberchef_ops.search_operations(query="zzzz no such words") == []


def test_operation_details():
    details = cyberchef_ops.get_operation_details("aes encrypt")

    assert details["name"] == "AES Encrypt"
    key = details["args"][0]
    assert key["name"] == "Key" and key["type"] == "toggleString" and "UTF8" in key["formats"]
    assert details["example"]["args"]["Key"] == {"option": "Hex", "string": ""}
    assert "<" not in details["description"]


def test_operation_details_hides_api_name():
    assert "api_name" not in cyberchef_ops.get_operation_details("Pseudo-Random Prime Generator")


def test_operation_details_example_is_positional_when_names_repeat():
    # SHA2 has two arguments named 'Rounds'
    example_args = cyberchef_ops.get_operation_details("SHA2")["example"]["args"]

    assert isinstance(example_args, list)
    assert len(example_args) == len(cyberchef_ops.operations["SHA2"]["args"])


def test_operation_details_unknown():
    assert cyberchef_ops.get_operation_details("Not An Operation") is None


@pytest.mark.parametrize("key", ["Delimiter", "delimiter", "DELIMITER", "deli"])
def test_prepare_args_matches_names_loosely(key):
    assert cyberchef_ops.prepare_args("To Hex", {key: "Colon"}) == {"Delimiter": "Colon"}


def test_prepare_args_matches_camel_case_and_prefixes_of_long_names():
    prepared = cyberchef_ops.prepare_args("Magic", {"intensiveMode": True, "crib": "flag"})

    assert prepared == {"Intensive mode": True, "Crib (known plaintext string or regex)": "flag"}


def test_prepare_args_prefers_exact_names():
    # 'IV' is also a prefix of 'IV Length' in AES Decrypt
    assert cyberchef_ops.prepare_args("AES Decrypt", {"IV": {"option": "Hex", "string": ""}}) == {
        "IV": {"option": "Hex", "string": ""}
    }


def test_prepare_args_unknown_name_lists_valid_arguments():
    with pytest.raises(OperationArgumentError, match="no argument named 'colour'.*'Delimiter'"):
        cyberchef_ops.prepare_args("To Hex", {"colour": "red"})


def test_prepare_args_ambiguous_prefix():
    with pytest.raises(OperationArgumentError, match="could refer to any of"):
        cyberchef_ops.prepare_args("AES Decrypt", {"i": "x"})


def test_prepare_args_repeated_names_need_positions():
    with pytest.raises(OperationArgumentError, match="give its arguments by position"):
        cyberchef_ops.prepare_args("SHA2", {"Rounds": 64})


def test_prepare_args_same_argument_twice():
    with pytest.raises(OperationArgumentError, match="more than once"):
        cyberchef_ops.prepare_args("To Hex", {"delimiter": "Colon", "Delimiter": "Space"})


def test_prepare_args_positional():
    assert cyberchef_ops.prepare_args("To Hex", ["Colon", 16]) == ["Colon", 16]


def test_prepare_args_too_many_positional():
    with pytest.raises(OperationArgumentError, match="takes 2 arguments but 3 were given"):
        cyberchef_ops.prepare_args("To Hex", ["Colon", 16, True])


@pytest.mark.parametrize("args", [{"Key": "my secret key"}, ["my secret key"]])
def test_prepare_args_toggle_string_needs_a_format(args):
    with pytest.raises(OperationArgumentError, match="needs its format.*'UTF8'"):
        cyberchef_ops.prepare_args("AES Encrypt", args)


def test_prepare_args_toggle_string_with_format():
    key = {"option": "UTF8", "string": "my secret key 16"}

    assert cyberchef_ops.prepare_args("AES Encrypt", {"key": key}) == {"Key": key}


@pytest.mark.parametrize("args, expected", [
    ({"Size": 256}, {"Size": "256"}),
    ({"size": 256.0}, {"Size": "256"}),
    ([224, 64], ["224", 64]),
])
def test_prepare_args_numbers_for_options_become_the_option_string(args, expected):
    # CyberChef compares SHA2's Size as a string, a number silently ran SHA-256 with 160 rounds
    assert cyberchef_ops.prepare_args("SHA2", args) == expected


def test_prepare_args_number_matching_no_option_lists_the_options():
    with pytest.raises(OperationArgumentError, match=r"'Size' of 'SHA2' must be one of \['512', .*got 255"):
        cyberchef_ops.prepare_args("SHA2", {"Size": 255})


def test_prepare_args_numbers_for_editable_options_become_text():
    operation, arg = next(
        (name, arg) for name, operation in cyberchef_ops.operations.items()
        for arg in operation["args"] if arg["type"] == "editableOption"
    )

    assert cyberchef_ops.prepare_args(operation, {arg["name"]: 7}) == {arg["name"]: "7"}


def test_prepare_args_leaves_numbers_for_number_arguments_alone():
    assert cyberchef_ops.prepare_args("To Hex", {"Bytes per line": 16}) == {"Bytes per line": 16}


def test_prepare_args_none():
    assert cyberchef_ops.prepare_args("To Hex", None) is None
