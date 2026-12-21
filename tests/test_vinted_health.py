from datetime import datetime, timedelta

import pytest

from upload.destinations import vinted_form
from upload.destinations.vinted_form import (
    FIELDS, Field, FormError, save_fields, shows_only_option, shows_option, text_matches,
)
from upload.destinations.vinted_health import FormCapture, HealthStatus, HealthStore, compare_snapshots

NOW = datetime(2026, 12, 21, 9, 0, 0)


def make_capture(**kwargs):
    capture = FormCapture(fields={"size": {"testid": "size-input"}}, page_html="<p>page</p>", **kwargs)
    capture.add_menu("colour", [{"name": "Blue", "role": "checkbox", "checked": False}], "<div></div>")
    return capture


@pytest.mark.parametrize("expected, shown, result", [
    ("Good", "Good", True),
    ("Good", "Very good", False),
    ("Good", "Condition\nGood", True),
    ("Levi's", "Levi\u2019s", True),
    ("W3", "W32", False),
])
def test_shows_option(expected, shown, result):
    assert shows_option(expected, shown) is result


def test_shows_only_option_rejects_extras():
    assert shows_only_option("Blue", "blue")
    assert not shows_only_option("Blue", "Blue, Black")


def test_text_matches():
    assert text_matches("price", "25", "£25.00")
    assert not text_matches("price", "25", "")
    assert text_matches("description", "a\n\nb", "a\nb")
    assert not text_matches("title", "Jeans", "Jens")


def test_first_check_is_green_and_kept_for_today_only(tmp_path):
    store = HealthStore(tmp_path)
    assert store.load_today(NOW) is None
    assert store.record(make_capture(), NOW).status is HealthStatus.GREEN
    assert store.load_today(NOW).status is HealthStatus.GREEN
    assert store.load_today(NOW + timedelta(days=1)) is None


def test_change_is_amber_once(tmp_path):
    store = HealthStore(tmp_path)
    store.record(make_capture(), NOW)
    changed = make_capture()
    changed.fields["size"]["testid"] = "new-name"
    report = store.record(changed, NOW + timedelta(days=1))
    assert report.status is HealthStatus.AMBER
    assert "new-name" in report.changes[0]
    assert store.record(changed, NOW + timedelta(days=2)).status is HealthStatus.GREEN


def test_red_does_not_become_last_good(tmp_path):
    store = HealthStore(tmp_path)
    store.record(make_capture(), NOW)
    broken = make_capture(problems=["Size not found on the form"])
    broken.fields = {}
    for day in (1, 2):
        report = store.record(broken, NOW + timedelta(days=day))
        assert report.status is HealthStatus.RED
        assert "Size field was there last time, but not now" in report.changes
    assert store.record(make_capture(), NOW + timedelta(days=3)).status is HealthStatus.GREEN


def test_fallback_stays_amber_until_fixed(tmp_path):
    store = HealthStore(tmp_path)
    for day in range(2):
        assert store.record(make_capture(fallbacks=["size"]), NOW + timedelta(days=day)).status is HealthStatus.AMBER


def test_save_fields_changes_only_that_line(tmp_path, monkeypatch):
    monkeypatch.setattr(vinted_form, "FIELDS", dict(FIELDS))
    copy = tmp_path / "form.py"
    with open(vinted_form.__file__, "rb") as f:
        original = f.read()
    copy.write_bytes(original)
    save_fields({"size": Field("Size", "[data-testid='new-size']", "#new")}, copy)
    old, new = original.splitlines(), copy.read_bytes().splitlines()
    changed = [b for a, b in zip(old, new) if a != b]
    assert len(old) == len(new)
    assert changed == [b'    "size":        Field("Size", "[data-testid=\'new-size\']", "#new"),']
    assert vinted_form.FIELDS["size"].fallback == "#new"


def test_save_fields_leaves_an_unfamiliar_file_alone(tmp_path):
    copy = tmp_path / "form.py"
    copy.write_text("FIELDS = {}")
    with pytest.raises(FormError):
        save_fields({"size": FIELDS["size"]}, copy)
    assert copy.read_text() == "FIELDS = {}"


def test_compare_lists_option_changes():
    old = {"menus": {"colour": {"roles": ["checkbox"], "options": ["Blue", "Navy"]}}}
    new = {"menus": {"colour": {"roles": ["checkbox"], "options": ["Blue", "Teal"]}}}
    assert compare_snapshots(old, new) == ["Colour options removed: Navy", "Colour options added: Teal"]
