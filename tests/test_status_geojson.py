"""The status GeoJSON compiles state files written outside the orchestrator."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ops import freshness
from ops.freshness import LATE, Copy, Result
from services.network import state_task_orchestrator as orchestrator


class FreshnessInGeoJSONTestCase(unittest.TestCase):
    def test_freshness_state_lands_in_the_site_feature(self):
        late = Result("SiteA", "flux_slow", "SiteA_EC_flux", "2h")
        late.local = Copy(newest="2026-12-11 06:00")
        late.status = {"local_age": LATE}
        registry = mock.MagicMock()
        registry.names.return_value = ["SiteA", "SiteB"]
        registry.get_context.return_value.metadata = {
            "latitude": -35.0,
            "longitude": 148.0,
        }
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(orchestrator, "SITE_REGISTRY", registry),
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


if __name__ == "__main__":
    unittest.main()
