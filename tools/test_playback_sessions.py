import unittest

import validate_playback_sessions


class PlaybackSessionVectorsTests(unittest.TestCase):
    def test_playback_sessions_v1_vectors(self):
        self.assertEqual(validate_playback_sessions.main(), 0)


if __name__ == "__main__":
    unittest.main()
