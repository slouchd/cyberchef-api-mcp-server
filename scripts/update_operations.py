#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Regenerate the vendored CyberChef operations snapshot from a released CyberChef npm package.

    uv run python scripts/update_operations.py 11.7.0

The snapshot lists every operation the CyberChef API can run, with plain text descriptions and each argument's type,
default and options, so the model can build recipes without guessing argument positions or formats.
"""

import argparse
import html
import io
import json
import re
import tarfile
import urllib.request
from pathlib import Path

PACKAGE_URL = "https://registry.npmjs.org/cyberchef/-/cyberchef-{version}.tgz"
SNAPSHOT_PATH = Path(__file__).resolve().parent.parent / "cyberchef_api_mcp_server" / "operations.json"

# Operations that take down the CyberChef API server when run, which no file in the package reveals. Found by baking
# every operation against CyberChef 11.7.0 on CyberChef-server f3c248f (see tests/integration), recheck on updates.
CRASHING_OPERATIONS = {
    "Argon2": "running it crashes the CyberChef API server (its WebAssembly fails to load under Node)",
    "Argon2 compare": "running it crashes the CyberChef API server (its WebAssembly fails to load under Node)",
}


def read_package(version: str) -> dict:
    """Download a CyberChef npm package, returning its source files by path"""
    with urllib.request.urlopen(PACKAGE_URL.format(version=version), timeout=120) as response:
        archive = tarfile.open(fileobj=io.BytesIO(response.read()), mode="r:gz")
    return {
        member.name.removeprefix("package/"): archive.extractfile(member).read().decode("utf-8")
        for member in archive.getmembers()
        if member.isfile() and member.name.startswith("package/src/") and member.name.endswith((".mjs", ".json"))
    }


def normalise(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def api_sanitise(name: str) -> str:
    """How CyberChef's Node API compares operation names, see sanitise() in src/node/apiUtils.mjs"""
    return re.sub(r"[/\s.\-]", "", name).lower()


def resolve_api_names(files: dict) -> tuple[dict, dict]:
    """
    Work out the name each operation has to be baked by

    The Node API looks operations up by their JavaScript class name, taking the first match in the order its index
    lists them, not by the names CyberChef shows. Most class names match the shown names, but some do not (e.g.
    'Pseudo-Random Prime Generator' is GeneratePrime) and some classes share a name, so one operation shadows another.

    :param files: the package's source files by path
    :return: api names by operation name, and reasons by operation name for operations the API cannot reach
    """
    files_by_export = dict(re.findall(r'import (\w+) from "\./(\w+)\.mjs"', files["src/core/operations/index.mjs"]))
    node_index = files["src/node/index.mjs"]
    core_by_key = dict(re.findall(r'"(\w+)": _wrap\(core_(\w+)\)', node_index))
    key_by_variable = dict(re.findall(r"const (\w+) = chef\.(\w+);", node_index))
    listed = re.search(r"const operations = \[(.*?)\];", node_index, re.DOTALL).group(1)

    # (class name, shown name) in the order the Node API searches them
    searched = []
    for variable in re.findall(r"\w+", listed):
        key = key_by_variable.get(variable)
        if key not in core_by_key:
            continue
        source = files[f"src/core/operations/{files_by_export[core_by_key[key]]}.mjs"]
        class_name = re.search(r"class (\w+) extends", source).group(1)
        shown_name = re.search(r'this\.name = "((?:[^"\\]|\\.)*)"', source).group(1)
        searched.append((class_name, shown_name))

    def first_match(name: str) -> tuple | None:
        return next((entry for entry in searched if api_sanitise(entry[0]) == api_sanitise(name)), None)

    api_names, unreachable = {}, {}
    for class_name, shown_name in searched:
        by_shown_name = first_match(shown_name)
        if by_shown_name is not None and by_shown_name[1] == shown_name:
            api_names[shown_name] = shown_name
        elif first_match(class_name)[1] == shown_name:
            api_names[shown_name] = class_name
        elif by_shown_name is not None:
            unreachable[shown_name] = f"the CyberChef API runs '{by_shown_name[1]}' when asked for it"
        else:
            unreachable[shown_name] = f"the CyberChef API runs '{first_match(class_name)[1]}' when asked for it"
    return api_names, unreachable


def html_to_text(description: str) -> str:
    """Convert CyberChef's HTML descriptions into plain text"""
    text = re.sub(r"<br\s*/?>", "\n", description, flags=re.IGNORECASE)
    text = re.sub(r"<li[^>]*>", "\n- ", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|ul|ol|div|h\d|pre)>", "\n", text, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def describe_arg(arg: dict) -> dict:
    """Reduce an argument definition to what is needed to pass a value for it"""
    arg_type = arg["type"]
    value = arg.get("value")
    described = {"name": arg["name"], "type": arg_type}

    if arg_type == "option":
        # Values in square brackets are subheadings in CyberChef's UI, not choices
        options = [option for option in value if not (option.startswith("[") and option.endswith("]"))]
        described["options"] = options
        described["default"] = options[arg.get("defaultIndex", 0)]
    elif arg_type == "argSelector":
        described["options"] = [option["name"] for option in value]
        described["default"] = value[0]["name"]
    elif arg_type in ("editableOption", "editableOptionShort"):
        # Options are usually {name, value} pairs, but some operations (e.g. Rison Decode) list plain strings
        options = [option if isinstance(option, dict) else {"name": option, "value": option} for option in value]
        described["options"] = [{"name": option["name"], "value": option["value"]} for option in options]
        described["default"] = options[arg.get("defaultIndex", 0)]["value"]
    elif arg_type == "toggleString":
        described["formats"] = arg["toggleValues"]
        described["default"] = {"option": arg["toggleValues"][0], "string": value}
    elif arg_type in ("populateOption", "populateMultiOption"):
        described["presets"] = [option["name"] for option in value]
        described["default"] = value[0]["name"]
    elif arg_type == "label":
        described["default"] = None
    else:
        described["default"] = value
        for limit in ("min", "max"):
            if limit in arg:
                described[limit] = arg[limit]

    if arg.get("hint"):
        described["hint"] = arg["hint"]
    return described


def build_snapshot(version: str) -> dict:
    files = read_package(version)
    config = json.loads(files["src/core/config/OperationConfig.json"])
    categories = json.loads(files["src/core/config/Categories.json"])
    api_names, unreachable = resolve_api_names(files)

    # The Node API names excluded operations without spaces, e.g. "ConditionalJump"
    excluded = {normalise(name) for name in re.findall(r'"([^"]+)"', files["src/node/config/excludedOperations.mjs"])}
    unsupported = {}
    for name in config:
        if normalise(name) in excluded:
            unsupported[name] = "CyberChef's Node API leaves it out (flow control, JavaScript and syntax highlighting)"
        elif name in CRASHING_OPERATIONS:
            unsupported[name] = CRASHING_OPERATIONS[name]
        elif name in unreachable:
            unsupported[name] = unreachable[name]
        elif name not in api_names:
            unsupported[name] = "CyberChef's Node API does not include it"
    unsupported = dict(sorted(unsupported.items()))

    operation_categories = {}
    snapshot_categories = {}
    for category in categories:
        ops = [op for op in category["ops"] if op in config and op not in unsupported]
        if not ops:
            continue
        snapshot_categories[category["name"]] = ops
        for op in ops:
            operation_categories.setdefault(op, []).append(category["name"])

    operations = {}
    for name, op in sorted(config.items()):
        if name in unsupported:
            continue
        operations[name] = {
            **({"api_name": api_names[name]} if api_names[name] != name else {}),
            "categories": operation_categories.get(name, []),
            "description": html_to_text(op["description"]),
            "info_url": op.get("infoURL"),
            "input_type": op["inputType"],
            "output_type": op["outputType"],
            "args": [describe_arg(arg) for arg in op["args"]],
        }

    return {
        "cyberchef_version": version,
        "categories": snapshot_categories,
        "unsupported_operations": unsupported,
        "operations": operations,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version", help="CyberChef npm package version, e.g. 11.7.0")
    version = parser.parse_args().version

    snapshot = build_snapshot(version)
    SNAPSHOT_PATH.write_text(json.dumps(snapshot, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(
        f"Wrote {len(snapshot['operations'])} operations from CyberChef {version} to {SNAPSHOT_PATH}, "
        f"left out {len(snapshot['unsupported_operations'])} the API cannot run"
    )


if __name__ == "__main__":
    main()
