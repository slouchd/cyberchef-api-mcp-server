#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import pytest


@pytest.fixture
def anyio_backend():
    return "asyncio"
