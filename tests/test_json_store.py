import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from launcher import json_store

REAL_REPLACE = os.replace


class SaveJsonTest(unittest.TestCase):
    def setUp(self):
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.root = Path(temp_dir.name)
        self.json_file = self.root / "launch_settings.json"
        sleep_patch = patch("launcher.json_store.time.sleep")
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    def test_save_succeeds_when_the_file_is_briefly_locked(self):
        replace_attempts = []

        def replace_locked_once(source, destination):
            replace_attempts.append(source)

            if len(replace_attempts) == 1:
                raise PermissionError("[WinError 5] Access denied")

            REAL_REPLACE(source, destination)

        with patch("launcher.json_store.os.replace", side_effect=replace_locked_once):
            json_store.save_json(self.json_file, {"hooks": {}})

        self.assertEqual(json.loads(self.json_file.read_text(encoding="utf-8")), {"hooks": {}})

    def test_save_leaves_no_temp_file_when_the_file_stays_locked(self):
        with patch("launcher.json_store.os.replace", side_effect=PermissionError("[WinError 5] Access denied")):
            with self.assertRaises(PermissionError):
                json_store.save_json(self.json_file, {"hooks": {}})

        self.assertEqual(list(self.root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
