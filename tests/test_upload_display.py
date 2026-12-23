"""Closing the progress window mid-upload must stop the upload, not crash it."""
import tkinter as tk
from types import SimpleNamespace as N

import pytest

from ui.tkinter.upload_display import UploadDisplay
from upload.models.upload_result import UploadStatus


@pytest.fixture
def make(monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no screen available")
    root.withdraw()
    monkeypatch.setattr(tk.Toplevel, "iconphoto", lambda *a: None)
    monkeypatch.setattr(tk, "PhotoImage", lambda **k: None)
    ui = N(window=root, scrw=1000, scrh=800, big_font=("Arial", 12), console_font=("Arial", 10))

    def _make(listing_number):
        upload = N(listing_number=listing_number, upload_begin="", stopped=False)
        upload.set_upload = lambda value: setattr(upload, "stopped", value)
        listings = [N(title="a", sku="A1"), N(title="b", sku="B2")]
        return UploadDisplay(listings, ui, upload), upload

    yield _make
    root.destroy()


def close(display):
    """What pressing the window's X does."""
    display.win.tk.call(display.win.protocol("WM_DELETE_WINDOW"))


def test_closing_window_mid_upload_stops_without_crashing(make, capsys):
    display, upload = make(1)
    close(display)
    assert upload.stopped
    assert upload.upload_begin == "B2"
    display.push_error("photo problem", "A1")
    display.set_item_status(0, UploadStatus.SUCCESS)
    assert "photo problem" in capsys.readouterr().out


def test_closing_window_on_last_item(make):
    display, upload = make(2)
    close(display)
    display.set_item_status(1, UploadStatus.FAILURE)
    assert upload.stopped
    assert upload.upload_begin == ""


def test_colours(make):
    display, _ = make(1)
    display.set_item_status(0, UploadStatus.SUCCESS)
    assert [str(l.cget("fg")) for l in display.status_labels] == ["green", "black"]
