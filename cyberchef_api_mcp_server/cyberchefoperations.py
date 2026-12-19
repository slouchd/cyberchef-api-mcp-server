#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import re
import json
import difflib
from functools import cache
from importlib import resources


class OperationArgumentError(ValueError):
    """Arguments given for an operation do not match the arguments it takes"""


def normalise(name: str) -> str:
    """
    Reduce an operation or argument name to lowercase letters and digits, so 'toHex' and 'To Hex' match

    Letters outside ASCII are kept, Colossus has arguments that differ only by a Greek letter (QBusΧ and QBusΨ)
    """
    return re.sub(r"[\W_]", "", name.casefold())


@cache
def load_snapshot() -> dict:
    """Load the vendored snapshot of CyberChef operations, see scripts/update_operations.py"""
    return json.loads(resources.files(__package__).joinpath("operations.json").read_text(encoding="utf-8"))


class CyberChefOperations:
    def __init__(self):
        """
        Get all Cyber Chef operations, either by category or in entirety, from a snapshot of the operations the
        CyberChef API can run
        """
        snapshot = load_snapshot()
        self.cyberchef_version = snapshot["cyberchef_version"]
        self.categories = snapshot["categories"]
        self.operations = snapshot["operations"]
        self.unsupported_operations = snapshot["unsupported_operations"]
        # Operations can also be referred to by the name the CyberChef API uses for them, e.g. 'GeneratePrime'
        self._names_by_key = {
            normalise(operation["api_name"]): name
            for name, operation in self.operations.items() if "api_name" in operation
        }
        self._names_by_key.update({normalise(name): name for name in self.operations})
        self._unsupported_by_key = {normalise(name): name for name in self.unsupported_operations}

    def get_all_categories(self) -> list:
        """Get a list of all categories that CyberChef groups the operations by"""
        return list(self.categories)

    def get_all_operations(self) -> list:
        """Get a list of all operations Cyber Chef can perform"""
        return list(self.operations)

    def get_operations_by_category(self, category: str) -> list:
        """
        Get a list of operations belonging to a Cyber Chef category

        :param category: operations belonging to this category
        :return:
        """
        for name, operations in self.categories.items():
            if name.lower() == category.lower():
                return list(operations)
        return []

    def resolve_operation(self, name: str) -> str | None:
        """
        Find the operation a name refers to, ignoring case, spacing and punctuation

        :param name: an operation name such as 'From Hex', 'from hex' or 'fromHex'
        :return: the operation's canonical name, or None if it is not in the snapshot
        """
        return self._names_by_key.get(normalise(name))

    def api_name(self, name: str) -> str:
        """The name the CyberChef API knows an operation by, which differs from its shown name for a few operations"""
        return self.operations[name].get("api_name", name)

    def unsupported_reason(self, name: str) -> str | None:
        """
        Why an operation that exists in CyberChef cannot be run by the CyberChef API

        :param name: an operation name, matched ignoring case, spacing and punctuation
        :return: the reason, or None if the operation is not one of the unsupported ones
        """
        unsupported_name = self._unsupported_by_key.get(normalise(name))
        if unsupported_name is None:
            return None
        reason = self.unsupported_operations[unsupported_name]
        return f"'{unsupported_name}' cannot be used through the CyberChef API: {reason}"

    def suggest_operations(self, name: str, limit: int = 5) -> list:
        """
        Suggest operations with names close to one that was not found

        :param name: the operation name that was not found
        :param limit: the most suggestions to return
        :return: canonical names of the closest operations
        """
        keys = difflib.get_close_matches(normalise(name), self._names_by_key, n=limit, cutoff=0.6)
        return [self._names_by_key[key] for key in keys]

    def search_operations(self, query: str = "", category: str | None = None, limit: int = 20) -> list:
        """
        Search operations by name and description, best matches first

        :param query: words to look for, every word must appear in the name, categories or description
        :param category: only include operations in this category
        :param limit: the most results to return
        :return: list of dicts with each operation's name, categories and summary
        """
        words = query.lower().split()
        results = []
        for name, operation in self.operations.items():
            if category and category.lower() not in (cat.lower() for cat in operation["categories"]):
                continue

            lower_name = name.lower()
            haystack = " ".join([lower_name, *operation["categories"], operation["description"]]).lower()
            if not all(word in haystack for word in words):
                continue

            # Rank name matches above description matches
            score = sum(10 if word in lower_name else 1 for word in words)
            if query and query.lower() == lower_name:
                score += 100
            elif query and query.lower() in lower_name:
                score += 50
            results.append((-score, name))

        return [self.summarise(name) for _, name in sorted(results)[:limit]]

    def summarise(self, name: str) -> dict:
        """Short description of an operation, for search results"""
        operation = self.operations[name]
        description = operation["description"]
        summary = re.split(r"(?<=\.)\s|\n", description, maxsplit=1)[0]
        return {"name": name, "categories": operation["categories"], "summary": summary}

    def get_operation_details(self, name: str) -> dict | None:
        """
        Everything needed to use an operation in a recipe: its description, argument names, types and defaults

        :param name: the operation name, matched ignoring case, spacing and punctuation
        :return: the operation's details, or None if it is not in the snapshot
        """
        canonical = self.resolve_operation(name)
        if canonical is None:
            return None

        operation = self.operations[canonical]
        settable_args = [arg for arg in operation["args"] if arg["type"] != "label"]
        arg_names = [arg["name"] for arg in settable_args]
        if len(arg_names) == len(set(arg_names)):
            example_args = {arg["name"]: arg["default"] for arg in settable_args}
        else:
            # Arguments that share a name (e.g. SHA2's 'Rounds') can only be given by position
            example_args = [arg["default"] for arg in operation["args"]]
        details = {key: value for key, value in operation.items() if key != "api_name"}
        return {"name": canonical, **details, "example": {"op": canonical, "args": example_args}}

    def prepare_args(self, operation_name: str, args: list | dict | None) -> list | dict | None:
        """
        Check an operation's arguments and convert them into a form the CyberChef API accepts

        Named arguments are matched to the operation's arguments ignoring case, spacing and punctuation, and a unique
        prefix is enough (e.g. 'crib' for 'Crib (known plaintext string or regex)'). Arguments that are not given keep
        their defaults. Arguments that take a format and a string must be given as
        {"option": <format>, "string": <value>}.

        :param operation_name: the operation's canonical name
        :param args: argument values by position or by name, or None for all defaults
        :return: arguments keyed by their exact names, or by position
        :raises OperationArgumentError: if an argument cannot be matched to the operation
        """
        if args is None:
            return None

        operation_args = self.operations[operation_name]["args"]

        if isinstance(args, list):
            if len(args) > len(operation_args):
                raise OperationArgumentError(
                    f"'{operation_name}' takes {len(operation_args)} arguments but {len(args)} were given. "
                    f"Its arguments are: {self._describe_arg_names(operation_args)}"
                )
            return [
                self._check_value(operation_name, operation_args[position], value)
                for position, value in enumerate(args)
            ]

        prepared = {}
        for key, value in args.items():
            arg = self._match_arg(operation_name, operation_args, key)
            if arg["name"] in prepared:
                raise OperationArgumentError(f"'{arg['name']}' was given more than once for '{operation_name}'")
            prepared[arg["name"]] = self._check_value(operation_name, arg, value)
        return prepared

    def _match_arg(self, operation_name: str, operation_args: list, key: str) -> dict:
        """Find the argument a name refers to, by its full normalised name or else a unique prefix of it"""
        wanted = normalise(key)
        settable_args = [arg for arg in operation_args if arg["type"] != "label"]

        matches = [arg for arg in settable_args if arg["name"] == key]
        if not matches:
            matches = [arg for arg in settable_args if normalise(arg["name"]) == wanted]
        if not matches and wanted:
            matches = [arg for arg in settable_args if normalise(arg["name"]).startswith(wanted)]

        names = {arg["name"] for arg in matches}
        if len(names) == 1 and len(matches) == 1:
            return matches[0]
        if len(names) == 1:
            raise OperationArgumentError(
                f"'{operation_name}' has more than one argument named '{matches[0]['name']}', "
                f"give its arguments by position instead. Its arguments are: {self._describe_arg_names(operation_args)}"
            )
        if matches:
            raise OperationArgumentError(
                f"'{key}' could refer to any of {sorted(names)} for '{operation_name}', use the full argument name"
            )
        raise OperationArgumentError(
            f"'{operation_name}' has no argument named '{key}'. "
            f"Its arguments are: {self._describe_arg_names(operation_args)}"
        )

    @staticmethod
    def _check_value(operation_name: str, arg: dict, value):
        """
        Reject or convert values that CyberChef would otherwise silently run with the wrong behaviour

        A plain string for an argument that needs a format is rejected, guessing the format gives wrong output. A
        number for an argument chosen from a list (e.g. SHA2's Size) becomes the matching option's string: CyberChef
        compares options as strings, so {"Size": 256} would otherwise run SHA-256 with SHA-512's 160 rounds.
        """
        if arg["type"] == "toggleString" and not (isinstance(value, dict) and {"option", "string"} <= value.keys()):
            raise OperationArgumentError(
                f"'{arg['name']}' of '{operation_name}' needs its format as well as its value, pass "
                f'{{"option": <format>, "string": <value>}} where the format is one of {arg["formats"]}, '
                f'e.g. {{"option": "{arg["formats"][0]}", "string": "..."}}'
            )
        if arg["type"] in ("option", "argSelector", "editableOption") and isinstance(value, (int, float)) \
                and not isinstance(value, bool):
            text = str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)
            # An editableOption takes any text, its options are only suggestions
            if arg["type"] == "editableOption" or text in arg["options"]:
                return text
            raise OperationArgumentError(
                f"'{arg['name']}' of '{operation_name}' must be one of {arg['options']}, got {value!r}"
            )
        return value

    @staticmethod
    def _describe_arg_names(operation_args: list) -> str:
        if not operation_args:
            return "none"
        return ", ".join(f"{position}: '{arg['name']}' ({arg['type']})" for position, arg in enumerate(operation_args))
