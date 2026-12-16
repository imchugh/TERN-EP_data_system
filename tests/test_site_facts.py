"""TERN's site facts converted to fluxcore's terms (services/metadata/site_facts)."""

import unittest

from fluxcore import SiteMetadata

from services.metadata import site_facts

RECORD = {
    "site_name": "S",
    "latitude": "-34.0",
    "longitude": "140.7",
    "time_step": "30.0",
    "freq_hz": "10.0",
    "date_commissioned": "2010-01-01",
    "soil_bulk_density": "1500.0",
    "soil_organic_matter": "2.5",
    "sonic_irga_horizontal_separation": "0.2",
    "sonic_irga_separation_azimuth": "90.0",
    "sonic_irga_vertical_separation": "-0.03",
}


class SeparationTestCase(unittest.TestCase):
    def assertSeparation(self, sep, north, east, vertical):
        self.assertAlmostEqual(sep.north, north)
        self.assertAlmostEqual(sep.east, east)
        self.assertAlmostEqual(sep.vertical, vertical)

    def test_bearing_is_from_sonic_to_irga_clockwise_from_north(self):
        self.assertSeparation(site_facts.irga_separation(0.2, 0, 0), 0.2, 0, 0)
        self.assertSeparation(site_facts.irga_separation(0.2, 90, 0), 0, 0.2, 0)
        self.assertSeparation(site_facts.irga_separation(0.2, 180, 0), -0.2, 0, 0)
        self.assertSeparation(site_facts.irga_separation(0.2, 270, 0.1), 0, -0.2, 0.1)

    def test_zero_distance_is_zero_whatever_the_bearing(self):
        sep = site_facts.irga_separation(0.0, 228.0, 0.0)
        self.assertEqual((sep.north, sep.east, sep.vertical), (0.0, 0.0, 0.0))

    def test_from_site_metadata(self):
        sep = site_facts.site_irga_separation(SiteMetadata(RECORD))
        self.assertSeparation(sep, 0, 0.2, -0.03)

    def test_none_when_not_recorded_or_partly_recorded(self):
        bare = {k: v for k, v in RECORD.items() if "sonic_irga" not in k}
        self.assertIsNone(site_facts.site_irga_separation(SiteMetadata(bare)))
        partial = {**bare, "sonic_irga_horizontal_separation": "0.2"}
        with self.assertLogs("services.metadata.site_facts", level="WARNING"):
            self.assertIsNone(site_facts.site_irga_separation(SiteMetadata(partial)))


class MetadataTestCase(unittest.TestCase):
    def test_organic_matter_percent_becomes_a_mass_fraction(self):
        meta = site_facts.processing_metadata(SiteMetadata(RECORD))
        self.assertAlmostEqual(meta.soil_organic_content, 0.025)
        self.assertEqual(meta.soil_bulk_density, 1500.0)
        for name in site_facts.TRANSLATED:
            self.assertNotIn(name, meta)

    def test_other_fields_keep_their_types_without_warnings(self):
        with self.assertNoLogs(level="WARNING"):
            meta = site_facts.processing_metadata(SiteMetadata(RECORD))
        self.assertEqual(meta.date_commissioned.year, 2010)
        self.assertEqual(meta.time_step, 30)

    def test_absent_soil_stays_absent(self):
        bare = {k: v for k, v in RECORD.items() if not k.startswith("soil")}
        meta = site_facts.processing_metadata(SiteMetadata(bare))
        self.assertNotIn("soil_organic_content", meta)
        self.assertNotIn("soil_bulk_density", meta)


if __name__ == "__main__":
    unittest.main()
