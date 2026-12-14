"""Import rules between the system's subsystems.

Design note: "System architecture: subsystems and responsibilities"
(Claude Doc, https://claude.ai/artifact/TSkXwiZ5nzJdJrTTzD8Tav).
Dependencies run one way, from people and schedules down to facts:

    library        fluxtools and shared helpers  -> library
    facts          what exists, where, how       -> facts, library
    logistics      data IO, device management    -> logistics, facts, library
    oversight      read-only checks and reports  -> oversight, facts, library
    orchestration  scheduling and wiring         -> everything
    ui             interactive supervision       -> ui, orchestration, facts, library

fluxcore sits outside this repo: anything may import its modules and
utilities, but only orchestration may run processing (fluxcore's builders
and runners, or anything under fluxcore.orchestration).

Modules are mapped by their CURRENT paths, since the subsystem packages
don't exist yet. As modules move, update SUBSYSTEMS. A module this map
doesn't cover fails the test, so new code gets placed on purpose.
KNOWN_EXCEPTIONS lists today's breaks, each with the step that removes it;
an exception that no longer occurs also fails, so the list can only shrink.

Every import statement counts, including those inside functions.
"""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_TOPS = {
    "facts",
    "fluxtools",
    "infrastructure",
    "ops",
    "orchestration",
    "oversight",
    "run",
    "services",
    "tasks",
    "tools",
    "ui",
}

# Old path -> new path of each moved module. The old path is an alias kept
# for one release (for copies of this repo elsewhere); nothing here may
# import it.
MOVED = {
    # 2026-12-15, step 2
    "infrastructure.config_loader": "facts.config_loader",
    "infrastructure.credentials": "facts.credentials",
    "infrastructure.paths": "facts.paths",
    "infrastructure.site_aliases": "facts.site_aliases",
    "ops.devices": "facts.devices",
    "ops.inventory": "facts.inventory",
    "services.metadata.instrument_registry": "facts.instrument_registry",
    "services.metadata.instrument_validation_cache": (
        "facts.instrument_validation_cache"
    ),
    "services.metadata.rdf_label_resolver": "facts.rdf_label_resolver",
    "services.metadata.site_metadata_repository": "facts.site_metadata_repository",
    # 2026-12-15, step 4
    "ops.freshness": "oversight.freshness",
    "infrastructure.connections": "oversight.connections",
    "orchestration.legacy_network_status": "oversight.legacy_network_status",
    "services.network.connectivity": "oversight.connectivity",
    "services.network.data_monitor": "oversight.data_monitor",
    "services.network.logger_monitor": "oversight.logger_monitor",
    "services.network.logger_monitor_by_file": "oversight.logger_monitor_by_file",
    "services.network.nc_monitor": "oversight.nc_monitor",
    "services.network.state_task_orchestrator": "oversight.state_task_orchestrator",
    "tools.check_fast_data_timestamps": "oversight.check_fast_data_timestamps",
    "tools.logger_status_report": "oversight.logger_status_report",
    "tools.network_gaps_report": "oversight.network_gaps_report",
    "tools.network_health_matrix": "oversight.network_health_matrix",
    "tools.network_state_common": "oversight.network_state_common",
}

# Top-level folders with Python files that are not part of the system.
NOT_SCANNED = {"tests"}

# Module path prefix -> subsystem. The longest matching prefix wins.
SUBSYSTEMS = {
    # aliases of moved modules: the subsystem they moved to
    **{old: new.split(".")[0] for old, new in MOVED.items()},
    # library: shared helpers with no subsystem of their own
    "fluxtools": "library",
    "infrastructure.external_io": "library",
    # transport clients: logistics moves data with them, oversight reads with them
    "infrastructure.logger_functions": "library",  # logger HTTP API
    "infrastructure.rclone_transfer": "library",  # UQRDM and other remotes
    "infrastructure.parallel_executor": "library",
    "infrastructure.safe_ops": "library",
    # facts: what exists, where it lives, how it is configured
    "facts": "facts",
    "tools.audit_instrument_names": "facts",
    "tools.refresh_facts_cache": "facts",
    "tools.site_connections": "facts",
    # logistics: data IO and device management
    "infrastructure.read_cs_files": "logistics",
    "infrastructure.tob_codec": "logistics",
    "services.network.tob_file_processor": "logistics",
    # oversight: read-only checks and the reports built from them
    "oversight": "oversight",
    # orchestration: scheduling, wiring and the TERN adapter
    "orchestration": "orchestration",  # build_runner, site_runner, profile, RTMC
    "run": "orchestration",
    "services.data.profile_loader": "orchestration",  # profile: to a sibling package
    "services.metadata.L2_config_loader": "orchestration",
    "services.metadata.L3_config_loader": "orchestration",
    "services.metadata.runtime_config_loader": "orchestration",
    "services.metadata.site_registry": "orchestration",  # the processing view
    "tasks": "orchestration",
    "tools.draft_L3_met_series": "orchestration",  # one-off config drafting
    "tools.draft_L3_soil_arrays": "orchestration",
    "tools.seed_inventory": "orchestration",  # one-off inventory seeding
    "tools.task_status_matrix": "orchestration",
    # interactive supervision
    "ui": "ui",
}

ALLOWED = {
    "library": {"library"},
    "facts": {"facts", "library"},
    "logistics": {"logistics", "facts", "library"},
    "oversight": {"oversight", "facts", "library"},
    "orchestration": {
        "library",
        "facts",
        "logistics",
        "oversight",
        "orchestration",
        "ui",
    },
    "ui": {"ui", "orchestration", "facts", "library"},
}

# fluxcore names that run processing; only orchestration may import them.
FLUXCORE_PROCESSING_PREFIXES = ("build_L", "build_dataframe", "build_dataset", "run_")

# (importing module, imported module or fluxcore name) -> why, and what removes it.
KNOWN_EXCEPTIONS = {
    ("oversight.state_task_orchestrator", "services.metadata.site_registry"): (
        "site contexts for data_monitor's tasks; read the L1 Zarr store instead "
        "(data_monitor step)"
    ),
    ("oversight.data_monitor", "fluxcore:build_dataframe_from_context"): (
        "oversight runs processing; read the L1 Zarr store instead (data_monitor step)"
    ),
}


def _module_name(path: Path) -> str:
    parts = path.relative_to(ROOT).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _is_module(dotted: str) -> bool:
    p = ROOT.joinpath(*dotted.split("."))
    return p.with_suffix(".py").exists() or (p / "__init__.py").exists()


def subsystem(module: str) -> str | None:
    """The subsystem of a first-party module, by longest prefix; None if unmapped."""
    match = max(
        (k for k in SUBSYSTEMS if module == k or module.startswith(k + ".")),
        key=len,
        default=None,
    )
    return SUBSYSTEMS[match] if match else None


def imports(source: str) -> list[tuple[int, str]]:
    """(line, target) per import: a first-party module, or 'fluxcore:<name>'."""
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            targets = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if node.module == "fluxcore":
                targets = [f"fluxcore:{a.name}" for a in node.names]
            else:
                # `from pkg import mod` imports the module pkg.mod
                targets = [
                    f"{node.module}.{a.name}"
                    if _is_module(f"{node.module}.{a.name}")
                    else node.module
                    for a in node.names
                ]
        else:
            continue
        out += [(node.lineno, t) for t in targets]
    return out


def violations(module: str, source: str) -> list[tuple[str, str, str]]:
    """(module, target, reason) for each import that breaks the rules."""
    own = subsystem(module)
    found = []
    for _, target in imports(source):
        if target.startswith("fluxcore"):
            runs = target.startswith("fluxcore.orchestration") or target.split(":")[
                -1
            ].startswith(FLUXCORE_PROCESSING_PREFIXES)
            if runs and own != "orchestration":
                found.append((module, target, f"{own} runs fluxcore processing"))
            continue
        if target.split(".")[0] not in LOCAL_TOPS:
            continue
        theirs = subsystem(target)
        if theirs and theirs not in ALLOWED[own]:
            found.append((module, target, f"{own} imports {theirs}"))
    return found


def _modules() -> list[tuple[str, Path]]:
    out = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if rel.parts[0] not in LOCAL_TOPS and rel.stem not in LOCAL_TOPS:
            continue
        if path.name == "__init__.py" and not imports(path.read_text()):
            continue  # empty package markers belong to no subsystem
        out.append((_module_name(path), path))
    return out


class SubsystemBoundaryTestCase(unittest.TestCase):
    def test_every_top_level_package_is_scanned(self):
        tops = {
            p.relative_to(ROOT).parts[0]
            for p in ROOT.rglob("*.py")
            if not any(part.startswith(".") for part in p.relative_to(ROOT).parts)
        }
        tops = {t.removesuffix(".py") for t in tops}
        unscanned = sorted(tops - LOCAL_TOPS - NOT_SCANNED)
        self.assertEqual(unscanned, [], "add these to LOCAL_TOPS or NOT_SCANNED")

    def test_every_module_is_placed(self):
        unplaced = [m for m, _ in _modules() if subsystem(m) is None]
        self.assertEqual(unplaced, [], "add these to SUBSYSTEMS")

    def test_imports_follow_the_dependency_rules(self):
        found = [v for m, p in _modules() for v in violations(m, p.read_text())]
        new = [v for v in found if (v[0], v[1]) not in KNOWN_EXCEPTIONS]
        self.assertEqual(new, [])

    def test_known_exceptions_still_occur(self):
        found = {
            (v[0], v[1]) for m, p in _modules() for v in violations(m, p.read_text())
        }
        stale = [k for k in KNOWN_EXCEPTIONS if k not in found]
        self.assertEqual(stale, [], "fixed: remove these from KNOWN_EXCEPTIONS")

    def test_the_check_catches_violations(self):
        source = (
            "def f():\n"
            "    from services.metadata import site_registry\n"
            "from fluxcore import build_L1_zarr, SiteContext\n"
            "from infrastructure import tob_codec\n"
            "from facts import paths\n"
            "import fluxtools.file_io\n"
        )
        found = violations("oversight.freshness", source)
        self.assertEqual(
            sorted(t for _, t, _ in found),
            [
                "fluxcore:build_L1_zarr",
                "infrastructure.tob_codec",
                "services.metadata.site_registry",
            ],
        )
        self.assertEqual(violations("tasks.build_tasks", source), [])

    def test_nothing_imports_a_moved_path(self):
        found = [
            (m, target)
            for m, p in _modules()
            for _, target in imports(p.read_text())
            if target in MOVED
        ]
        self.assertEqual(found, [], "import these from their new paths (MOVED)")

    def test_moved_paths_alias_their_new_modules(self):
        import importlib

        for old, new in MOVED.items():
            with self.subTest(old=old):
                self.assertIs(
                    importlib.import_module(old), importlib.import_module(new)
                )


if __name__ == "__main__":
    unittest.main()
