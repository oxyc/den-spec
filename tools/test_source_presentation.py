import copy
import json
import unittest

import validate_source_presentation as source


class SourcePresentationVectorsTests(unittest.TestCase):
    def test_vectors(self):
        self.assertEqual(source.main(), 0)

    def test_display_copy_cannot_change_behavior(self):
        stream = {"name": "4K", "description": "Available", "url": "https://media.invalid/first", "denSource": {"sourceOptionId": "src_a", "readiness": "ready", "actions": ["play"], "media": {"videoCodec": "hevc"}}}
        changed = copy.deepcopy(stream)
        changed["description"] = "TorBox · Ready"
        changed["url"] = "https://media.invalid/renewed"
        self.assertEqual(source.behavior(stream), source.behavior(changed))

    def test_unreported_readiness_is_unknown(self):
        self.assertEqual(source.normalize({"denSource": {"sourceOptionId": "src_b", "actions": []}})["readiness"], "unknown")

    def test_advertised_standard_stream_is_preserved_as_unknown(self):
        vectors = json.loads(source.VECTORS.read_text())
        case = next(case for case in vectors["cases"] if case["name"] == "advertised response mixes extended and standard streams")
        standard = case["response"]["streams"][1]
        normalized = source.normalize(standard)
        self.assertEqual(normalized, case["expected"][1])
        self.assertEqual(normalized["stream"], standard)
        self.assertEqual((normalized["readiness"], normalized["actions"]), ("unknown", []))

    def test_structured_facts_are_preserved(self):
        vectors = json.loads(source.VECTORS.read_text())
        case = vectors["cases"][0]
        normalized = source.normalize(case["response"]["streams"][0])
        self.assertEqual(normalized, case["expected"][0])
        self.assertEqual(normalized["stream"]["subtitles"], case["expected"][0]["stream"]["subtitles"])
        self.assertEqual(normalized["stream"]["behaviorHints"]["bingeGroup"], "series:continuity-7")
        self.assertEqual(normalized["media"], case["expected"][0]["media"])

    def test_unknown_cannot_play_or_prepare(self):
        for action in ("play", "prepare"):
            with self.assertRaisesRegex(ValueError, "invalid_source_presentation"):
                source.normalize({"denSource": {"sourceOptionId": "src_c", "readiness": "unknown", "actions": [action]}})

    def test_unreported_availability_stays_absent(self):
        normalized = source.normalize({"denSource": {"sourceOptionId": "src_e", "readiness": "ready", "actions": ["play"]}})
        self.assertNotIn("availability", normalized)

    def test_unknown_availability_is_read_as_absent(self):
        normalized = source.normalize({"denSource": {"sourceOptionId": "src_f", "readiness": "ready", "availability": "glacial", "actions": ["play"]}})
        self.assertNotIn("availability", normalized)
        self.assertEqual((normalized["readiness"], normalized["actions"]), ("ready", ["play"]))

    def test_availability_agrees_with_readiness_and_actions(self):
        consistent = [
            ("ready", ["play"], "instant"),
            ("preparing", [], "strong"),
            ("preparing", [], "unavailable"),
            ("unavailable", ["prepare"], "fair"),
            ("unavailable", ["prepare"], "weak"),
            ("unavailable", [], "unavailable"),
            ("unknown", [], "weak"),
        ]
        for readiness, actions, availability in consistent:
            extension = {"sourceOptionId": "src_g", "readiness": readiness, "availability": availability, "actions": actions}
            self.assertEqual(source.normalize({"denSource": extension})["availability"], availability)
        for extension in json.loads(source.VECTORS.read_text())["inconsistentAvailability"]:
            with self.assertRaisesRegex(ValueError, "invalid_source_presentation"):
                source.normalize({"denSource": extension})

    def test_other_identity_kinds_are_not_source_fields(self):
        for field in ("contentId", "videoId", "sessionId", "jobId", "bingeGroup", "url"):
            with self.assertRaisesRegex(ValueError, "invalid_source_presentation"):
                source.normalize({"denSource": {"sourceOptionId": "src_d", "actions": [], field: "other_identity"}})


if __name__ == "__main__":
    unittest.main()
