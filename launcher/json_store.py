"""
JSON files the launcher keeps in the user's home directory, read and written whole.
"""

import json
import os
import tempfile
import time

REPLACE_ATTEMPTS = 20
REPLACE_RETRY_DELAY_SECONDS = 0.05


def load_json(path):
    """Returns the content of the file, or an empty dict when it is missing or invalid."""
    try:
        with path.open("r", encoding="utf-8") as json_file:
            return json.load(json_file)
    except (json.JSONDecodeError, OSError):
        return {}


def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)

    # INFO: Written aside then swapped in, so that a launcher running in parallel never reads a half-written file,
    # which it would load as empty and save back, losing everything it held
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as temp_file:
        json.dump(data, temp_file, indent=2)

    try:
        replace_when_unlocked(temp_file.name, path)
    except OSError:
        os.remove(temp_file.name)
        raise


def replace_when_unlocked(source, destination):
    # INFO: Windows refuses the swap while another process holds the file, like the tabs of a restore all writing their
    # launch settings at once, or Claude Code reading them: the lock lasts a few milliseconds
    for attempt in range(1, REPLACE_ATTEMPTS + 1):
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if attempt == REPLACE_ATTEMPTS:
                raise

            time.sleep(REPLACE_RETRY_DELAY_SECONDS)
