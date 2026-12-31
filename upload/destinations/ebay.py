from __future__ import annotations

import requests

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from http import HTTPStatus
import os
import re
import time
import uuid

from upload.destinations.image_store import ImageStore
from upload.destinations.base import Destination
from upload.destinations.ebay_oauth import EbayOAuth
from upload.models.upload_result import UploadResult, ImageUploadResult, UploadStatus

MEDIA_UPLOAD_URL = "https://apim.ebay.com/commerce/media/v1_beta/image/create_image_from_file"
GRAPHQL_URL = "https://graphqlapi.ebay.com/graphql"

VALIDATE_ONLY = os.environ.get("EBAY_VALIDATE_ONLY") == "1"

CREATE_LISTING_MUTATION = """
mutation CreateListing($input: CreateListingInput!) {
  createListing(input: $input) {
    __typename
    ... on CreateListingSuccess {
      listing { listingId }
      warnings { ...Warning }
    }
    ... on CreateListingValidationSuccess {
      warnings { ...Warning }
    }
    ... on CreateListingValidationError {
      errorCode
      errorMessage
      violations {
        ... on StandardListingValidationRuleViolation { violationCode violationDescription inputPath }
        ... on SubsidiaryListingViolation { violationCode violationDescription inputPath }
      }
      warnings { ...Warning }
    }
  }
}

fragment Warning on ListingWarning {
  ... on StandardListingWarning { warningCode warningMessage }
  ... on SubsidiaryListingWarning { warningCode warningMessage }
}
"""


def _item_number(listing_id) -> str:
    """The plain item number, even if eBay wraps it as 'v1|123456789012|0'. Blank if there isn't one."""
    match = re.search(r"\d{9,}", str(listing_id or ""))
    return match.group() if match else ""


@dataclass(frozen=True)
class SiteInfo:
    marketplace: str
    name: str
    option_key: str
    label: str

SITES = (
    SiteInfo("EBAY_US", "ebay.com",    "US",  "US" ),
    SiteInfo("EBAY_GB", "ebay.co.uk",  "UK",  "Ebay UK"),
    SiteInfo("EBAY_AU", "ebay.com.au", "AUS", "AUS"),
    SiteInfo("EBAY_FR", "ebay.fr",     "FR",  "FRA"),
    SiteInfo("EBAY_DE", "ebay.de",     "DE",  "GER"),
    SiteInfo("EBAY_IT", "ebay.it",     "IT",  "ITA"),
    SiteInfo("EBAY_ES", "ebay.es",     "ES",  "SPA"),
)


class EbayImageStore:
    """Uploads images to eBay hosting once per SKU, thread-safely caching the result.

    All EbaySiteDestination instances for the same item share one EbayImageStore,
    so images are uploaded exactly once no matter how many regional sites are enabled.

    When upload_mode.fast_images is True, delegates to a website destination's
    upload_images instead of uploading to eBay. The website destination has its own
    ImageStore, so that path is also deduplicated.
    """

    MAX_RETRIES = 3

    def __init__(self, accounts, upload_config, upload_mode):
        self.accounts = accounts
        self.upload_config = upload_config
        self.upload_mode = upload_mode
        self._image_store = ImageStore()
        self._fast_source = None
        self.oauth = EbayOAuth(accounts)

    def set_fast_source(self, fast_source_fn):
        """Set the callable used instead of eBay hosting when fast_images is on.
        Should be website_dest.upload_images — that function already caches its result,
        so calling it multiple times for the same SKU only uploads once."""
        self._fast_source = fast_source_fn

    def get_images(self, paths: str, sku: str, title: str, display) -> list | None:
        if self.upload_mode.fast_images and self._fast_source:
            return self._fast_source(paths, sku, title, display)
        return self._image_store.get(sku, self._do_upload, paths, sku, display)

    def clear(self, sku: str):
        self._image_store.clear(sku)

    def _do_upload(self, paths: str, sku: str, display) -> list | None:
        path_list = [p for p in paths.split(";") if p]
        if not path_list:
            return None

        if all("http" in path for path in path_list):
            return path_list

        futures = []
        with ThreadPoolExecutor(max_workers=12) as executor:
            for i, path in enumerate(path_list):
                futures.append(executor.submit(self._upload_pic, path, i, sku, display))
                time.sleep(0.5)

        pic_results = [f.result() for f in as_completed(futures)]

        if any(r.status == UploadStatus.FAILURE for r in pic_results):
            return None

        pic_results.sort(key=lambda r: r.pic_id)
        return [r.url for r in pic_results]

    def _upload_pic(self, path, pic_id, sku, display) -> ImageUploadResult:
        with open(path, "rb") as f:
            image_data = f.read()
        files = {"image": (os.path.basename(path), image_data)}
        attempts = 0
        while attempts < self.MAX_RETRIES:
            attempts += 1
            try:
                access_token = self.oauth.get_access_token()
                response = requests.post(
                    MEDIA_UPLOAD_URL,
                    headers={"Authorization": f"Bearer {access_token}"},
                    files=files,
                )
                if response.status_code == HTTPStatus.CREATED:
                    break
                display.push_error(response.text, sku)
            except Exception as error:
                display.push_error(error, sku)
        else:
            display.push_error("Exceeded max retries in uploading images to eBay, unsure why, contact James", sku)
            return ImageUploadResult(UploadStatus.FAILURE, pic_id)

        try:
            url = response.json()["imageUrl"]
            return ImageUploadResult(UploadStatus.SUCCESS, pic_id, url)
        except (KeyError, ValueError) as error:
            display.push_error(error, sku)
            return ImageUploadResult(UploadStatus.FAILURE, pic_id)


class EbaySiteDestination(Destination):
    """Handles item upload to one eBay regional site.

    Seven of these are constructed (one per region), all sharing one EbayImageStore.
    The image store ensures only one eBay image upload happens per item regardless
    of how many regional sites are enabled.
    """

    def __init__(self, site_num: int, accounts, upload_config, image_store: EbayImageStore):
        self.site_num = site_num
        self.site = SITES[site_num]
        self.accounts = accounts
        self.upload_config = upload_config
        self.image_store = image_store

    @property
    def name(self) -> str:
        return self.site.option_key

    @property
    def label(self) -> str:
        return self.site.label

    def has_data(self, item_batch) -> bool:
        return self.site_num < len(item_batch) and bool(item_batch[self.site_num])

    def clear_image_cache(self, sku: str):
        self.image_store.clear(sku)

    def upload_images(self, paths: str, sku: str, title: str, display) -> list | None:
        return self.image_store.get_images(paths, sku, title, display)

    def _unignored_warnings(self, warnings) -> list:
        ignored_codes = set(self.upload_config.ignored_warnings.get(self.site.option_key, []))
        return [w for w in warnings if w and str(w.get("warningCode")) not in ignored_codes]

    def upload_item(self, item_batch, images: list | None, listing_number: int) -> UploadResult:
        details = item_batch[self.site_num]

        policies = self.accounts.policies(self.upload_config.name)

        item_specific_list = []
        for detail in details.specifics:
            prefix, suffix = detail[:3], detail[3:]
            if prefix != "IS_":
                continue
            if self.upload_config.translate_headers:
                item_specific_list.append({
                    "name": self.upload_config.is_names[suffix][self.site_num],
                    "values": [details.specifics[detail]]
                })
            elif details.specifics[detail]:
                item_specific_list.append({
                    "name": suffix,
                    "values": [details.specifics[detail]]
                })

        html = details.html.replace("&nbsp;", "")

        if not policies["payment"][self.site_num]:
            return UploadResult(UploadStatus.FAILURE, message="You haven't specified a payment policy number for all the sites you're attempting to upload to on this account")

        payment_id = policies["payment"][self.site_num]
        shipping_id = policies["shipping"][self.site_num]
        returns_id = policies["returns"][self.site_num]

        item_condition = {"conditionId": details.ebay_condition}
        if details.ebay_condition != "1000":
            item_condition["conditionDescription"] = details.condition_description

        listing_input = {
            "idempotencyKey": uuid.uuid4().hex.upper(),
            "marketplace": self.site.marketplace,
            "sku": details.sku,
            # The same SKU is listed on several marketplaces, so track by listing ID (as Trading did)
            "inventoryTrackingBySku": False,
            "product": {
                "title": details.title,
                "description": html,
                "aspects": item_specific_list,
                "imageUrls": images,
                "itemCondition": item_condition,
                "categories": {
                    "primaryCategoryId": self.upload_config.category_id_map[item_batch.original["IS_Department"]],
                    "storePrimaryCategoryId": details.specifics["eBay Store Category1ID"],
                },
            },
            # Handling time comes from the fulfillment business policy
            "listingTerms": {
                "listingFormat": "FIXED_PRICE",
                "lifecycleTerms": {"listingDurationInDays": "GTC"},
                "itemLocation": {
                    "country": self.upload_config.country,
                    "postalCode": self.upload_config.postcode,
                },
                "paymentTerms": {"businessPolicyId": payment_id},
                "returnTerms": {"businessPolicyId": returns_id},
                "fulfillmentTerms": {"shippingTerms": {"businessPolicy": {"businessPolicyId": shipping_id}}},
            },
            "listingItems": {"items": [{
                "itemTerms": {
                    "pricingTerms": {"fixedPrice": details.price},
                    "availability": {"quantityAvailable": 1},
                },
            }]},
        }
        if VALIDATE_ONLY:
            listing_input["options"] = {"operationMode": "VALIDATE"}

        site_label = f"Listing {listing_number} Upload To {self.site.name}"
        try:
            response = requests.post(
                GRAPHQL_URL,
                headers={
                    "Authorization": f"Bearer {self.image_store.oauth.get_access_token()}",
                    "X-EBAY-C-MARKETPLACE-ID": self.site.marketplace,
                    "Content-Type": "application/json",
                },
                json={"query": CREATE_LISTING_MUTATION, "variables": {"input": listing_input}},
                timeout=120,
            )
            body = response.json()
        except (requests.RequestException, ValueError, RuntimeError) as error:
            return UploadResult(UploadStatus.FAILURE, message=f"{site_label}: {error}")

        result = (body.get("data") or {}).get("createListing")
        if not result:
            return UploadResult(UploadStatus.FAILURE, message=f"{site_label}: Ebay Upload  ---  Failure  ----  {body.get('errors', body)}")

        kind = result.get("__typename")
        if kind == "CreateListingValidationError":
            return UploadResult(UploadStatus.FAILURE, message=f"{site_label}: Ebay Upload  ---  Failure  ----  {result.get('errorMessage')} {result.get('violations')}")
        if kind not in ("CreateListingSuccess", "CreateListingValidationSuccess"):
            return UploadResult(UploadStatus.FAILURE, message=f"{site_label}: Ebay Upload  ---  Unexpected response  ----  {result}")

        outcome = "Validated (not listed)" if kind == "CreateListingValidationSuccess" else "Success"
        website_fields = {}
        remaining_warnings = self._unignored_warnings(result.get("warnings") or [])
        if kind == "CreateListingSuccess":
            listing_id = (result.get("listing") or {}).get("listingId")
            website_fields["ebay_item_id"] = _item_number(listing_id)
            if not website_fields["ebay_item_id"]:
                remaining_warnings.append(f"Listed, but no item number could be read from {listing_id!r}")
        if remaining_warnings:
            return UploadResult(UploadStatus.WARNING, f"{site_label}: {outcome}  ---  Warning  ----  {remaining_warnings}", website_fields)
        return UploadResult(UploadStatus.SUCCESS, f"{site_label}: {outcome}", website_fields)
