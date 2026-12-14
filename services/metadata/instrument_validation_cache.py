"""Moved to ``facts.instrument_validation_cache`` (2026-12-15). This alias goes after one release.

The old import path resolves to the same module object, so patching either
name patches both. Nothing in this repo may import the old path
(tests/test_subsystem_boundaries.py).
"""

import importlib
import sys

sys.modules[__name__] = importlib.import_module("facts.instrument_validation_cache")
