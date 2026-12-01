"""
Repo syncs run on startup, before the menus: the launcher repo, then the shared
skills repo set in config.json (written by install.ps1), each with its header line.

Each repo is fetched, then new remote commits are pulled, asked first (Y/N).
The launcher never commits, merges nor pushes: these are done from a Claude
conversation that knows the changes. For the skills repo, it only reports on
the repo line:
- uncommitted changes;
- local commits not on the remote yet;
- commits of its base repo (upstream remote) not merged yet.

After a pull, the install.ps1 of the skills repo, if any, is run so skills and
the global CLAUDE.md are up to date before Claude Code starts. A failure never
blocks the launch: it is only reported on the repo line.
"""

import json
import subprocess
from pathlib import Path

from launcher import git_repo
from launcher.paths import CONFIG_FILE, LAUNCHER_REPO
from launcher.prompts import ask_yes_no
from launcher.terminal_ui import DARK_GRAY, GREEN, YELLOW, HeaderLine, pluralize, render_screen

INSTALL_WARNINGS_MARKER = "__INSTALL_WARNINGS__"

LAUNCHER_LABEL = "Launcher"
SKILLS_LABEL = "Skills"


def load_skills_repo():
    try:
        skills_repo = json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("skills_repo")
    except (OSError, json.JSONDecodeError, AttributeError):
        return None

    return Path(skills_repo) if isinstance(skills_repo, str) and skills_repo else None


def build_install_command(install_script):
    # INFO: Warnings are read from the warning stream rather than the output text, which PowerShell localizes
    escaped_path = str(install_script).replace("'", "''")
    script = (
        f"$warnings = & '{escaped_path}' 3>&1 | Where-Object {{ $_ -is [System.Management.Automation.WarningRecord] }}; "
        "if ($LASTEXITCODE) { exit $LASTEXITCODE }; "
        f"if ($warnings) {{ Write-Output '{INSTALL_WARNINGS_MARKER}' }}"
    )

    return ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script]


class RepoSync:
    """Sync of one repo with its remote, whose outcomes are joined on the repo header line."""

    def __init__(self, repo, label, previous_lines):
        self.repo = repo
        self.label = label
        # INFO: Header lines of the steps run before this one, kept above the repo line while it is synced
        self.previous_lines = previous_lines
        self.outcomes = []
        self.has_warning = False
        self.is_updated = False

    @property
    def header_line(self):
        if not self.outcomes:
            return HeaderLine(self.label, "up to date", GREEN)

        return HeaderLine(self.label, ", ".join(self.outcomes), YELLOW if self.has_warning else GREEN)

    def report(self, outcome, is_warning=False):
        self.outcomes.append(outcome)
        self.has_warning = self.has_warning or is_warning

    def show_progress(self, text):
        render_screen([*self.previous_lines, HeaderLine(self.label, text, DARK_GRAY)])

    def ask(self, status, question):
        return ask_yes_no([*self.previous_lines, HeaderLine(self.label, status, YELLOW)], question)

    def run(self, with_report=False, with_base=False, with_install=False):
        """Without report, the repo is only pulled: its local changes and commits are not reported."""
        try:
            self.sync(with_report, with_base)

            if with_install and self.is_updated:
                self.run_install_script()
        except subprocess.TimeoutExpired:
            self.report("git timed out", is_warning=True)
        except OSError:
            self.report("git not found", is_warning=True)

    def sync(self, with_report, with_base):
        self.show_progress("checking updates…")

        if not git_repo.fetch(self.repo):
            self.report("update failed (fetch error)", is_warning=True)

            return

        if with_report:
            self.report_changes()

        behind = git_repo.count_commits(self.repo, f"HEAD..{git_repo.UPSTREAM_BRANCH}")

        if behind is None:
            self.report("update failed (no upstream branch)", is_warning=True)

            return

        if behind:
            self.pull(behind)

        if with_report:
            self.report_unpushed_commits()

        if with_base and self.fetch_base():
            self.report_base_commits()

    def report_changes(self):
        # INFO: Changes are committed from a Claude conversation that knows them, the launcher only reports them
        changed_files = git_repo.list_changed_files(self.repo)

        if changed_files:
            self.report(f"{pluralize(len(changed_files), 'changed file')} not committed", is_warning=True)

    def pull(self, behind):
        status = pluralize(behind, "new commit")

        if not self.ask(status, "Pull?"):
            self.report(f"{status} skipped", is_warning=True)

            return

        self.show_progress("pulling…")

        if not git_repo.pull(self.repo):
            self.report("pull failed, sync by hand", is_warning=True)

            return

        self.report(f"pulled {status}")
        self.is_updated = True

    def report_unpushed_commits(self):
        # INFO: Pushed from a Claude conversation that knows them, like uncommitted changes
        ahead = git_repo.count_commits(self.repo, f"{git_repo.UPSTREAM_BRANCH}..HEAD")

        if ahead:
            self.report(f"{pluralize(ahead, 'local commit')} not pushed", is_warning=True)

    def fetch_base(self):
        """Returns whether the repo has a base repo (upstream remote) that could be fetched."""
        if not git_repo.has_base(self.repo):
            return False

        if not git_repo.fetch_base(self.repo):
            self.report("base check failed", is_warning=True)

            return False

        return True

    def report_base_commits(self):
        # INFO: Base commits already merged on the remote (e.g. from another machine) come with the pull, they are not counted
        base_behind = git_repo.count_commits(self.repo, git_repo.BASE_BRANCH, "^HEAD", f"^{git_repo.UPSTREAM_BRANCH}")

        if base_behind is None:
            self.report("base check failed", is_warning=True)
        elif base_behind:
            self.report(f"{pluralize(base_behind, 'base commit')} not merged", is_warning=True)

    def run_install_script(self):
        install_script = self.repo / "install.ps1"

        if not install_script.is_file():
            return

        self.show_progress("running install.ps1…")
        install = git_repo.run_command(build_install_command(install_script), self.repo)

        if install.returncode != 0:
            self.report("install.ps1 failed", is_warning=True)
        elif INSTALL_WARNINGS_MARKER in install.stdout:
            self.report("install.ps1 reported warnings", is_warning=True)


def sync_launcher_repo():
    """Returns the launcher line (None when the launcher is not a git repo) and whether new commits were pulled."""
    if not git_repo.is_repo(LAUNCHER_REPO):
        return None, False

    sync = RepoSync(LAUNCHER_REPO, LAUNCHER_LABEL, [])
    sync.run()

    return sync.header_line, sync.is_updated


def sync_skills_repo(previous_lines):
    """Returns the skills line, or None when no shared skills repo is configured."""
    skills_repo = load_skills_repo()

    if skills_repo is None:
        return None

    if not git_repo.is_repo(skills_repo):
        return HeaderLine(SKILLS_LABEL, "configured repo not found", YELLOW)

    sync = RepoSync(skills_repo, SKILLS_LABEL, previous_lines)
    sync.run(with_report=True, with_base=True, with_install=True)

    return sync.header_line
