import copy
import json
import unittest

import validate_atlas_api as atlas


def load(path):
    return json.loads(path.read_text())


class AtlasApiTests(unittest.TestCase):
    def test_atlas_api_v1(self):
        self.assertEqual(atlas.main(), 0)

    def test_a_route_atlas_serves_and_the_contract_lacks_is_drift(self):
        captured = load(atlas.SNAPSHOT)
        captured["routes"].append({"method": "GET", "path": "/index/new/{type}.json"})
        missing, extra = atlas.drift(load(atlas.VECTORS), captured)
        self.assertEqual(missing, [("GET", "/index/new/{}.json")])
        self.assertEqual(extra, [])

    def test_a_contract_route_atlas_dropped_is_drift(self):
        captured = load(atlas.SNAPSHOT)
        captured["routes"] = [r for r in captured["routes"] if r["path"] != "/index/awards.json"]
        _, extra = atlas.drift(load(atlas.VECTORS), captured)
        self.assertEqual(extra, [("GET", "/index/awards.json")])

    def test_an_undeclared_degraded_value_is_refused(self):
        table = load(atlas.VECTORS)
        table["routes"][6]["degraded"] = ["catalog_on_fire"]
        with self.assertRaises(AssertionError):
            atlas.check_table(table, load(atlas.SCHEMA), atlas.WIRE.read_text())

    def test_an_error_body_with_an_unknown_key_is_refused(self):
        schema = load(atlas.SCHEMA)
        with self.assertRaises(AssertionError):
            atlas.conforms({"error": "not_found", "overview": "x"}, schema["$defs"]["errorBody"], schema["$defs"])

    def test_the_guard_normalises_keys(self):
        prohibited = set(load(atlas.VECTORS)["proseGuard"]["prohibited"])
        self.assertTrue(atlas.prose_refused(["PLOT"], prohibited))
        self.assertFalse(atlas.prose_refused(["plotFacets"], prohibited))

    def test_a_canonical_that_is_not_a_fixed_point_is_refused(self):
        fixture = load(atlas.CANONICAL)
        broken = copy.deepcopy(fixture)
        first = broken["cases"][0]
        broken["cases"].append({"url": first["canonical"], "canonical": first["url"]})
        if first["url"] != first["canonical"]:
            with self.assertRaises(AssertionError):
                atlas.check_canonical(broken)

    def test_a_refused_url_cannot_also_be_answered(self):
        fixture = load(atlas.CANONICAL)
        fixture["refused"].append(fixture["cases"][0]["canonical"])
        with self.assertRaises(AssertionError):
            atlas.check_canonical(fixture)


if __name__ == "__main__":
    unittest.main()
