"""
Conversation history of Claude Code, kept per account in <account dir>/projects/<encoded folder path>/.
"""

import json
import os
import re
from collections import namedtuple

from launcher.junctions import create_junction

MESSAGE_TYPES = ("user", "assistant")
CONTINUED_IN_TYPE = "continued-in"
TITLE_TYPE = "ai-title"
# INFO: Written by Claude Code when the user comes back to a session left idle
RECAP_SUBTYPE = "away_summary"
# INFO: Claude Code ends each recap with how to turn recaps off, as "(disable recaps in /config)"
RECAP_SETTING_HINT_PATTERN = re.compile(r"\s*\([^()]*/config\)$")

# INFO: Title and recap are None when the conversation has none
ConversationSummary = namedtuple("ConversationSummary", "title recap")


def encode_path(path):
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def get_history_dir(config_dir, folder):
    return config_dir / "projects" / encode_path(folder)


def get_conversation_file(history_dir, session_id):
    return history_dir / f"{session_id}.jsonl"


def link_worktree_history(config_dir, worktree_path, repo):
    """Returns False when the junction could not be created."""
    link = get_history_dir(config_dir, worktree_path)

    if os.path.lexists(link):
        return True

    target = get_history_dir(config_dir, repo)
    target.mkdir(parents=True, exist_ok=True)

    return create_junction(link, target)


def normalize_folder(path):
    return os.path.normcase(os.path.normpath(path))


def read_conversation_lines(conversation):
    """Yields the JSON objects of the lines of a conversation, skipping invalid lines, nothing when it cannot be read."""
    try:
        with conversation.open(encoding="utf-8") as lines:
            for line in lines:
                try:
                    conversation_line = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if isinstance(conversation_line, dict):
                    yield conversation_line
    except OSError:
        return


def read_conversation_folder(conversation):
    """Returns the folder a conversation ran in, from the first line holding a cwd, or None."""
    cwd = next((line["cwd"] for line in read_conversation_lines(conversation) if line.get("cwd")), None)

    return normalize_folder(cwd) if cwd else None


def has_messages(conversation):
    """Returns whether the conversation holds a message: Claude Code refuses to resume a conversation without any."""
    return any(line.get("type") in MESSAGE_TYPES for line in read_conversation_lines(conversation))


def read_conversation_summary(conversation):
    """Returns the last title Claude Code gave the conversation and its last recap."""
    title = None
    recap = None

    for conversation_line in read_conversation_lines(conversation):
        if conversation_line.get("type") == TITLE_TYPE:
            title = conversation_line.get("aiTitle")
        elif conversation_line.get("subtype") == RECAP_SUBTYPE:
            recap = conversation_line.get("content")

    return ConversationSummary(clean_text(title), clean_text(RECAP_SETTING_HINT_PATTERN.sub("", recap or "")))


def clean_text(text):
    """Returns the text stripped, or None when it is not a text or empty."""
    if not isinstance(text, str):
        return None

    return text.strip() or None


def find_continued_conversation(history_dir, session_id):
    """Returns the conversation of the history continued in the session, or None."""
    if not history_dir.is_dir():
        return None

    return next((conversation for conversation in history_dir.glob("*.jsonl") if is_continued_in(conversation, session_id)), None)


def is_continued_in(conversation, session_id):
    return any(
        line.get("type") == CONTINUED_IN_TYPE and line.get("continuedInSessionId") == session_id
        for line in read_conversation_lines(conversation)
    )


def find_last_session(config_dir, repo, folder):
    """Returns the session id of the most recent conversation of the repo history run in the folder, or None."""
    history_dir = get_history_dir(config_dir, repo)

    if not history_dir.is_dir():
        return None

    wanted_folder = normalize_folder(folder)
    conversations = sorted(history_dir.glob("*.jsonl"), key=lambda conversation: conversation.stat().st_mtime, reverse=True)

    for conversation in conversations:
        if read_conversation_folder(conversation) == wanted_folder:
            return conversation.stem

    return None


def remove_stale_links(config_dir, repo, registered_paths):
    """Removes the junctions to the repo history whose folder is not a registered path, keeping the history itself."""
    projects_dir = config_dir / "projects"

    if not projects_dir.is_dir():
        return

    repo_history = os.path.realpath(get_history_dir(config_dir, repo))
    registered_names = {encode_path(path) for path in registered_paths}

    for entry in projects_dir.iterdir():
        if os.path.isjunction(entry) and entry.name not in registered_names and os.path.realpath(entry) == repo_history:
            # INFO: rmdir removes the link only, never the history it points to
            os.rmdir(entry)
