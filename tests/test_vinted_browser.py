"""Drives the real uploader against a mock form in headless Chrome. Never contacts Vinted."""
import pathlib
from types import SimpleNamespace

import pytest
from selenium import webdriver

from upload.destinations import vinted
from upload.destinations.vinted import VintedDestination
from upload.destinations.vinted_health import HealthStatus, HealthStore
from upload.models.item import Item
from upload.models.upload_result import UploadStatus

FORM = (pathlib.Path(__file__).parent / "fixtures" / "items" / "new.html").as_uri()


@pytest.fixture(scope="module")
def driver():
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1400,1000")
    try:
        browser = webdriver.Chrome(options=options)
    except Exception as e:
        pytest.skip(f"Chrome is not available: {e}")
    yield browser
    browser.quit()


@pytest.fixture
def dest(driver, tmp_path, monkeypatch):
    monkeypatch.setattr(vinted, "_human_delay", lambda *a: None)
    monkeypatch.setattr(vinted, "_wander_mouse", lambda d: None)
    monkeypatch.setattr(vinted.random, "random", lambda: 1.0)     # no detours to other pages
    monkeypatch.setattr(vinted.random, "uniform", lambda a, b: 0)  # no typing pauses
    monkeypatch.setattr(VintedDestination, "_dismiss_cookies", lambda self, d: None)
    config = SimpleNamespace(vinted_profile_dir=str(tmp_path / "profile"),
                             condition_labels={"1000": "New with tags", "2990": "Very good", "3000": "Good"})
    d = VintedDestination(config, HealthStore(tmp_path / "checks"))
    d._driver = driver
    d._timeout = 4
    d._login_timeout = 1
    d._SELL_URL = FORM
    d.messages = []
    d.closed = 0

    def close_browser():  # the tests share one browser, so only count the closes
        d.closed += 1
    d._close_browser = close_browser
    d._display = SimpleNamespace(push_error=lambda message, sku: d.messages.append(message))
    return d


@pytest.fixture
def batch():
    item = Item.from_dict({
        "Title": "Levi's 501", "SKU": "SK-000001", "Price": "30.00", "Path": "", "eBay Description": "",
        "eBay Condition": "3000", "Condition 1": "In good condition", "IS_Size": "32", "IS_Department": "Men",
        "IS_Model": "501", "IS_Style": "Straight", "IS_Fit": "Regular", "IS_Colour": "Blue",
        "IS_Brand": "Levi's", "Waist": "32", "Inside Leg": "30",
    })
    return SimpleNamespace(original=item)


def upload(dest, batch):
    return dest.upload_item(batch, [], 1)


def test_healthy_form_is_green_and_nothing_is_submitted(dest, driver):
    report = dest.check_form()
    assert report.status is HealthStatus.GREEN, report.summary()
    assert driver.current_url == "about:blank"
    assert dest.closed == 1


@pytest.mark.parametrize("broken, status, expected", [
    ("size", HealthStatus.AMBER, "Size was only found by its fallback"),
    ("size,size-id,size-label", HealthStatus.RED, "Size not found"),
    ("condition-option", HealthStatus.RED, "no longer offers: Very good"),
    ("colour-ignores", HealthStatus.RED, "Colour shows 'Black' instead of 'Blue'"),
    ("photos", HealthStatus.AMBER, "Photo box was only found by its fallback"),
])
def test_breakages_are_caught(dest, broken, status, expected):
    dest._SELL_URL = f"{FORM}?break={broken}"
    report = dest.check_form()
    assert report.status is status, report.summary()
    assert expected in report.summary()
    assert (pathlib.Path(report.folder) / "page.html").exists()
    assert (pathlib.Path(report.folder) / "menu_colour.html").exists()


def test_renamed_fields_get_a_tested_fix(dest):
    before = dict(vinted.FIELDS)
    dest._SELL_URL = FORM + "?break=size,size-id,title"
    report = dest.check_form()
    assert report.status is HealthStatus.RED, report.summary()
    assert report.problems == ["Size not found under its usual name"]
    assert report.repairs["size"].selector == "[data-testid='renamed-size']"
    assert report.repairs["size"].fallback == "#other-size"
    assert report.repairs["title"].selector == "[data-testid='renamed-title']"
    assert vinted.FIELDS == before  # nothing changes until it is approved


def test_unlabelled_field_gets_no_fix(dest):
    dest._SELL_URL = FORM + "?break=size,size-id,size-label"
    assert dest.check_form().repairs == {}


def test_not_logged_in_is_not_reported_as_broken(dest):
    dest._SELL_URL = FORM + "?login=1"
    with pytest.raises(Exception, match="log in"):
        dest.check_form()
    assert dest._health.load_today() is None


def test_upload_checks_once_a_day_then_uploads(dest, batch, driver):
    result = upload(dest, batch)
    assert result.status is UploadStatus.SUCCESS, result.message
    assert driver.current_url.endswith("uploaded.html")
    assert dest.closed == 0  # the upload carries on in the same browser
    assert any("GREEN" in m for m in dest.messages)
    dest.messages.clear()
    assert upload(dest, batch).status is UploadStatus.SUCCESS
    assert dest.messages == []


def test_red_check_blocks_upload(dest, batch, driver):
    dest._SELL_URL = FORM + "?break=size,size-id"
    result = upload(dest, batch)
    assert result.status is UploadStatus.FAILURE
    assert "blocked" in result.message
    assert driver.current_url == "about:blank"
    assert dest.closed == 1


def test_wrong_colour_is_saved_as_draft(dest, batch, driver):
    dest.check_form()  # passes, then the form breaks later the same day
    dest._SELL_URL = FORM + "?break=colour-ignores"
    result = upload(dest, batch)
    assert result.status is UploadStatus.WARNING
    assert "Colour shows 'Black' instead of 'Blue'" in result.message
    assert driver.current_url.endswith("draft.html")
