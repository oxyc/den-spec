import json
import unittest

import validate_capabilities


class CapabilitiesVectorsTests(unittest.TestCase):
    def test_capabilities_v1_vectors(self):
        self.assertEqual(validate_capabilities.main(), 0)

    def test_a_wrong_answer_is_reported(self):
        vectors = json.loads(validate_capabilities.VECTORS.read_text())
        vectors["cases"][1]["supports"] = []
        self.assertTrue(any("atlas from before" in e for e in validate_capabilities.check(vectors)))

    def test_an_emitter_list_that_drifts_from_its_id_is_reported(self):
        vectors = json.loads(validate_capabilities.VECTORS.read_text())
        vectors["emitters"]["com.den.hearth"] = ["playbackSessions"]
        self.assertTrue(any("emitters" in e for e in validate_capabilities.check(vectors)))

    def test_every_malformed_field_falls_back_to_the_id(self):
        for value in ["dataset", None, {"dataset": True}, ["dataset", 1], 7]:
            manifest = {"id": "com.den.atlas", "denCapabilities": value}
            self.assertIsNone(validate_capabilities.declared(manifest), value)
            self.assertTrue(validate_capabilities.supports(manifest, "dataset"), value)
            self.assertFalse(validate_capabilities.supports(manifest, "jobs"), value)


if __name__ == "__main__":
    unittest.main()
