"""The database facts are local caches, refreshed only on request."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_subsystem_boundaries import _modules, imports

from facts import db_cache, paths

# The modules that query TERN's databases. Only the refresh may use them.
QUERY_MODULES = {"facts.site_metadata_repository", "facts.rdf_label_resolver"}
REFRESH = {"facts.db_cache", *QUERY_MODULES}

ROWS = [  # the vocabulary query: one row per (concept, ancestor)
    {"uri": "u:sonic", "label": "Sonics", "is_top_concept": "false",
     "broader": "u:top", "broader_chain": "u:top", "broader_chain_label": "Top"},
    {"uri": "u:csat", "label": "CSAT3B", "is_top_concept": "false",
     "broader": "u:sonic", "broader_chain": "u:sonic",
     "broader_chain_label": "Sonics"},
    {"uri": "u:csat", "label": "CSAT3B", "is_top_concept": "false",
     "broader": "u:sonic", "broader_chain": "u:top", "broader_chain_label": "Top"},
    {"uri": "u:top", "label": "Top", "is_top_concept": "true"},
]  # fmt: skip


class ShapeTestCase(unittest.TestCase):
    def test_numbers_are_decimal_text_without_float32_noise(self):
        shaped = db_cache.shape_site_metadata(
            {"S": {"tower_height": "13.69999980926514", "freq_hz": "10",
                   "latitude": "-22.2828", "soil": "10", "elevation": None}}
        )  # fmt: skip
        self.assertEqual(
            shaped["S"],
            {"tower_height": "13.7", "freq_hz": "10.0", "latitude": "-22.2828",
             "soil": "10", "elevation": None},
        )  # fmt: skip

    def test_long_coordinates_keep_their_digits(self):
        shaped = db_cache.shape_site_metadata({"S": {"longitude": "152.87261234"}})
        self.assertEqual(shaped["S"]["longitude"], "152.87261234")

    def test_vocab_keeps_one_record_per_concept_with_direct_parents(self):
        concepts = db_cache.shape_instrument_vocab(ROWS)
        self.assertEqual([c["uri"] for c in concepts], ["u:sonic", "u:csat", "u:top"])
        csat = concepts[1]
        self.assertEqual(csat["broader"], ["u:sonic"])
        self.assertEqual(csat["broader_label"], ["Sonics"])
        self.assertTrue(concepts[2]["top"])

    def test_diff_reports_added_removed_and_changed_fields(self):
        diff = db_cache.diff_records(
            "x", {"A": {"f": "1"}, "B": {"f": "1"}}, {"A": {"f": "2"}, "C": {}}
        )
        self.assertEqual((diff.added, diff.removed), (["C"], ["B"]))
        self.assertEqual(diff.changed, {"A": {"f": ("1", "2")}})
        self.assertIn("  + ... and 1 more", diff.lines(limit=0))


class RefreshTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        (self.dir / "site_metadata.yml").write_text("A:\n  freq_hz: '10.0'\n")
        self.fetch = mock.patch.multiple(
            db_cache,
            fetch_site_metadata=mock.Mock(return_value={"A": {"freq_hz": "20.0"}}),
            fetch_instrument_vocab=mock.Mock(
                return_value=db_cache.shape_instrument_vocab(ROWS)
            ),
        )

    def test_a_dry_run_writes_nothing(self):
        before = sorted(p.name for p in self.dir.iterdir())
        with self.fetch:
            diffs = db_cache.refresh(config_dir=self.dir)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), before)
        self.assertEqual(diffs[0].changed, {"A": {"freq_hz": ("10.0", "20.0")}})
        self.assertEqual(len(diffs[1].added), 3)

    def test_a_write_replaces_the_caches_and_records_the_refresh(self):
        with self.fetch:
            db_cache.refresh(write=True, config_dir=self.dir)
            again = db_cache.refresh(config_dir=self.dir)
        self.assertTrue(all(d.empty for d in again))
        vocab = db_cache.load_instrument_vocab(self.dir)
        self.assertEqual(len(vocab), 3)
        record = db_cache.load_refresh_record(self.dir)
        self.assertEqual(sorted(record), ["instrument_vocab", "site_metadata"])

    def test_a_write_keeps_the_file_mode(self):
        (self.dir / "site_metadata.yml").chmod(0o640)
        with self.fetch:
            db_cache.refresh(write=True, config_dir=self.dir)
        self.assertEqual((self.dir / "site_metadata.yml").stat().st_mode & 0o777, 0o640)
        self.assertEqual(
            (self.dir / "instrument_vocab.json").stat().st_mode & 0o777, 0o664
        )

    def test_an_outage_part_way_writes_nothing(self):
        with (
            self.fetch,
            mock.patch.object(
                db_cache, "fetch_instrument_vocab", side_effect=ConnectionError
            ),
            self.assertRaises(ConnectionError),
        ):
            db_cache.refresh(write=True, config_dir=self.dir)
        self.assertIn("'10.0'", (self.dir / "site_metadata.yml").read_text())
        self.assertFalse((self.dir / "facts_cache.yml").exists())

    def test_a_missing_vocab_cache_says_how_to_refresh(self):
        with self.assertRaisesRegex(db_cache.CacheMissingError, "refresh_facts_cache"):
            db_cache.load_instrument_vocab(self.dir)


class NoLiveQueriesTestCase(unittest.TestCase):
    def test_only_the_refresh_imports_the_query_modules(self):
        found = [
            (m, target)
            for m, p in _modules()
            if m not in REFRESH
            for _, target in imports(p.read_text())
            if target in QUERY_MODULES
        ]
        self.assertEqual(found, [])

    def test_the_caches_are_in_place(self):
        vocab = json.loads(
            (paths.CONFIG_PATH / "instrument_vocab.json").read_text(encoding="utf-8")
        )
        self.assertTrue(vocab)
        record = db_cache.load_refresh_record()
        self.assertIn("instrument_vocab", record)


if __name__ == "__main__":
    unittest.main()
