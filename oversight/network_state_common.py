"""Shared read-only helpers for the network-state HTML report tools.

The reports read only the status GeoJSON (``network_state.json``, written by
``oversight/state_task_orchestrator.py``'s ``compile_geojson``): its features
give the sites and their map positions, each feature's properties every
task's result for that site, and ``metadata.sources`` when each task's
results were produced.

Both `network_health_matrix.py` (metric-group heatmap) and
`logger_status_report.py` (point-in-time logger snapshot) render from the
same per-task state JSON files written by
`oversight/state_task_orchestrator.py`. This module holds the pure
state-loading/eligibility logic shared between them; each tool still renders
its own self-contained HTML page.
"""

import json
from pathlib import Path

STATE_NA = "na"
STATE_NO_DATA = "no_data"
STATE_ERROR = "error"

# Proof-of-concept: same base URL for every site (per-site parameterisation
# deferred). Points at the per-site Grafana dashboard used for historical
# time-series deep-dives; the report tools are the fast "what's wrong now"
# triage view.
GRAFANA_URL = "https://grafana.tern.org.au/d/gwtlbc4/flux-data-dashboard"


GEOJSON_NAME = "network_state.json"


def default_state_dir() -> Path:
    """The network state folder (``paths.yml`` network/state)."""
    from facts import paths

    return paths.get_local_stream_path(resource="network", stream="state")


def load_network_state(state_dir: Path) -> dict | None:
    """Read the status GeoJSON from state_dir, or None if missing/unparsable."""
    path = state_dir / GEOJSON_NAME
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def load_state(state_dir: Path, task_name: str) -> dict | None:
    """One task's results from the status GeoJSON, as ``{updated_at, sites}``.

    None if the GeoJSON is missing or unparsable, or holds no results for the
    task (its state file was missing when the GeoJSON was compiled).
    """
    geojson = load_network_state(state_dir)
    if geojson is None:
        return None
    sources = geojson.get("metadata", {}).get("sources", {})
    if task_name not in sources:
        return None
    return {
        "updated_at": sources[task_name],
        "sites": {
            feature["id"]: feature["properties"][task_name]
            for feature in geojson.get("features", [])
            if task_name in feature.get("properties", {})
        },
    }


def network_sites(geojson: dict) -> list[str]:
    """The sites of the status GeoJSON, in its order."""
    return [feature["id"] for feature in geojson.get("features", [])]


def site_coordinates(geojson: dict) -> dict[str, tuple[float, float]]:
    """Each site's (lon, lat) from the status GeoJSON."""
    return {
        feature["id"]: tuple(float(c) for c in feature["geometry"]["coordinates"])
        for feature in geojson.get("features", [])
    }


def row_state(eligible: bool, result: dict | None) -> str | None:
    """Return row state ('na'/'no_data'/'error'), or None if 'ok' (caller proceeds)."""
    if not eligible:
        return STATE_NA
    if result is None:
        return STATE_NO_DATA
    if result.get("error"):
        return STATE_ERROR
    return None


def uniform_row(
    columns: list[str], state: str, error: str | None = None
) -> dict[str, dict]:
    """Fill every column for a site with the same na/no_data/error cell."""
    cell = {"state": state}
    if error:
        cell["error"] = error
    return {col: dict(cell) for col in columns}
