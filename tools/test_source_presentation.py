import copy
import unittest

import validate_source_presentation as source


class SourcePresentationVectorsTests(unittest.TestCase):
    def test_vectors(self):
        self.assertEqual(source.main(), 0)

    def test_display_copy_cannot_change_behavior(self):
        stream = {"name": "4K", "description": "Available", "url": "https://media.invalid/first", "denSource": {"sourceOptionId": "src_a", "readiness": "ready", "actions": ["play"], "media": {"videoCodec": "hevc"}}}
        changed = copy.deepcopy(stream)
        changed["description"] = "TorBox · 37 seeders"
        changed["url"] = "https://media.invalid/renewed"
        self.assertEqual(source.behavior(stream), source.behavior(changed))

    def test_unreported_readiness_is_unknown(self):
        self.assertEqual(source.normalize({"denSource": {"sourceOptionId": "src_b", "actions": []}})["readiness"], "unknown")

    def test_unknown_cannot_play_or_prepare(self):
        for action in ("play", "prepare"):
            with self.assertRaisesRegex(ValueError, "invalid_source_presentation"):
                source.normalize({"denSource": {"sourceOptionId": "src_c", "readiness": "unknown", "actions": [action]}})

    def test_other_identity_kinds_are_not_source_fields(self):
        for field in ("contentId", "videoId", "sessionId", "jobId", "bingeGroup", "url"):
            with self.assertRaisesRegex(ValueError, "invalid_source_presentation"):
                source.normalize({"denSource": {"sourceOptionId": "src_d", "actions": [], field: "other_identity"}})


if __name__ == "__main__":
    unittest.main()
