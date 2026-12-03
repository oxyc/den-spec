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
        self.assertNotIn("calendar-sync", self.vectors["support"])

    def test_external_url_is_action_not_media(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "sources")
        projected = read.project_sources(case["request"]["authority"], case["input"]["streams"],
                                         case["assignedSourceOptionIds"])
        self.assertEqual(projected["externalActions"][0]["kind"], "external")
        self.assertFalse(any("url" in source for source in projected["sources"]))

    def test_den_source_and_legacy_title_are_preserved(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "sources")
        projected = read.project_sources(case["request"]["authority"], case["input"]["streams"],
                                         case["assignedSourceOptionIds"])
        self.assertEqual(projected["sources"][0]["sourceOptionId"], "src_provider_1080")
        self.assertEqual(projected["sources"][0]["readiness"], "preparing")
        self.assertEqual(projected["sources"][0]["actions"], [])
        self.assertEqual(projected["sources"][1]["legacyTitle"], "720p · Legacy provider copy")

    def test_live_behavior_and_inline_streams_survive_metadata_projection(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "metadata")
        projected = read.project_item(case["request"]["authority"], case["input"]["meta"], True,
                                      case["assignedInlineSourceOptionIds"], self.vectors["projectionContext"])
        self.assertTrue(projected["behavior"]["isLive"])
        self.assertTrue(projected["behavior"]["hasScheduledVideos"])
        self.assertEqual(projected["videos"][0]["sources"][0]["sourceOptionId"], "src_inline_live")

    def test_all_operation_envelopes_are_forwarded_exactly(self):
        for case in self.vectors["exchanges"]:
            self.assertEqual(read.request_forwarding(case["kind"], case["request"]), case["forwarded"])
        catalog = next(case for case in self.vectors["exchanges"] if "search" in case["request"]["arguments"])
        self.assertEqual(catalog["forwarded"]["arguments"]["search"], "harbor lights")
        subtitle = next(case for case in self.vectors["exchanges"] if case["kind"] == "subtitles")
        self.assertEqual(set(subtitle["forwarded"]["arguments"]), {"videoHash", "videoSize", "filename"})

    def test_locale_and_profile_policy_cases_are_executable(self):
        localized, unknown, mature = self.vectors["projectionCases"]
        actual = read.project_catalog(localized["authority"], localized["input"]["metas"], localized["context"])
        self.assertEqual(actual["items"][0]["name"], "Hamnljus")
        for case in (unknown, mature):
            self.assertEqual(read.project_catalog(case["authority"], case["input"]["metas"], case["context"]),
                             {"items": []})

    def test_product_minimum_contract_and_wire_cutover_cases(self):
        for case in self.vectors["cutoverCases"]:
            self.assertEqual(read.cutover(case["request"], self.vectors), case["expected"], case["name"])
        self.assertNotEqual(self.vectors["minimumClientVersions"]["apple-tv"],
                            self.vectors["minimumClientVersions"]["web"])

    def test_meta_links_are_distinct_from_external_links_and_standard_fields_survive(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "metadata")
        projected = read.project_item(case["request"]["authority"], case["input"]["meta"], True,
                                      case["assignedInlineSourceOptionIds"], self.vectors["projectionContext"])
        self.assertEqual([link["action"]["kind"] for link in projected["links"]],
                         ["external", "catalog", "content", "external"])
        self.assertEqual(projected["trailers"], [{"source": "harbor-trailer", "type": "Trailer"}])

    def test_official_discover_link_preserves_authority_type_catalog_and_arguments(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "metadata")
        projected = read.project_item(case["request"]["authority"], case["input"]["meta"], True,
                                      case["assignedInlineSourceOptionIds"], self.vectors["projectionContext"])
        action = next(link["action"] for link in projected["links"] if link["label"] == "More Drama")
        self.assertEqual(action, {"kind": "catalog", "authority": case["request"]["authority"],
                                  "type": "series", "catalogId": "originals",
                                  "arguments": {"genre": "Drama"}})

    def test_official_detail_link_keeps_content_and_video_ids_separate(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "metadata")
        projected = read.project_item(case["request"]["authority"], case["input"]["meta"], True,
                                      case["assignedInlineSourceOptionIds"], self.vectors["projectionContext"])
        action = next(link["action"] for link in projected["links"] if link["label"] == "Play Storm")
        self.assertEqual(action["identity"]["id"], "stock:shared")
        self.assertEqual(action["video"], {"content": action["identity"], "id": "stock:shared:s1e2"})

    def test_stream_meta_link_is_internal_action_not_external_web_action(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "sources")
        projected = read.project_sources(case["request"]["authority"], case["input"]["streams"],
                                         case["assignedSourceOptionIds"])
        action = next(action for action in projected["externalActions"] if action["label"] == "Open Storm")
        self.assertEqual(action["kind"], "content")
        self.assertNotIn("url", action)
        self.assertEqual(action["video"]["id"], "stock:shared:s1e2")

    def test_nzb_and_archive_locators_are_ready_play_sources_without_leaking_locators(self):
        case = next(case for case in self.vectors["exchanges"] if case["kind"] == "sources")
        projected = read.project_sources(case["request"]["authority"], case["input"]["streams"],
                                         case["assignedSourceOptionIds"])
        by_name = {source.get("name"): source for source in projected["sources"]}
        for name in ("NZB", "RAR", "ZIP", "7ZIP", "TGZ", "TAR"):
            self.assertEqual(by_name[name]["readiness"], "ready")
            self.assertEqual(by_name[name]["actions"], ["play"])
            self.assertFalse(set(read.MEDIA_LOCATORS) & set(by_name[name]))


if __name__ == "__main__":
    unittest.main()
