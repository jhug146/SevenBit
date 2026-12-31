from __future__ import annotations

import csv
import io
import json
import logging
import pathlib
import threading

import requests

from upload.destinations.image_store import ImageStore
from upload.destinations.base import Destination
from upload.destinations.unreported import UnreportedStore
from upload.models.upload_result import UploadResult, UploadStatus

log = logging.getLogger(__name__)


class WebsiteDestination(Destination):
    """Handles image and item uploads to a custom website (e.g. lovedjeans.co.uk)."""

    def __init__(self, upload_config, account_config, unreported: UnreportedStore | None = None):
        self.upload_config = upload_config
        self.account_config = account_config
        self.client = requests.session()
        self._image_store = ImageStore()
        self._unreported = unreported or UnreportedStore()
        self._send_lock = threading.Lock()  # so an old upload can't overwrite a newer one of the same SKU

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

    @property
    def uploads_last(self) -> bool:
        return True

    def clear_image_cache(self, sku: str):
        self._image_store.clear(sku)

    def upload_images(self, paths: str, sku: str, title: str, display) -> list | None:
        return self._image_store.get(sku, self._do_upload_images, paths, sku, title, display)

    def _do_upload_images(self, paths: str, sku: str, title: str, display, client=None) -> list | None:
        client = client or self.client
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
                response = client.post(url, data=data, timeout=300)
            else:
                images = {}
                for i, name in enumerate(path_list):
                    with open(pathlib.Path(name), "rb") as f:
                        images[f"file{i}"] = f.read()
                response = client.post(url, data=data, files=images, timeout=300)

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

    def _make_record(self, item_batch, images) -> dict:
        """Everything needed to tell the website about this upload, now or later. Holds no logins."""
        item = item_batch.original
        to_upload = {}
        for key, value in self.upload_config.field_mapping.items():
            to_upload[value] = item[key]

        to_upload["paths"] = ";" * (item_batch.images.count(";") - 1)
        for key in ("ebay_item_id", "vinted_status", "vinted_url"):
            to_upload[key] = item_batch.website_fields.get(key, "")
        return {
            "account": self.account_config.current_key,
            "sku": item_batch.sku,
            "title": item_batch.title,
            "photos": item_batch.images if images is None else "",  # only if they still need sending
            "item": to_upload,
        }

    def _save(self, item_batch, record) -> bool:
        try:
            if item_batch.unreported_path is None:
                item_batch.unreported_path = self._unreported.new_path(item_batch.sku)
            self._unreported.save(item_batch.unreported_path, record)
            return True
        except OSError:
            log.warning("Could not save the upload of %s", item_batch.sku, exc_info=True)
            return False

    def note_results(self, item_batch, images):
        """Save what is known so far, in case the app closes before the website is told."""
        try:
            self._save(item_batch, self._make_record(item_batch, images))
        except Exception:  # upload_item hits the same problem and reports it
            log.warning("Could not note the upload of %s", item_batch.sku, exc_info=True)

    def _post_item(self, item: dict) -> str:
        """Send one item and return the reply. Raises if there isn't one."""
        website_data = self.account_config.website_item
        # Not self.client, because this may run in the background during an upload
        return requests.post(
            self.account_config.website_url + website_data["url"],
            data={
                "item": json.dumps(item),
                "username": website_data["username"],
                "password": website_data["password"]
            },
            timeout=60,
        ).text

    def upload_item(self, item_batch, images, listing_number: int) -> UploadResult:
        record = self._make_record(item_batch, images)
        saved = self._save(item_batch, record)
        with self._send_lock:
            try:
                for path, older in self._unreported.load(record["account"]):
                    if older["sku"] == record["sku"] and path != item_batch.unreported_path:
                        self._send_saved(path, older)
                reply = self._post_item(record["item"])
                if "Success" in reply:
                    if saved:
                        item_batch.unreported_path.unlink(missing_ok=True)
                    return UploadResult(UploadStatus.SUCCESS, message="Website returned: " + reply)
                problem = "Website returned: " + reply
            except Exception as e:
                problem = str(e)
        note = ("Saved, and will be sent to the website next time you upload" if saved
                else "It could NOT be saved to send later, so upload it to the website again")
        return UploadResult(UploadStatus.FAILURE, message=f"{problem}  ---  {note}")

    def _send_saved(self, path, record, display=None) -> bool:
        """Report an earlier upload. Its file is only deleted once the website confirms it.
        Photos are only sent when there's a display to report problems to, as they can be slow."""
        if display and record["photos"]:
            if self._do_upload_images(record["photos"], record["sku"], record["title"], display, requests) is not None:
                record["photos"] = ""
                self._unreported.save(path, record)
        if "Success" not in self._post_item(record["item"]):
            return False
        path.unlink(missing_ok=True)
        return True

    def start_catching_up(self, display):
        # Listed now, before this upload starts saving records of its own
        waiting = self._unreported.load(self.account_config.current_key)
        if waiting:
            threading.Thread(target=self._catch_up, args=(waiting, display), daemon=True).start()

    def _catch_up(self, waiting, display):
        sent = 0
        for path, record in waiting:
            try:
                with self._send_lock:
                    if self.account_config.current_key != record["account"]:
                        break  # the account was switched, so the login no longer matches
                    if not path.exists() or self._send_saved(path, record, display):
                        sent += 1
            except Exception:
                log.warning("Could not report the earlier upload of %s", record["sku"], exc_info=True)
        message = f"Earlier uploads now recorded on the website: {sent} of {len(waiting)}"
        if sent < len(waiting):
            message += ". The rest will be tried again next time you upload"
        display.push_error(message, "")
