"""The knowledge graph field catalogue and the queries built from it (offline)."""

import unittest
from unittest import mock

from facts import site_metadata_repository as repo

T1 = "https://w3id.org/tern/resources/t1"
T2 = "https://w3id.org/tern/resources/t2"


def rows(*triples):
    return [{"tower": t, "field": f, "value": v} for t, f, v in triples]


class CatalogueTestCase(unittest.TestCase):
    def test_every_field_names_a_known_node_and_kind(self):
        for name, spec in repo.FIELDS.items():
            self.assertIn(spec.node, repo.NODES, name)
            self.assertIn(spec.kind, repo.KINDS, name)
            self.assertEqual(spec.kind == "node", not spec.uri, name)

    def test_no_two_fields_read_the_same_entry(self):
        entries = [(s.node, s.kind, s.uri) for s in repo.FIELDS.values()]
        self.assertEqual(len(entries), len(set(entries)))

    def test_fields_on_a_node(self):
        self.assertIn("flux_measurement_height", repo.fields_on("deployment"))
        self.assertIn("sonic_irga_separation_azimuth", repo.fields_on("sensor"))
        with self.assertRaises(ValueError):
            repo.fields_on("nowhere")

    def test_unknown_field_is_refused_before_querying(self):
        with mock.patch.object(repo, "run_sparql") as run:
            with self.assertRaises(repo.UnknownFieldError):
                repo.get_fields(["latitude", "not_a_field"])
        run.assert_not_called()


class NodesTestCase(unittest.TestCase):
    def test_list_nodes_describes_every_node_and_its_fields(self):
        nodes = {n["node"]: n for n in repo.list_nodes()}
        self.assertEqual(list(nodes), list(repo.NODES))
        self.assertIsNone(nodes["tower"]["link"])
        self.assertTrue(nodes["deployment"]["inbound"])
        self.assertIn("flux_measurement_height", nodes["deployment"]["fields"])
        self.assertTrue(all(n["description"] for n in nodes.values()))

    def test_node_reach_follows_link_direction(self):
        self.assertEqual(repo.NODES["tower"].reach("?n"), "")
        self.assertTrue(repo.NODES["sensor"].reach("?n").startswith("?tower <"))
        self.assertTrue(repo.NODES["deployment"].reach("?n").endswith("> ?tower ."))

    def test_discovered_links_are_classified(self):
        hosts = repo.NODES["sensor"].link
        result = [
            {"direction": "out", "link": hosts, "n_towers": "49"},
            {"direction": "out", "link": f"{repo.TERN}technician", "n_towers": "35"},
            {"direction": "out", "link": f"{repo.TERN}hasAttribute", "n_towers": "68"},
            {"direction": "in", "link": "u:somethingNew", "n_towers": "3"},
        ]
        with mock.patch.object(repo, "run_sparql", return_value=result):
            links = repo.discover_nodes()
        self.assertEqual(
            [link["catalogued"] for link in links],
            [None, "entries", "node:sensor", "field:technician"],
        )
        self.assertEqual(links[0]["n_towers"], 3)


class QueryTestCase(unittest.TestCase):
    def test_each_field_is_its_own_union_branch(self):
        query = repo.build_fields_query(
            ["latitude", "flux_measurement_height"], required=["fluxnet_id"]
        )
        self.assertEqual(query.count("UNION"), 2)  # label + 2 fields
        self.assertIn("ssn/deployedOnPlatform> ?tower", query)
        self.assertIn("fluxnetID> ?required0 .", query)
        self.assertIn("FILTER NOT EXISTS", query)

    def test_decommissioned_towers_on_request(self):
        query = repo.build_fields_query(["latitude"], current_only=False)
        self.assertNotIn("dateDecommissioned", query)


class GetFieldsTestCase(unittest.TestCase):
    def fetch(self, result, *args, **kwargs):
        with mock.patch.object(repo, "run_sparql", return_value=result):
            return repo.get_fields(*args, **kwargs)

    def test_records_are_keyed_by_site_in_the_order_asked(self):
        result = self.fetch(
            rows(
                (T1, "label", "Wombat Forest 2 Flux Station"),
                (T1, "latitude", "-37.4"),
                (T1, "canopy_height", "25"),
                (T2, "label", "Gingin Flux Station"),
                (T2, "canopy_height", "4.8"),
            ),
            ["canopy_height", "latitude"],
        )
        self.assertEqual(list(result), ["Gingin", "WombatForest"])
        self.assertEqual(list(result["WombatForest"]), ["canopy_height", "latitude"])
        self.assertEqual(result["Gingin"], {"canopy_height": "4.8"})

    def test_a_single_name_and_several_values(self):
        result = self.fetch(
            rows(
                (T1, "label", "Gingin Flux Station"),
                (T1, "collaborator", "a"),
                (T1, "collaborator", "b"),
                (T1, "collaborator", "a"),
            ),
            "collaborator",
        )
        self.assertEqual(result["Gingin"], {"collaborator": ["a", "b"]})

    def test_sites_filter_and_graph_labels(self):
        triples = rows(
            (T1, "label", "Gingin Flux Station"),
            (T2, "label", "Whroo Flux Station"),
        )
        self.assertEqual(list(self.fetch(triples, [], sites=["Whroo"])), ["Whroo"])
        self.assertEqual(
            list(self.fetch(triples, [], format_site_names=False)),
            ["Gingin Flux Station", "Whroo Flux Station"],
        )

    def test_two_towers_with_one_site_name_is_an_error(self):
        with self.assertRaises(ValueError):
            self.fetch(
                rows(
                    (T1, "label", "Samford Ecological Research Facility Flux Station"),
                    (
                        T2,
                        "label",
                        "Samford Ecological Research Facility 2 Flux Station",
                    ),
                ),
                [],
            )


class GetSiteTestCase(unittest.TestCase):
    def test_catalogued_fields_for_one_site(self):
        result = rows(
            (T1, "label", "Gingin Flux Station"),
            (T1, "latitude", "-31.4"),
            (T2, "label", "Whroo Flux Station"),
            (T2, "latitude", "-36.7"),
        )
        with mock.patch.object(repo, "run_sparql", return_value=result) as run:
            self.assertEqual(
                repo.get_site("Whroo"),
                {"label": "Whroo Flux Station", "latitude": "-36.7"},
            )
        query = run.call_args.args[0]
        self.assertIn("flux_measurement_height", query)  # every field asked for

    def test_all_entries_grouped_by_node(self):
        def entries(node, sites, current_only):
            return {"Whroo": {"x": node}} if node in ("tower", "sensor") else {}

        with mock.patch.object(repo, "get_node_entries", side_effect=entries):
            result = repo.get_site("Whroo", all_entries=True)
        self.assertEqual(list(result), list(repo.NODES))
        self.assertEqual(result["sensor"], {"x": "sensor"})
        self.assertEqual(result["site"], {})

    def test_unknown_site_is_an_error(self):
        result = rows((T1, "label", "Gingin Flux Station"))
        with mock.patch.object(repo, "run_sparql", return_value=result):
            with self.assertRaisesRegex(KeyError, "current_only=False"):
                repo.get_site("Nowhere")
        with mock.patch.object(repo, "get_node_entries", return_value={}):
            with self.assertRaises(KeyError):
                repo.get_site("Nowhere", all_entries=True, current_only=False)


if __name__ == "__main__":
    unittest.main()
