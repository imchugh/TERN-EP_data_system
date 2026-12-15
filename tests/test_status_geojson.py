"""The status GeoJSON compiles state files written outside the orchestrator."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from oversight import freshness
from oversight import state_task_orchestrator as orchestrator
from oversight.freshness import LATE, Copy, Result
from oversight.network_state_common import (
    load_network_state,
    load_state,
    network_sites,
    site_coordinates,
)


class FreshnessInGeoJSONTestCase(unittest.TestCase):
    def test_freshness_state_lands_in_the_site_feature(self):
        late = Result("SiteA", "flux_slow", "SiteA_EC_flux", "2h")
        late.local = Copy(newest="2026-12-11 06:00")
        late.status = {"local_age": LATE}
        location = {"latitude": -35.0, "longitude": 148.0}
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(
                orchestrator, "pipeline_sites", return_value=["SiteA", "SiteB"]
            ),
            mock.patch.object(orchestrator, "site_metadata", return_value=location),
        ):
            freshness.write_state([late], Path(tmp))
            orchestrator.compile_geojson(state_dir=Path(tmp))
            geojson = json.loads((Path(tmp) / "network_state.json").read_text())

        features = {f["id"]: f for f in geojson["features"]}
        site = features["SiteA"]["properties"]["freshness"]
        self.assertEqual(site["worst"], LATE)
        self.assertEqual(site["tables"][0]["name"], "SiteA_EC_flux")
        self.assertNotIn("freshness", features["SiteB"]["properties"])

    def test_external_state_is_compiled_but_not_run(self):
        self.assertIn("freshness", orchestrator.state_names())
        self.assertNotIn(
            "freshness", [s["task_name"] for s in orchestrator.STATE_TASK_SPECS]
        )


class ReportsReadTheGeoJSONTestCase(unittest.TestCase):
    """The reports' loader gives back each task's state file through the GeoJSON."""

    def test_load_state_round_trips_through_the_geojson(self):
        location = {"latitude": -35.0, "longitude": 148.0}
        results = {"SiteA": {"pct": 1.0}, "SiteB": {"error": "boom"}}
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(
                orchestrator, "pipeline_sites", return_value=["SiteA", "SiteB"]
            ),
            mock.patch.object(orchestrator, "site_metadata", return_value=location),
        ):
            state_dir = Path(tmp)
            orchestrator.write_state(results, "missing_data", state_dir=state_dir)
            written = json.loads((state_dir / "missing_data.json").read_text())
            orchestrator.compile_geojson(state_dir=state_dir)
            loaded = load_state(state_dir, "missing_data")
            absent = load_state(state_dir, "logger_status")
            geojson = load_network_state(state_dir)

        self.assertEqual(loaded, written)
        self.assertIsNone(absent)
        self.assertEqual(network_sites(geojson), ["SiteA", "SiteB"])
        self.assertEqual(site_coordinates(geojson)["SiteA"], (148.0, -35.0))

    def test_no_geojson_means_no_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(load_state(Path(tmp), "missing_data"))


if __name__ == "__main__":
    unittest.main()
