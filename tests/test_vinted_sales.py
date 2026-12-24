"""Downloading Vinted sales from the website and saving them as a CSV."""
import time
import tkinter as tk
from datetime import date
from types import SimpleNamespace as N

import pytest
import requests

from ui.tkinter import vinted_sales_dialog as dialog_module
from ui.tkinter.date_picker import step_month
from ui.tkinter.vinted_sales_dialog import VintedSalesDialog, last_days
from upload.destinations.loved_jeans import WebsiteDestination

HEADER = b"date,sku,code,title,price,buyer,order_postage,order_number\r\n"
SALE = b'2026-12-24 13:16:00,SK-000001,#B7B15,"Jeans, blue",20.00,someone,2.99,1\r\n'


@pytest.fixture
def website(monkeypatch):
    """A website whose reply can be set, and which remembers what it was sent."""
    site = N(status=200, content=HEADER + SALE, sent=None)

    def post(url, data, timeout):
        site.url, site.sent = url, data
        response = requests.Response()
        response.status_code, response._content = site.status, site.content
        return response

    monkeypatch.setattr(requests, "post", post)
    account = N(website_url="https://example.com", website_item={"username": "u", "password": "p"})
    site.download = WebsiteDestination(None, account).vinted_sales_csv
    return site


def test_download_with_dates(website):
    assert website.download(date(2026, 12, 1), date(2026, 12, 31)) == (HEADER + SALE, 1)
    assert website.url == "https://example.com/get_csv_vinted/"
    assert website.sent == {"username": "u", "password": "p", "from": "2026-12-01", "to": "2026-12-31"}


def test_all_time_sends_no_dates(website):
    website.content = HEADER
    assert website.download() == (HEADER, 0)
    assert website.sent == {"username": "u", "password": "p"}


@pytest.mark.parametrize("status, content", [(403, b""), (400, b"bad date"), (200, b""), (200, b"<html></html>")])
def test_bad_replies_raise(website, status, content):
    website.status, website.content = status, content
    with pytest.raises(Exception):
        website.download()


def test_step_month_crosses_years():
    assert step_month(2026, 12, 1) == (2027, 1)
    assert step_month(2026, 1, -1) == (2025, 12)


def test_last_days_includes_today():
    assert last_days(7, date(2026, 12, 24)) == (date(2026, 12, 18), date(2026, 12, 24))


@pytest.fixture
def root(monkeypatch):
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no screen available")
    root.withdraw()
    monkeypatch.setattr(tk.Toplevel, "iconphoto", lambda *a: None)
    monkeypatch.setattr(tk, "PhotoImage", lambda **k: None)
    yield root
    root.destroy()


def pump(root, done):
    deadline = time.time() + 5
    while not done() and time.time() < deadline:
        root.update()
        time.sleep(0.01)
    assert done()


def test_saves_chosen_dates(root, monkeypatch, tmp_path):
    target, asked = tmp_path / "sales.csv", []
    monkeypatch.setattr(dialog_module.filedialog, "asksaveasfilename",
                        lambda **k: asked.append(k["initialfile"]) or str(target))
    dialog = VintedSalesDialog(root, lambda start, end: (HEADER + SALE, 1))
    dialog.show()
    dialog.dates.days = {"From": date(2026, 2, 10), "To": date(2026, 2, 20)}
    dialog.dates.toggle("From")
    day_5 = next(w for w in dialog.dates.calendar.winfo_children() if str(w.cget("text")) == "5")
    day_5.invoke()
    assert dialog.dates.open_label is None
    dialog._start_chosen()
    pump(root, lambda: dialog.win is None)
    assert target.read_bytes() == HEADER + SALE
    assert asked == ["vinted_sales_2026-02-05_to_2026-02-20.csv"]


def test_error_returns_to_choices(root, monkeypatch):
    errors = []
    monkeypatch.setattr(dialog_module.messagebox, "showerror", lambda _title, text, **k: errors.append(text))

    def refuse(start, end):
        raise Exception("refused")

    dialog = VintedSalesDialog(root, refuse)
    dialog.show()
    dialog._start(None, None)
    pump(root, lambda: errors)
    assert errors == ["refused"]
    assert dialog.dates.winfo_exists()


def test_closing_mid_download_never_asks_to_save(root, monkeypatch):
    asked = []
    monkeypatch.setattr(dialog_module.filedialog, "asksaveasfilename", lambda **k: asked.append(k))
    dialog = VintedSalesDialog(root, lambda start, end: (HEADER + SALE, 1))
    dialog.show()
    dialog._start(None, None)
    dialog.close()
    deadline = time.time() + 0.4
    while time.time() < deadline:
        root.update()
    assert not asked
