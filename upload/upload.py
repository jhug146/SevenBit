from concurrent.futures import ThreadPoolExecutor, as_completed
import re
import threading
import time
from dataclasses import dataclass
from typing import Callable

from upload.models.upload_result import UploadResult, UploadStatus


@dataclass
class UploadCallbacks:
    on_validation_error: Callable
    on_request_options: Callable
    on_tick: Callable
    on_error: Callable


def chunkstring(string, length):
    return (string[0+i:length+i] for i in range(0, len(string), length))

SKU_LENGTH = 9
MAX_DELAY_MINUTES = 24 * 60


def parse_delay(raw: str) -> float:
    """Turn what the user typed into a number of minutes. Blank means no delay.
    Raises ValueError with a message to show them."""
    text = raw.strip()
    if not text:
        return 0.0
    # Stricter than float(), which also takes "nan", "inf", "1e5" and "1_0"
    if not re.fullmatch(r"[0-9]+(\.[0-9]*)?|\.[0-9]+", text):
        raise ValueError("Enter the delay as a number of minutes, such as 5 or 1.5")
    minutes = float(text)
    if minutes > MAX_DELAY_MINUTES:
        raise ValueError(f"The delay can't be more than {MAX_DELAY_MINUTES} minutes (24 hours)")
    return minutes


class Upload:
    def __init__(self, accounts, translator, make_display, upload_changer, upload_config, destinations, item_list,
                 upload_callbacks: UploadCallbacks):
        self.accounts = accounts
        self.upload_config = upload_config
        self.upload_mode = upload_changer
        self.item_list = item_list
        self.translator = translator
        self.make_display = make_display
        self.all_dests = destinations
        self.stop_upload = False
        self.upload_begin = ""
        self.on_validation_error = upload_callbacks.on_validation_error
        self.on_request_options = upload_callbacks.on_request_options
        self.on_tick = upload_callbacks.on_tick
        self.on_error = upload_callbacks.on_error

    def update_connections(self):
        for dest in self.all_dests:
            dest.update_connection()
        self.upload_mode.apply_allowed_destinations(self.accounts.allowed_destinations)

    def upload_items(self, en_listings, delay_minutes=0.0):
        # Closing the progress window of a finished upload also asks for a stop, which must not
        # stop this one. If the last upload is still running, its stop is left in place.
        previous = getattr(self, "items_thread", None)
        if previous is None or not previous.is_alive():
            self.stop_upload = False
        self.items_thread = threading.Thread(target=self.upload_items_thread, args=(en_listings, delay_minutes))
        self.items_thread.start()

    def upload_items_thread(self, en_listings, delay_minutes=0.0):
        try:
            listings = self.translator.translate(en_listings)
        except RuntimeError as e:  # no exchange rates
            self.on_error(f"Nothing was uploaded. {e}")
            return
        self.listing_number = 0
        self.display = self.make_display(listings, self)
        try:
            for dest in self.all_dests:
                if self.upload_mode.is_destination_enabled(dest.name):
                    dest.start_catching_up(self.display)
            self._upload_listings(listings, delay_minutes)
        finally:
            # A stop during the last item must not carry over and stop the next upload
            self.stop_upload = False

    def _upload_listings(self, listings, delay_minutes):
        for self.listing_number, item_batch in enumerate(listings, 1):
            enabled_dests = self._enabled_dests(item_batch)
            if not self._wait(max((d.seconds_until_ready() for d in enabled_dests), default=0)):
                return
            if self.stop_upload:
                self.on_error(f"Upload stopped on this SKU: {item_batch.sku}")
                break

            for dest in self.all_dests:
                dest.clear_image_cache(item_batch.sku)

            image_results = self._upload_images(item_batch, enabled_dests)
            if image_results is None:
                continue

            feedback = self._upload_to_all(item_batch, enabled_dests, image_results)
            worst_error = self._process_feedback(feedback, item_batch.sku)
            self.display.set_item_status(self.listing_number - 1, worst_error)
            self.on_tick()

            if delay_minutes and self.listing_number < len(listings):
                if not self._wait_before(listings[self.listing_number].sku, delay_minutes):
                    return

    def _wait_before(self, next_sku, minutes) -> bool:
        """Pause between items, ending early if Stop Upload is pressed.
        Returns False if the app was closed, as this thread would otherwise carry on uploading."""
        self.display.push_error(f"Waiting {minutes:g} minute{'' if minutes == 1 else 's'} before this item", next_sku)
        return self._wait(minutes * 60)

    def _wait(self, seconds) -> bool:
        end = time.monotonic() + seconds
        while not self.stop_upload:
            if not threading.main_thread().is_alive():
                return False
            remaining = end - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(remaining, 0.5))
        return True

    def _enabled_dests(self, item_batch):
        return [
            d for d in self.all_dests
            if self.upload_mode.is_destination_enabled(d.name)
            and d.has_data(item_batch)
        ]

    def _upload_images(self, item_batch, enabled_dests):
        # EbaySiteDestinations share one EbayImageStore so only the first triggers
        # a real upload — the rest return the cached result instantly. WebsiteDestination
        # also caches, so it uploads at most once even in fast_images mode.
        image_results = {}
        for dest in enabled_dests:
            images = dest.upload_images(item_batch.images, item_batch.sku, item_batch.title, self.display)
            if images is None and (dest.fail_on_image_error or self.upload_mode.fast_images):
                self.display.set_item_status(self.listing_number - 1, UploadStatus.FAILURE)
                return None
            image_results[dest] = images
        return image_results

    def _upload_to_all(self, item_batch, enabled_dests, image_results):
        """Upload to the marketplaces in parallel, then tell the website how they went."""
        def upload_to(dest):
            try:
                return dest.upload_item(item_batch, image_results[dest], self.listing_number)
            except Exception as e:  # the website must still hear about the other destinations
                return UploadResult(UploadStatus.FAILURE, message=f"{dest.label}: {type(e).__name__}: {e}")

        first = [d for d in enabled_dests if not d.uploads_last]
        last = [d for d in enabled_dests if d.uploads_last]
        fields = item_batch.website_fields = {}
        with ThreadPoolExecutor() as executor:
            futures = {executor.submit(upload_to, dest): dest for dest in first}
            for future in as_completed(futures):
                for key, value in future.result().website_fields.items():
                    # eBay UK's number beats other sites'
                    if not fields.get(key) or (value and futures[future].name == "UK"):
                        fields[key] = value
                for dest in last:
                    dest.note_results(item_batch, image_results[dest])
        feedback = [future.result() for future in futures]

        # Not in the executor, which refuses new work once the app's window has been closed
        return feedback + [upload_to(dest) for dest in last]

    def _process_feedback(self, feedback, sku):
        worst_error = UploadStatus.SUCCESS
        for result in feedback:
            if result.status == UploadStatus.FAILURE:
                worst_error = UploadStatus.FAILURE
                if result.message:
                    self.display.push_error(result.message, sku)
            elif result.status == UploadStatus.WARNING and worst_error != UploadStatus.FAILURE:
                worst_error = UploadStatus.WARNING
                if result.message:
                    self.display.push_error(result.message, sku)
        return worst_error

    def set_upload(self, value):
        self.stop_upload = value

    def request_upload(self):
        if not isinstance(self.item_list.items, list):
            return

        error_line_nums = []
        for i, item in enumerate(self.item_list.items):
            is_title_long = len(item.title) > self.upload_config.max_title_length
            is_price_over = float(item.price) > self.upload_config.max_price
            is_price_under = float(item.price) < self.upload_config.min_price

            if any((is_title_long, is_price_under, is_price_over)):
                error_line_nums.append(i)

        if error_line_nums:
            self.on_validation_error(error_line_nums, True)
        else:
            self.on_request_options(self, self.upload_begin)

    def upload_all(self, delay_minutes=0.0):
        self.upload_items(self.item_list.items, delay_minutes)

    def upload_skus(self, raw: str, delay_minutes=0.0):
        if "," in raw:
            skus = [x.strip().upper() for x in raw.split(",")]
        else:
            skus = [x for x in chunkstring(raw.strip(), SKU_LENGTH)]
        items = [item for item in self.item_list.items if item.sku.upper() in skus]
        if items:
            self.upload_items(items, delay_minutes)
        else:
            self.on_error("None of these SKUs were found")

    def upload_from(self, start: str, end: str = "", delay_minutes=0.0):
        start_point = None
        end_point = None
        for i, item in enumerate(self.item_list.items):
            if item.sku.upper() in start.upper():
                start_point = i
            if end and item.sku.upper() in end.upper():
                end_point = i

        if start_point is None:
            self.on_error("The start SKU was not found")
            return

        if end and end_point is None:
            self.on_error("The end SKU was not found")
            return

        if end_point is not None:
            self.upload_items(self.item_list.items[start_point : end_point + 1], delay_minutes)
        else:
            self.upload_items(self.item_list.items[start_point:], delay_minutes)
