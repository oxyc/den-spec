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

    def test_den_manifests_reduce_to_the_pinned_standard_manifest(self):
        vectors = json.loads((compat.ROOT / "vectors/stremio-compat-v1.json").read_text())
        cases = {case["id"]: case for case in vectors["denManifests"]}
        self.assertEqual(set(cases), {"den-atlas", "den-hearth"})
        for case in cases.values():
            projected = compat.standard_manifest(case["manifest"])
            self.assertFalse(any(key.startswith("den") for key in projected))
        atlas = compat.standard_manifest(cases["den-atlas"]["manifest"])
        self.assertFalse(any({"heading", "denProviderId", "denProviderIds"} & set(catalog)
                             for catalog in atlas["catalogs"]))
        hearth = cases["den-hearth"]["manifest"]
        self.assertEqual(hearth["id"], "com.den.hearth")
        self.assertTrue(all(isinstance(item, dict) for item in hearth["resources"]))

    def test_den_manifest_runner_refuses_drift(self):
        vectors = json.loads((compat.ROOT / "vectors/stremio-compat-v1.json").read_text())
        case = next(item for item in vectors["denManifests"] if item["id"] == "den-atlas")
        no_description = json.loads(json.dumps(case))
        del no_description["manifest"]["description"], no_description["standardExpected"]["description"]
        unprefixed = json.loads(json.dumps(case))
        unprefixed["manifest"]["atlasOnly"] = True
        leaked = json.loads(json.dumps(case))
        leaked["standardExpected"]["catalogs"][1]["denProviderId"] = 9001
        for broken in (no_description, unprefixed, leaked):
            with self.assertRaises(AssertionError):
                compat.run_den_manifest(broken)

    def test_custom_identity_events_and_source_levels(self):
        actual, states = compat.run_stremio(compat.ROOT / "vectors/stremio-compat-v1.json")
        self.assertEqual(actual["events"], 2)
        self.assertEqual(states["source.futureLocator"], "declared")
        self.assertEqual(states["source.externalUrl"], "recognized")
        self.assertEqual(states["source.infoHash"], "recognized")
        self.assertEqual(states["source.nzbUrl"], "recognized")
        self.assertEqual(states["source.url-with-den-extension"], "tested")

    def test_source_forms_reject_empty_or_wrong_typed_locators(self):
        scalar_forms = ("ytId", "infoHash", "nzbUrl")
        archive_forms = ("rarUrls", "zipUrls", "7zipUrls", "tgzUrls", "tarUrls")
        for form in scalar_forms:
            for value in (None, "", "   ", 7, [], {}):
                with self.subTest(form=form, value=value):
                    self.assertEqual(compat.source_status(
                        {"feature": f"source.{form}", "stream": {form: value}}, {}), "declared")
        for form in archive_forms:
            for value in (None, [], "https://media.invalid/archive", {}, ["archive"],
                          [{"url": None}], [{"url": ""}], [{"url": "   "}]):
                with self.subTest(form=form, value=value):
                    self.assertEqual(compat.source_status(
                        {"feature": f"source.{form}", "stream": {form: value}}, {}), "declared")

    def test_source_status_does_not_use_a_different_valid_locator(self):
        cases = (
            {"feature": "source.nzbUrl", "stream": {
                "nzbUrl": None, "url": "https://media.invalid/fallback.mp4"}},
            {"feature": "source.rarUrls", "stream": {
                "rarUrls": [], "url": "https://media.invalid/fallback.mp4"}},
        )
        for case in cases:
            with self.subTest(feature=case["feature"]):
                self.assertEqual(compat.source_status(case, {}), "declared")

    def test_standard_consumer_evidence_requires_raw_den_extensions(self):
        vectors = json.loads((compat.ROOT / "vectors/stremio-compat-v1.json").read_text())
        case = next(item for item in vectors["sourceForms"] if "endToEndRoute" in item)
        route = next(item for item in vectors["addons"][0]["routes"]
                     if item["id"] == case["endToEndRoute"])
        projected = {route["id"]: compat.standard_response(route["resource"], route["response"])}

        missing_presentation = json.loads(json.dumps(route["response"]))
        del missing_presentation["denSourcePresentation"]
        missing_source = json.loads(json.dumps(route["response"]))
        del missing_source["streams"][0]["denSource"]
        for raw in (missing_presentation, missing_source):
            with self.assertRaises(AssertionError):
                compat.source_status(case, projected, {route["id"]: raw})

    def test_executable_source_rows_require_den_mapping_evidence(self):
        broken = json.loads(json.dumps(self.corpus))
        row = next(item for item in broken["matrix"] if item["feature"] == "source.nzbUrl")
        row["evidence"] = ["stremio-standard-v1"]
        with self.assertRaises(AssertionError):
            compat.validate_corpus(broken)

        fixture = next(item for item in self.corpus["fixtures"]
                       if item["id"] == "read-resources-v1")
        _, states = compat.run_fixture(fixture)
        self.assertEqual(set(states), {f"source.{form}"
                                      for form in compat.READ_RESOURCE_EXECUTABLE_FORMS})
        self.assertEqual(set(states.values()), {"executable"})

    def test_tested_matrix_rows_require_end_to_end_evidence(self):
        broken = json.loads(json.dumps(self.corpus))
        fixture = next(item for item in broken["fixtures"] if item["id"] == "stremio-standard-v1")
        fixture["evidence"] = "executable"
        with self.assertRaises(AssertionError):
            compat.validate_corpus(broken)


if __name__ == "__main__":
    unittest.main()
