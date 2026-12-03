import json
import unittest

import validate_read_resources as read


class ReadResourcesVectorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectors = json.loads(read.VECTORS.read_text())

    def test_vectors(self):
        self.assertEqual(read.main(), 0)

    def test_missing_mapping_does_not_discard_item(self):
        case = self.vectors["exchanges"][0]
        item = read.project_item(self.vectors["manifestCase"]["authority"], case["input"]["metas"][0])
        self.assertEqual(item["external"], [])
        self.assertEqual(item["identity"]["id"], "stock:shared")

    def test_equal_local_ids_from_two_addons_do_not_collide(self):
        case = self.vectors["collisionCase"]
        identities = [{"namespace": authority, **case["local"]} for authority in case["authorities"]]
        self.assertNotEqual(identities[0], identities[1])

    def test_unsupported_declaration_stays_visible(self):
        addon = read.project_manifest(self.vectors["manifestCase"], self.vectors["support"])
        custom = next(resource for resource in addon["resources"] if resource["name"] == "calendar-sync")
        self.assertEqual(custom["support"], "declared")

    def test_external_url_is_action_not_media(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "sources")
        projected = read.project_sources(case["input"]["streams"], case["assignedSourceOptionIds"])
        self.assertEqual(projected["externalActions"][0]["kind"], "external")
        self.assertFalse(any("url" in source for source in projected["sources"]))


if __name__ == "__main__":
    unittest.main()
