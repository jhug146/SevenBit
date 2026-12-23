"""The update check, run against throwaway git repositories."""
import subprocess
import time
import tkinter as tk
from types import SimpleNamespace as N

import pytest

from ui.tkinter import main_window
from updates import UpdateChecker


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def publish(source, message):
    git(source, "commit", "--allow-empty", "-m", message)
    git(source, "push", "origin", "HEAD")


@pytest.fixture
def repos(tmp_path):
    """A developer's copy, and the copy the app runs from."""
    remote, source, installed = tmp_path / "remote.git", tmp_path / "source", tmp_path / "installed"
    git(tmp_path, "init", "--bare", str(remote))
    git(tmp_path, "clone", str(remote), str(source))
    publish(source, "first")
    git(tmp_path, "clone", str(remote), str(installed))
    return source, installed


def test_up_to_date(repos):
    assert UpdateChecker(repos[1]).new_changes() == []


def test_lists_new_changes_newest_first(repos):
    source, installed = repos
    checker = UpdateChecker(installed)
    publish(source, "fix: one")
    publish(source, "feat: two")
    assert checker.new_changes() == ["feat: two", "fix: one"]


def test_still_reported_after_pull_until_restart(repos):
    source, installed = repos
    checker = UpdateChecker(installed)
    publish(source, "fix: one")
    git(installed, "pull")
    assert checker.new_changes() == ["fix: one"]
    assert UpdateChecker(installed).new_changes() == []


def test_unpushed_work_is_not_an_update(repos):
    git(repos[1], "commit", "--allow-empty", "-m", "local")
    assert UpdateChecker(repos[1]).new_changes() == []


def test_offline_is_not_an_error(repos, capsys):
    checker = UpdateChecker(repos[1])
    git(repos[1], "remote", "set-url", "origin", str(repos[1] / "missing"))
    assert checker.new_changes() is None
    assert "Couldn't check for updates" in capsys.readouterr().out


def test_git_not_installed(repos, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("git")
    monkeypatch.setattr(subprocess, "run", missing)
    assert UpdateChecker(repos[1]).new_changes() is None


@pytest.mark.parametrize("changes, shown", [(["fix: one"], True), ([], False), (None, False)])
def test_button_only_appears_for_an_update(monkeypatch, changes, shown):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no screen available")
    root.withdraw()
    messages = []
    monkeypatch.setattr(main_window.tkinter.messagebox, "showinfo", lambda title, text: messages.append(text))
    ui = main_window.UI.__new__(main_window.UI)
    ui.window, ui.options_frame, ui.big_font = root, tk.Frame(root), ("Arial", 16)
    ui.watch_for_updates(N(new_changes=lambda: changes))
    end = time.monotonic() + 1
    while time.monotonic() < end:
        root.update()
        time.sleep(0.02)
    assert hasattr(ui, "update_button") == shown
    if shown:
        ui.update_button.invoke()
        assert "fix: one" in messages[0]
    root.destroy()
