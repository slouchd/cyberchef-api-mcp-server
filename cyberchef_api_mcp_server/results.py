#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""Turn CyberChef API responses into results that are compact and readable for a model"""

import re
import html
import json
import base64

# Characters of a Magic result's data to show, enough to recognise what it decoded to
MAGIC_DATA_PREVIEW_CHARS = 500


def html_to_text(markup: str) -> str:
    """
    Convert HTML, as found in CyberChef's descriptions and some operations' output, into plain text

    :param markup: HTML or plain text
    :return: plain text, table cells separated by ' | ' and list items starting with '- '
    """
    text = re.sub(r"<br\s*/?>", "\n", markup, flags=re.IGNORECASE)
    text = re.sub(r"<li[^>]*>", "\n- ", text, flags=re.IGNORECASE)
    text = re.sub(r"</t[dh]>\s*(?=<t[dh])", " | ", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|ul|ol|div|h\d|pre|tr|table)>", "\n", text, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def truncation_note(shown: int, total: int, unit: str) -> str:
    return (
        f"Output truncated to the first {shown} of {total} {unit}. To see the rest, add 'Drop bytes' and "
        f"'Take bytes' (or 'Head' and 'Tail' for lines) operations to the end of the recipe."
    )


def shape_bake_result(response_data: dict, max_chars: int) -> dict:
    """
    Make a bake result JSON friendly, readable and no longer than max_chars

    Byte arrays become text when they are valid UTF-8 and base64 otherwise, HTML output becomes plain text, and values
    longer than max_chars are truncated with a note on how to see the rest.

    :param response_data: a bake result with 'value' and 'type' keys
    :param max_chars: the longest value to return
    :return: the shaped result
    """
    value, value_type = response_data.get("value"), response_data.get("type")

    if value_type == "byteArray":
        raw_bytes = bytes(value)
        try:
            value, value_type = raw_bytes.decode("utf-8"), "string"
        except UnicodeDecodeError:
            # Truncate the bytes rather than the base64, so what is returned still decodes
            max_bytes = max_chars // 4 * 3
            result = {
                "value": base64.b64encode(raw_bytes[:max_bytes]).decode("ascii"),
                "type": "byteArray",
                "encoding": "base64",
                "note": (
                    "The output is binary data that is not valid UTF-8, so the value is base64 encoded. "
                    "To use it as input to another recipe, start that recipe with a 'From Base64' operation."
                )
            }
            if len(raw_bytes) > max_bytes:
                result |= {"truncated": True, "note": result["note"] + " " +
                           truncation_note(max_bytes, len(raw_bytes), "bytes")}
            return result

    if value_type == "html" and isinstance(value, str):
        value, value_type = html_to_text(value), "text"

    if isinstance(value, str):
        text = value
    else:
        # Numbers and JSON stay as they are unless they are too long to return whole
        text = json.dumps(value, ensure_ascii=False)
        if len(text) <= max_chars:
            return {"value": value, "type": value_type}

    if len(text) <= max_chars:
        return {"value": text, "type": value_type}
    return {
        "value": text[:max_chars],
        "type": value_type,
        "truncated": True,
        "note": truncation_note(max_chars, len(text), "characters"),
    }


def summarise_magic_result(response_data: dict, max_results: int) -> dict:
    """
    Reduce a Magic response to what is useful for deciding how data is encoded

    The API's response includes scores for every language for every result, which can run to hundreds of kilobytes.

    :param response_data: the /magic response
    :param max_results: the most results to return, in CyberChef's order
    :return: dict with the top 'results' and the 'total_results' found
    """
    results = response_data.get("value", [])
    summaries = []
    for result in results[:max_results]:
        data = result.get("data", "")
        summary = {"recipe": result.get("recipe", []), "data": data[:MAGIC_DATA_PREVIEW_CHARS]}
        if len(data) > MAGIC_DATA_PREVIEW_CHARS:
            summary |= {"data_truncated": True, "data_length": len(data)}
        summary |= {
            "useful": result.get("useful", False),
            "is_utf8": result.get("isUTF8"),
            "entropy": round(result["entropy"], 3) if isinstance(result.get("entropy"), (int, float)) else None,
        }
        if result.get("fileType"):
            summary["file_type"] = result["fileType"]
        if result.get("matchesCrib") is not None:
            summary["matches_crib"] = result["matchesCrib"]

        # Scores are lowest first, a language is only worth naming when CyberChef gives it some probability
        languages = result.get("languageScores") or []
        if languages and languages[0].get("probability", 0) > 0:
            summary["likely_language"] = {
                "lang": languages[0]["lang"], "probability": round(languages[0]["probability"], 3)
            }
        summaries.append(summary)

    return {"results": summaries, "total_results": len(results)}
