import copy
import unittest

import validate_content_identity as identity


class ContentIdentityVectorsTests(unittest.TestCase):
    def test_vectors(self):
        self.assertEqual(identity.main(), 0)

    def test_shape_and_namespace_are_part_of_identity(self):
        base = {"namespace": "addon:" + "1" * 32, "type": "movie", "id": "same"}
        for field in ("namespace", "type", "id"):
            changed = copy.deepcopy(base)
            changed[field] += "x"
            self.assertNotEqual(identity.key("c1:", base), identity.key("c1:", changed))
        self.assertFalse(identity.content_valid({**base, "title": "mutable"}))

    def test_legacy_tmdb_migration_is_deterministic(self):
        legacy = {"type": "tv", "id": 1399, "season": 1, "episode": 2}
        self.assertEqual(identity.migrate(legacy), identity.migrate(copy.deepcopy(legacy)))

    def test_supported_primary_wins_before_external_mapping(self):
        case = {"supported": ["tmdb", "imdb"],
                "primary": {"namespace": "tmdb", "type": "movie", "id": "550"},
                "external": [{"namespace": "imdb", "type": "title", "id": "tt0137523"}]}
        self.assertEqual(identity.tracker(case), "deliver:tmdb:movie:550")

    def test_video_merge_and_approval_migration_are_deterministic(self):
        a = {"value": 0.9, "at": [3, 0, "aaaaaaaaaaaaaaaa"], "viewing": 1, "seconds": 90}
        b = {"value": 0.1, "at": [2, 0, "bbbbbbbbbbbbbbbb"], "viewing": 2, "seconds": 10}
        self.assertEqual(identity.merge_progress(a, b), identity.merge_progress(b, a))
        case = {"legacy": "movie:550"}
        self.assertEqual(identity.approval_key(case), identity.approval_key(copy.deepcopy(case)))

    def test_covering_resets_hide_offline_video_state_unknown_at_reset_time(self):
        vectors = identity.json.loads(identity.VECTORS.read_text())
        for case in vectors["resetDerivationCases"][:2]:
            with self.subTest(case=case["name"]):
                self.assertEqual(
                    identity.visible_video_state(
                        case["videoDocument"], case["titleDocument"], case.get("groupDocument")
                    ),
                    {"progress": None, "plays": {}, "watched": False},
                )

    def test_content_and_group_reset_merge_is_commutative_and_fresh_playback_survives(self):
        vectors = identity.json.loads(identity.VECTORS.read_text())
        merge = vectors["resetMergeCases"][0]
        self.assertEqual(identity.merge_reset(merge["a"], merge["b"]), merge["expected"])
        self.assertEqual(identity.merge_reset(merge["b"], merge["a"]), merge["expected"])
        fresh = vectors["resetDerivationCases"][2]
        self.assertEqual(
            identity.visible_video_state(
                fresh["videoDocument"], fresh["titleDocument"], fresh["groupDocument"]
            ),
            fresh["expected"],
        )


if __name__ == "__main__":
    unittest.main()
