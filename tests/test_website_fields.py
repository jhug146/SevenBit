"""What the website is told about the eBay and Vinted listings. Never contacts any of them."""
import json
import threading
from types import SimpleNamespace

import pytest

from upload.destinations import ebay, loved_jeans, vinted
from upload.destinations.ebay import EbaySiteDestination, _item_number
from upload.destinations.loved_jeans import WebsiteDestination
from upload.destinations.unreported import UnreportedStore
from upload.destinations.vinted import VintedDestination
from upload.destinations.vinted_health import HealthStore
from upload.models.item_batch import ItemBatch
from upload.models.upload_result import UploadResult, UploadStatus
from upload.upload import Upload


@pytest.mark.parametrize("raw, expected", [
    ("123456789012", "123456789012"), (123456789012, "123456789012"), ("v1|123456789012|0", "123456789012"),
    (None, ""), ("", ""), ("abc", ""),
])
def test_item_number(raw, expected):
    assert _item_number(raw) == expected


@pytest.mark.parametrize("reply, status, fields", [
    ({"__typename": "CreateListingSuccess", "listing": {"listingId": "123456789012"}},
     UploadStatus.SUCCESS, {"ebay_item_id": "123456789012"}),
    ({"__typename": "CreateListingSuccess", "listing": {"listingId": "123456789012"}, "warnings": [{"warningCode": "1"}]},
     UploadStatus.WARNING, {"ebay_item_id": "123456789012"}),
    ({"__typename": "CreateListingSuccess", "listing": None}, UploadStatus.WARNING, {"ebay_item_id": ""}),
    ({"__typename": "CreateListingValidationSuccess"}, UploadStatus.SUCCESS, {}),
    ({"__typename": "CreateListingValidationError"}, UploadStatus.FAILURE, {}),
])
def test_ebay_reports_its_item_number(monkeypatch, reply, status, fields):
    monkeypatch.setattr(ebay.requests, "post", lambda *a, **k: SimpleNamespace(
        json=lambda: {"data": {"createListing": reply}}))
    policies = {k: ["1", "1"] for k in ("payment", "shipping", "returns")}
    config = SimpleNamespace(name="jeans", translate_headers=False, category_id_map={"Men": "1"}, country="GB",
                             postcode="X", ignored_warnings={})
    item = SimpleNamespace(specifics={"eBay Store Category1ID": "1"}, html="", ebay_condition="1000", sku="SK-000001",
                           title="Jeans", price="20")
    dest = EbaySiteDestination(1, SimpleNamespace(policies=lambda name: policies), config,
                               SimpleNamespace(oauth=SimpleNamespace(get_access_token=lambda: "token")))
    result = dest.upload_item(ItemBatch([None, item], {"IS_Department": "Men"}), ["x"], 1)
    assert (result.status, result.website_fields) == (status, fields), result.message


class FakeDest(SimpleNamespace):
    __hash__ = object.__hash__


def fake(name, action):
    return FakeDest(name=name, label=name, uploads_last=False, upload_item=lambda *a: action())


@pytest.fixture
def send(tmp_path, monkeypatch):
    """Upload one item to these destinations and the website. Returns the JSON the website was sent."""
    def _send(*dests):
        posts = []
        account = SimpleNamespace(current_key="main", website_url="", website_item={"url": "", "username": "", "password": ""})
        site = WebsiteDestination(SimpleNamespace(field_mapping={"SKU": "sku"}), account, UnreportedStore(tmp_path))
        monkeypatch.setattr(loved_jeans.requests, "post",
                            lambda url, data, timeout: posts.append(data) or SimpleNamespace(text="Success"))
        row = type("Row", (dict,), {"images": "a;b;", "sku": "SK-000001", "title": "Jeans"})
        batch = ItemBatch([], row(SKU="SK-000001"))
        up = Upload.__new__(Upload)
        up.listing_number = 1
        enabled = [site, *dests]
        feedback = up._upload_to_all(batch, enabled, dict.fromkeys(enabled))
        assert len(feedback) == len(enabled) and len(posts) == 1
        return json.loads(posts[0]["item"])
    return _send


def ok(**fields):
    return lambda: UploadResult(UploadStatus.SUCCESS, website_fields=fields)


def test_website_is_told_everything(send):
    url = "https://www.vinted.co.uk/items/7"
    assert send(fake("UK", ok(ebay_item_id="123456789012")),
                fake("Vinted", ok(vinted_status="uploaded", vinted_url=url))) == {
        "sku": "SK-000001", "paths": ";", "ebay_item_id": "123456789012", "vinted_status": "uploaded", "vinted_url": url}


def test_blank_when_not_uploaded_elsewhere(send):
    item = send()
    assert (item["ebay_item_id"], item["vinted_status"], item["vinted_url"]) == ("", "", "")


def test_website_still_sent_when_a_destination_crashes(send):
    def crash():
        raise KeyError("IS_Department")
    item = send(fake("UK", crash), fake("Vinted", ok(vinted_status="uploaded")))
    assert (item["ebay_item_id"], item["vinted_status"]) == ("", "uploaded")


@pytest.mark.parametrize("ids, expected", [
    ({"US": "1", "UK": "2", "FR": "3"}, "2"), ({"US": "1", "UK": ""}, "1"), ({"US": "", "FR": "3"}, "3"),
])
def test_uk_item_number_is_preferred(send, ids, expected):
    assert send(*(fake(name, ok(ebay_item_id=i)) for name, i in ids.items()))["ebay_item_id"] == expected


def test_marketplaces_still_run_in_parallel(send):
    both = threading.Barrier(2, timeout=5)
    def meet():
        both.wait()
        return UploadResult(UploadStatus.SUCCESS, website_fields={"vinted_status": "uploaded"})
    assert send(fake("UK", meet), fake("Vinted", meet))["vinted_status"] == "uploaded"


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setattr(vinted, "_human_delay", lambda *a: None)
    dest = VintedDestination(SimpleNamespace(vinted_profile_dir="", condition_labels={}), HealthStore(tmp_path))
    dest._check_before_upload = lambda: ""
    dest._do_upload = lambda item, images: UploadResult(UploadStatus.SUCCESS)
    dest.replies, dest.lookups = [], 0

    def fetch():
        dest.lookups += 1
        return dest.replies.pop(0)
    dest._fetch_newest_listings = fetch
    dest.upload = lambda: dest.upload_item(SimpleNamespace(original=SimpleNamespace(sku="SK-000001")), [], 1)
    return dest


def listings(*items):
    return {"status": 200, "items": list(items)}


def test_vinted_finds_the_newest_live_listing_on_the_second_look(shop):
    shop.replies = [listings({"id": 9, "title": "Jeans #B7B15", "is_closed": True}, {"id": 8, "title": "Jeans #00001"}),
                    listings({"id": 5, "title": "Jeans #B7B15"}, {"id": 7, "title": "Jeans #B7B15"})]
    assert shop.upload().website_fields == {
        "vinted_status": "uploaded", "vinted_url": "https://www.vinted.co.uk/items/7"}
    assert shop.lookups == 2
    assert 0 < shop.seconds_until_ready() <= 150


@pytest.mark.parametrize("reply", [listings(), {"status": 0, "items": None}, {"status": 200, "items": None}])
def test_vinted_gives_up_after_two_looks(shop, reply):
    shop.replies = [reply, reply]
    result = shop.upload()
    assert result.status is UploadStatus.SUCCESS
    assert result.website_fields == {"vinted_status": "uploaded", "vinted_url": ""}


@pytest.mark.parametrize("status", [403, 429])
def test_vinted_refusal_stops_further_uploads(shop, status):
    shop.replies = [{"status": status, "items": None}]
    assert shop.upload().website_fields == {"vinted_status": "uploaded", "vinted_url": ""}
    second = shop.upload()
    assert second.status is UploadStatus.FAILURE and "refused" in second.message
    assert second.website_fields == {"vinted_status": "failed"}
    assert shop.lookups == 1
