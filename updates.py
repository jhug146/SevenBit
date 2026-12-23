"""Finds out whether GitHub has a newer version of the app than the one running."""
import os
import subprocess
from pathlib import Path

APP_FOLDER = Path(__file__).resolve().parent


class UpdateChecker:
    def __init__(self, folder=APP_FOLDER):
        self.folder = Path(folder)
        self.running_commit = None
        try:
            # Remembered now, because a "git pull" doesn't change the app until it restarts
            self.running_commit = self._git("rev-parse", "HEAD")
        except (OSError, subprocess.SubprocessError) as e:
            self._report(e)

    def new_changes(self):
        """Descriptions of the changes this app doesn't have yet, newest first.
        Empty if it is up to date. Returns None if that couldn't be checked."""
        if self.running_commit is None:
            return None
        try:
            self._git("fetch", "--quiet", timeout=60)
            changes = self._git("log", "--no-merges", "--format=%s", f"{self.running_commit}..@{{upstream}}")
        except (OSError, subprocess.SubprocessError) as e:
            self._report(e)
            return None
        return changes.splitlines()

    def _git(self, *args, timeout=10):
        # Fail instead of asking for a GitHub login, as nobody is expecting one
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
        result = subprocess.run(
            ["git", "-C", str(self.folder), *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", env=env, timeout=timeout, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return result.stdout.strip()

    @staticmethod
    def _report(error):
        reason = (getattr(error, "stderr", None) or str(error)).strip()
        print(f"Couldn't check for updates: {reason}")
