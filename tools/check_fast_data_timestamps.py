"""Alias kept for one release: this module moved on 2026-12-15.

The old path resolves to the same module object as NEW, so patching either
name patches both, and ``python -m`` on the old path runs the new module.
Nothing in this repo may import the old path
(tests/test_subsystem_boundaries.py).
"""

import importlib
import runpy
import sys

NEW = "oversight.check_fast_data_timestamps"

if __name__ == "__main__":
    runpy.run_module(NEW, run_name="__main__", alter_sys=True)
else:
    sys.modules[__name__] = importlib.import_module(NEW)
