"""Uploads the website missed are kept and reported next time. Never contacts the website."""
import json
from types import SimpleNamespace as N

import pytest

from upload.destinations import loved_jeans
from upload.destinations.loved_jeans import WebsiteDestination
from upload.destinations.unreported import UnreportedStore
from upload.models.item_batch import ItemBatch
from upload.models.upload_result import UploadResult, UploadStatus
from upload.upload import Upload


@pytest.fixture
def site(tmp_path, monkeypatch):
    login = {"url": "/item/", "username": "me", "password": "secret"}
    account = N(current_key="main", website_url="", website_item=login, website_images={**login, "url": "/image/"})
    store = UnreportedStore(tmp_path / "unreported")
    dest = WebsiteDestination(N(field_mapping={"SKU": "sku"}), account, store)
    dest.account, dest.store, dest.reply, dest.posts, dest.messages = account, store, "Success", [], []

    def post(url, data, timeout, files=None):
        if isinstance(dest.reply, Exception):
            raise dest.reply
        if url == "/image/":
            dest.posts.append("photos")
            return N(text='Success - Images uploaded: ["x"]', raise_for_status=lambda: None)
        dest.posts.append(json.loads(data["item"])["ebay_item_id"])
        return N(text=dest.reply)
    monkeypatch.setattr(loved_jeans.requests, "post", post)
    dest.display = N(push_error=lambda message, sku: dest.messages.append(str(message)))

    def catch_up():
        dest._catch_up(store.load(account.current_key), dest.display)
    dest.catch_up = catch_up
    return dest


def batch(ebay_item_id="", sku="SK-000001"):
    row = type("Row", (dict,), {"images": "http://a;http://b;", "sku": sku, "title": "Jeans"})
    b = ItemBatch([], row(SKU=sku))
    b.website_fields = {"ebay_item_id": ebay_item_id}
    return b


def files(site):
    return list(site.store.folder.glob("*"))


def test_nothing_is_kept_after_success(site):
    assert site.upload_item(batch("1"), ["x"], 1).status is UploadStatus.SUCCESS
    assert files(site) == []


@pytest.mark.parametrize("reply", ["Bad title", ConnectionError("offline")])
def test_missed_upload_is_kept_then_reported(site, reply):
    site.reply = reply
    result = site.upload_item(batch("1"), ["x"], 1)
    assert result.status is UploadStatus.FAILURE and "next time you upload" in result.message
    assert "secret" not in files(site)[0].read_text()
    site.catch_up()
    assert "0 of 1" in site.messages[-1] and len(files(site)) == 1

    site.reply, site.posts[:] = "Success", []
    site.catch_up()
    assert site.posts == ["1"] and files(site) == []
    assert "1 of 1" in site.messages[-1]


def test_failed_photos_are_sent_again(site):
    site.reply = ConnectionError("offline")
    site.upload_item(batch("1"), None, 1)
    site.reply = "Success"
    site.catch_up()
    assert site.posts == ["photos", "1"]


def test_older_upload_of_the_same_sku_goes_first(site):
    site.reply = ConnectionError("offline")
    site.upload_item(batch("1"), ["x"], 1)
    site.upload_item(batch("9", sku="SK-000002"), ["x"], 1)
    site.reply = "Success"
    site.upload_item(batch("2"), ["x"], 1)
    assert site.posts == ["1", "2"]
    assert [r["sku"] for _, r in site.store.load("main")] == ["SK-000002"]


def test_only_the_same_account_reports_them(site):
    site.reply = ConnectionError("offline")
    site.upload_item(batch("1"), ["x"], 1)
    site.reply = "Success"
    waiting = site.store.load("main")
    site.account.current_key = "other"
    site.catch_up()
    site._catch_up(waiting, site.display)  # switched after the list was made
    assert site.posts == [] and len(files(site)) == 1


def test_damaged_file_is_skipped(site):
    site.store.folder.mkdir()
    (site.store.folder / "1-x.json").write_text("{")
    assert site.store.load("main") == []


def test_saved_as_soon_as_a_marketplace_finishes(site):
    """So a crash before the website is told still leaves a record."""
    class Dest(N):
        __hash__ = object.__hash__
    ebay = Dest(name="UK", label="UK", uploads_last=False, upload_item=lambda *a: UploadResult(
        UploadStatus.SUCCESS, website_fields={"ebay_item_id": "1"}))
    seen = []
    site.upload_item = lambda *a: seen.extend(site.store.load("main")) or UploadResult(UploadStatus.SUCCESS)
    up = Upload.__new__(Upload)
    up.listing_number = 1
    up._upload_to_all(batch(), [ebay, site], {ebay: ["x"], site: ["x"]})
    assert seen[0][1]["item"]["ebay_item_id"] == "1"


def test_catching_up_starts_with_the_next_upload(site):
    started = []
    site.start_catching_up = started.append
    up = Upload(None, N(translate=lambda items: items), lambda listings, upload: site.display,
                N(is_destination_enabled=lambda name: up_enabled[0]), None, [site], None, N(
                    on_validation_error=None, on_request_options=None, on_tick=None, on_error=None))
    for up_enabled in ([True], [False]):  # an account that can't use the website never catches up
        up.upload_items_thread([])
    assert started == [site.display]
