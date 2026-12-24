from __future__ import annotations

import csv
import io
import json
import pathlib
import requests

from upload.destinations.image_store import ImageStore
from upload.destinations.base import Destination
from upload.models.upload_result import UploadResult, UploadStatus


class WebsiteDestination(Destination):
    """Handles image and item uploads to a custom website (e.g. lovedjeans.co.uk)."""

    def __init__(self, upload_config, account_config):
        self.upload_config = upload_config
        self.account_config = account_config
        self.client = requests.session()
        self._image_store = ImageStore()

    @property
    def name(self) -> str:
        return "SQL"

    @property
    def label(self) -> str:
        return "Loved Jeans"

    @property
    def fail_on_image_error(self) -> bool:
        # A website image failure is reported in the display but does not abort the
        # item — the item upload continues. eBay fast_images mode still works
        # correctly because the EbayImageStore calls this method directly and will
        # propagate the None to the EbaySiteDestination, which does fail on None.
        return False

    def clear_image_cache(self, sku: str):
        self._image_store.clear(sku)

    def upload_images(self, paths: str, sku: str, title: str, display) -> list | None:
        return self._image_store.get(sku, self._do_upload_images, paths, sku, title, display)

    def _do_upload_images(self, paths: str, sku: str, title: str, display) -> list | None:
        website_data = self.account_config.website_images
        url = self.account_config.website_url + website_data["url"]

        path_list = [p for p in paths.split(";") if p]
        if not path_list:
            display.push_error(Exception(f"No image paths provided for {sku}"), sku)
            return None

        using_urls = "http" in path_list[0]
        data = {
            "username": website_data["username"],
            "password": website_data["password"],
            "sku": sku,
            "title": title,
            "urls": json.dumps(path_list) if using_urls else "file"
        }

        try:
            if using_urls:
                response = self.client.post(url, data=data)
            else:
                images = {}
                for i, name in enumerate(path_list):
                    with open(pathlib.Path(name), "rb") as f:
                        images[f"file{i}"] = f.read()
                response = self.client.post(url, data=data, files=images)

            response.raise_for_status()

            PREFIX = "Success - Images uploaded: "
            if not response.text.startswith(PREFIX):
                raise Exception(f"Unexpected image upload response: {response.text!r}")
            result = json.loads(response.text[len(PREFIX):])

            if isinstance(result, list):
                return result
            raise Exception(f"Image upload error - Unable to parse {response.text}")

        except Exception as e:
            display.push_error(e, sku)
            return None

    def vinted_sales_csv(self, start=None, end=None):
        """Download the Vinted sales between two days (inclusive), or all of them.
        Returns the CSV as bytes and the number of items sold. Raises if the website refuses."""
        website_data = self.account_config.website_item
        data = {"username": website_data["username"], "password": website_data["password"]}
        if start:
            data["from"] = start.isoformat()
        if end:
            data["to"] = end.isoformat()

        # Not self.client, because this runs in the background and may overlap an upload
        response = requests.post(self.account_config.website_url + "/get_csv_vinted/", data=data, timeout=60)
        if response.status_code == 403:
            raise Exception("The website refused the login for this account.")
        response.raise_for_status()

        rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"), newline="")))
        if not rows or "order_number" not in rows[0]:
            raise Exception("The website didn't return a sales file.")
        return response.content, sum(1 for row in rows[1:] if row)

    def upload_item(self, item_batch, images, listing_number: int) -> UploadResult:
        item = item_batch.original
        website_data = self.account_config.website_item
        to_upload = {}
        for key, value in self.upload_config.field_mapping.items():
            to_upload[value] = item[key]

        to_upload["paths"] = ";" * (item_batch.images.count(";") - 1)
        try:
            response = self.client.post(
                self.account_config.website_url + website_data["url"],
                data={
                    "item": json.dumps(to_upload),
                    "username": website_data["username"],
                    "password": website_data["password"]
                }
            )
            status = UploadStatus.SUCCESS if "Success" in response.text else UploadStatus.FAILURE
            return UploadResult(status, message="Website returned: " + response.text)
        except Exception as e:
            return UploadResult(UploadStatus.FAILURE, message=str(e))
