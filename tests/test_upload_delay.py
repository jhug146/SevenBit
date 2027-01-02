import pathlib
import subprocess
import sys
from types import SimpleNamespace

import pytest

from upload import upload as upload_module
from upload.models.upload_result import UploadResult, UploadStatus
from upload.upload import MAX_DELAY_MINUTES, Upload, UploadCallbacks, parse_delay


@pytest.mark.parametrize("raw, minutes", [
    ("", 0), ("   ", 0), ("0", 0), ("5", 5), (" 5 ", 5), ("1.5", 1.5), (".5", 0.5), ("2.", 2),
    (str(MAX_DELAY_MINUTES), MAX_DELAY_MINUTES),
])
def test_valid_delays(raw, minutes):
    assert parse_delay(raw) == minutes


@pytest.mark.parametrize("raw", [
    "abc", "-1", "+1", "1,5", "5 min", "1 2", "1.2.3", ".", "nan", "inf", "1e3", "1_0", "\u0665",
])
def test_things_that_are_not_minutes(raw):
    with pytest.raises(ValueError, match="number of minutes"):
        parse_delay(raw)


@pytest.mark.parametrize("raw", [str(MAX_DELAY_MINUTES + 1), "1440.1", "9" * 400])
def test_delay_too_long(raw):
    with pytest.raises(ValueError, match="24 hours"):
        parse_delay(raw)


class Clock:
    """Stands in for the time module, so nothing really waits."""
    def __init__(self, on_sleep=lambda: None):
        self.now, self.on_sleep = 0.0, on_sleep

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds
        self.on_sleep()


class FakeDest(SimpleNamespace):
    __hash__ = object.__hash__  # the uploader uses destinations as dictionary keys


@pytest.fixture
def run(monkeypatch):
    """Upload three items and return (time, event) for everything that happened."""
    def _run(delay, failed_images=(), stop_while_waiting=False, stopped_before=False):
        events = []
        clock = Clock()
        dest = FakeDest(
            name="Fake", label="Fake", uploads_last=False, seconds_until_ready=lambda: 0, start_catching_up=lambda display: None, fail_on_image_error=True, has_data=lambda b: True, clear_image_cache=lambda sku: None,
            upload_images=lambda images, sku, title, display: None if sku in failed_images else ["x"],
            upload_item=lambda batch, images, n: events.append((clock.now, batch.sku)) or UploadResult(UploadStatus.SUCCESS))
        display = SimpleNamespace(set_item_status=lambda n, status: None,
                                  push_error=lambda message, sku: events.append((clock.now, f"{sku}: {message}")))
        mode = SimpleNamespace(is_destination_enabled=lambda name: True, fast_images=False)
        items = [SimpleNamespace(sku=s, title="", images="") for s in ("A", "B", "C")]
        up = Upload(None, SimpleNamespace(translate=lambda items: items), lambda listings, upload: display, mode, None,
                    [dest], SimpleNamespace(items=items),
                    UploadCallbacks(None, None, lambda: None, lambda message: events.append((clock.now, message))))
        if stop_while_waiting:
            clock.on_sleep = lambda: up.set_upload(True)
        if stopped_before:
            up.set_upload(True)
        monkeypatch.setattr(upload_module, "time", clock)
        up.upload_all(delay_minutes=delay)
        up.items_thread.join(10)
        assert not up.items_thread.is_alive()
        return events, clock.now
    return _run


def test_waits_between_items_but_not_after_the_last(run):
    events, finished = run(2)
    assert events == [
        (0, "A"), (0, "B: Waiting 2 minutes before this item"),
        (120, "B"), (120, "C: Waiting 2 minutes before this item"),
        (240, "C"),
    ]
    assert finished == 240


def test_no_delay_uploads_straight_through(run):
    assert run(0) == ([(0, "A"), (0, "B"), (0, "C")], 0)


def test_no_wait_after_an_item_that_never_uploaded(run):
    events, _ = run(1, failed_images=("A",))
    assert [e for e in events if len(e[1]) == 1] == [(0, "B"), (60, "C")]


def test_stop_cuts_the_wait_short(run):
    events, finished = run(60, stop_while_waiting=True)
    assert events[-1][1] == "Upload stopped on this SKU: B"
    assert finished < 1


def test_closing_a_finished_uploads_window_does_not_stop_the_next_upload(run):
    assert run(0, stopped_before=True) == ([(0, "A"), (0, "B"), (0, "C")], 0)


def test_closing_the_app_ends_the_wait():
    """The waiting thread must not keep Python running, and uploading, with no window."""
    code = ("import threading\n"
            "from types import SimpleNamespace as N\n"
            "from upload.upload import Upload\n"
            "u = Upload.__new__(Upload)\n"
            "u.stop_upload, u.display = False, N(push_error=lambda m, s: None)\n"
            "threading.Thread(target=lambda: print(u._wait_before('B', 5))).start()\n")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
                            cwd=pathlib.Path(__file__).parent.parent)
    assert result.stdout.strip() == "False", result.stderr
