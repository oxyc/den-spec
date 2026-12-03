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


if __name__ == "__main__":
    unittest.main()
