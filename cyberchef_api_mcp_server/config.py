#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Server settings, read from environment variables when the server starts"""

    # Base URL of the CyberChef API (a CyberChef-server instance)
    api_url: str = "http://localhost:3000"
    # Seconds to wait for the CyberChef API, intensive magic operations can take a while
    timeout: float = 60.0
    # Longest output value to return, longer output is truncated so it does not flood the model's context
    max_output_chars: int = 20000
    # Most batch items baked at once, to share a CyberChef API politely
    batch_concurrency: int = 4

    @classmethod
    def from_env(cls) -> "Settings":
        """
        Read settings from the CYBERCHEF_* environment variables, using the defaults for any that are not set

        :raises ValueError: if a variable is set to an invalid value
        """
        defaults = cls()
        api_url = os.getenv("CYBERCHEF_API_URL", defaults.api_url).strip()
        if not api_url.startswith(("http://", "https://")):
            raise ValueError(f"CYBERCHEF_API_URL must be an http:// or https:// URL, got '{api_url}'")

        return cls(
            api_url=api_url.rstrip("/"),
            timeout=_positive("CYBERCHEF_API_TIMEOUT", float, defaults.timeout),
            max_output_chars=_positive("CYBERCHEF_MAX_OUTPUT_CHARS", int, defaults.max_output_chars),
            batch_concurrency=_positive("CYBERCHEF_BATCH_CONCURRENCY", int, defaults.batch_concurrency),
        )


def _positive(name: str, convert: type, default):
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    try:
        converted = convert(value)
    except ValueError:
        kind = "whole number" if convert is int else "number"
        raise ValueError(f"{name} must be a {kind}, got '{value}'") from None
    if converted <= 0:
        raise ValueError(f"{name} must be greater than 0, got '{value}'")
    return converted
