import json
import unittest

import validate_compatibility as compat


class CompatibilityVectorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.corpus = json.loads(compat.CORPUS.read_text())

    def test_corpus_schema_contract_and_all_fixtures(self):
        self.assertIn("stremio-standard", compat.validate_corpus(self.corpus))
        for fixture in self.corpus["fixtures"]:
            output, _ = compat.run_fixture(fixture)
            self.assertEqual(output, fixture["expected"])

    def test_standard_consumer_ignores_den_extensions(self):
        vectors = json.loads((compat.ROOT / "vectors/stremio-compat-v1.json").read_text())
        addon = vectors["addons"][0]
        self.assertNotIn("denReadResources", compat.keep(addon["manifest"], compat.MANIFEST_FIELDS))
        stream = next(route for route in addon["routes"] if route["resource"] == "stream")
        projected = compat.standard_response("stream", stream["response"])
        self.assertEqual(projected, stream["standardExpected"])
        self.assertNotIn("denSource", projected["streams"][0])
        self.assertNotIn("denSourcePresentation", projected)

    def test_custom_identity_events_and_source_levels(self):
        actual, states = compat.run_stremio(compat.ROOT / "vectors/stremio-compat-v1.json")
        self.assertEqual(actual["events"], 2)
        self.assertEqual(states["source.futureLocator"], "declared")
        self.assertEqual(states["source.externalUrl"], "recognized")
        self.assertEqual(states["source.infoHash"], "executable")
        self.assertEqual(states["source.url-with-den-extension"], "tested")

    def test_tested_matrix_rows_require_end_to_end_evidence(self):
        broken = json.loads(json.dumps(self.corpus))
        fixture = next(item for item in broken["fixtures"] if item["id"] == "stremio-standard-v1")
        fixture["evidence"] = "executable"
        with self.assertRaises(AssertionError):
            compat.validate_corpus(broken)


if __name__ == "__main__":
    unittest.main()
