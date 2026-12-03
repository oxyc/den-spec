import json
import unittest

import validate_activity_events as activity


class ActivityEventsVectorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vectors = json.loads(activity.VECTORS.read_text())

    def test_vectors(self):
        self.assertEqual(activity.main(), 0)

    def test_protocol_units_and_original_id_are_preserved(self):
        event = self.vectors["mappingCases"][1]["event"]
        result = activity.project(event, self.vectors["identity"], self.vectors["video"],
                                  self.vectors["locator"])
        self.assertEqual(result["id"], "stock:shared:s1e2")
        self.assertEqual(result["extra"]["currentTime"], "420000")

    def test_no_delivery_before_enablement(self):
        case = next(row for row in self.vectors["queueCases"] if row["name"].startswith("disabled"))
        calls, _ = activity.replay(case)
        self.assertEqual(calls, ["library-after-enable"])

    def test_ambiguous_failure_can_duplicate_delivery(self):
        case = next(row for row in self.vectors["queueCases"] if row.get("duplicatePossible"))
        calls, _ = activity.replay(case)
        self.assertEqual(calls, ["progress-1", "progress-1"])

    def test_origin_only_capture_deduplicates_synced_replay(self):
        case = next(row for row in self.vectors["queueCases"] if row["name"].startswith("synced"))
        calls, _ = activity.replay(case)
        self.assertEqual(calls, ["watch-mutation-7"])

    def test_content_wide_watched_does_not_target_one_video(self):
        case = next(row for row in self.vectors["mappingCases"] if row["name"].startswith("content-wide"))
        result = activity.project(case["event"], self.vectors["identity"], self.vectors["video"],
                                  self.vectors["contentLocator"])
        self.assertNotIn("videoId", result["extra"])

    def test_scope_specific_consent_blocks_opposite_events(self):
        cases = [next(row for row in self.vectors["queueCases"] if row["name"].startswith(name))
                 for name in ("disabled player", "disabled library")]
        self.assertEqual([activity.replay(case)[0] for case in cases],
                         [["library-after-enable"], ["player-after-enable"]])

    def test_scope_generation_changes_do_not_cross_invalidate(self):
        cases = [row for row in self.vectors["queueCases"] if "generation change" in row["name"]]
        self.assertEqual([activity.replay(case)[0] for case in cases],
                         [["player-pending", "library-current"],
                          ["library-pending", "player-current"]])


if __name__ == "__main__":
    unittest.main()
