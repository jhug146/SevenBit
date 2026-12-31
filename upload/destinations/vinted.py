from __future__ import annotations

import html
import logging
import re
import string
import time
import random
import threading
import pathlib

from upload.destinations.sku_codec import encode_sku

import tempfile

from PIL import Image
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import StaleElementReferenceException, TimeoutException

from upload.destinations.base import Destination
from upload.destinations.vinted_form import (
    FIELDS, FORM_MARKERS, MENU_KEYS, FormError, describe_field, discover_field, find_field, find_now, name_field,
    read_options, read_value, save_fields, set_value, shows_only_option, shows_option, text_matches,
)
from upload.destinations.vinted_health import FormCapture, HealthReport, HealthStatus, HealthStore
from upload.models.upload_result import UploadResult, UploadStatus

log = logging.getLogger(__name__)


def _chrome_major_version() -> int | None:
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Google\Chrome\BLBeacon")
        version, _ = winreg.QueryValueEx(key, "version")
        return int(version.split(".")[0])
    except Exception:
        return None




def _strip_html(text: str) -> str:
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html.unescape(text)
    return ' '.join(text.split())


def _title_case(text: str) -> str:
    """Like str.title() but doesn't capitalise the letter after an apostrophe (e.g. Levi's not Levi'S)."""
    return re.sub(r"'([A-Z])", lambda m: "'" + m.group(1).lower(), text.title())


def _dedup_words(text: str) -> str:
    seen = set()
    words = []
    for word in text.split():
        if word.lower() not in seen:
            seen.add(word.lower())
            words.append(word)
    return " ".join(words)


def _vinted_price(item) -> str:
    return str(int((float(item.price) - 2.40) / 1.06 + 3.00))


def _build_vinted_title(item, sku_tag: str) -> str:
    waist = _get(item, "Waist").strip()
    leg = _get(item, "Inside Leg").strip()
    size = f"W{waist} x L{leg}" if waist and leg else item["IS_Size"]
    model = _title_case(item['IS_Model'])
    style = _title_case(item['IS_Style'])
    fit = _title_case(item['IS_Fit'])
    colour = _title_case(item['IS_Colour'])
    prefix = "NEW " if item.ebay_condition == "1000" else ""
    jeans = "Stretch Jeans" if _get(item, "IS_Features") == "Stretch" else "Jeans"
    # Size is left out of the de-duplication, or "32 x 32" would lose its leg
    head = _dedup_words(f"{prefix}{model} {style} {fit} {jeans}")
    head_words = {w.lower() for w in head.split()}
    colour = _dedup_words(" ".join(w for w in colour.split() if w.lower() not in head_words))
    return " ".join(p for p in (head, size.strip(), colour) if p) + f" #{sku_tag}"


_CONDITION_REWRITES = [
    # ── Main condition phrases ────────────────────────────────────────────────
    (re.compile(r"in very\s+good condition with no wear at the hems,?\s*please note that they have been taken up from their original length", re.I),
     "Very good condition. Hems have been taken up from original length"),
    (re.compile(r"in good condition with no wear at the hems,?\s*please note that they have been taken up from their original length", re.I),
     "Good condition. Hems have been taken up from original length"),
    (re.compile(r"in good condition apart from some wear on the seam between the legs", re.I),
     "Good condition with some inner seam wear"),
    (re.compile(r"in good very condition with a bit of wear at the hems", re.I),
     "Good condition with some hem wear"),
    (re.compile(r"in good condition with a bit of wear around the edges \(pictured\)", re.I),
     "Good condition. Light edge wear visible in photos"),
    (re.compile(r"in good condition with no wear to the hems", re.I),
     "Good condition, hems intact"),
    (re.compile(r"in good condition with no wear at the hems", re.I),
     "Good condition, hems intact"),
    (re.compile(r"in reasonable condition with a bit of wear around the edges \(pictured\)", re.I),
     "Fair condition with some edge wear visible in photos"),
    (re.compile(r"in very\s+good condition", re.I),
     "Very good condition"),
    (re.compile(r"in good condition", re.I),
     "Good condition"),
    (re.compile(r"brand new with tags", re.I),
     "Brand new, tags still attached"),
    # ── Sizing notes ─────────────────────────────────────────────────────────
    (re.compile(r"these jeans do measure longer in the leg than the label suggests[^.]*\.?", re.I),
     "Leg measures longer than the label size"),
    (re.compile(r"these jeans do measure shorter in the leg than the label suggests[^.]*\.?", re.I),
     "Leg measures shorter than the label size"),
    (re.compile(r"these jeans do measure slightly bigger at the waist than the label suggests[^.]*\.?", re.I),
     "Waist measures slightly larger than the label size"),
    (re.compile(r"please note that they are\s+a bit bigger at the waist and longer in the leg[^.]*\.?", re.I),
     "Waist and leg both measure larger than the label"),
    (re.compile(r"please note that they are\s+a bit smaller at the waist and shorter in the leg[^.]*\.?", re.I),
     "Waist and leg both measure smaller than the label"),
    # ── Standalone notes ─────────────────────────────────────────────────────
    (re.compile(r"please note that they have been taken up from their original length\.?", re.I),
     "Hems have been taken up from original length"),
    (re.compile(r"please note that ther[ea]\s+r?e?\s+a few faint bleach marks on the l[eg]+s?\.?", re.I),
     "A few faint bleach marks on the legs"),
    (re.compile(r"quite a lightweight denim", re.I),
     "Lightweight denim"),
    (re.compile(r"very very dark blue almost black", re.I),
     "Very dark blue, almost black"),
    (re.compile(r"american sizing", re.I),
     "American sizing"),
    (re.compile(r"small for size,?\s*possibly a (W?\d+)", re.I),
     r"Comes up small, likely a \1"),
    (re.compile(r"big for size,?\s*possibly a (W?\d+)", re.I),
     r"Comes up large, likely a \1"),
    # ── Cleanup ──────────────────────────────────────────────────────────────
    (re.compile(r"\s*[--]\s*please see actual measurements?\.?", re.I), ""),
    (re.compile(r"\s*please see actual measurements?\.?", re.I), ""),
]


def _rewrite_condition(text: str) -> str:
    text = text.strip()
    for pattern, replacement in _CONDITION_REWRITES:
        text = pattern.sub(replacement, text)
    return text.strip()


def _get(item, key: str) -> str:
    try:
        return item[key] or ""
    except (KeyError, IndexError):
        return ""


def _to_cm(inches: str) -> str:
    try:
        return str(round(float(inches) * 2.54))
    except (ValueError, TypeError):
        return ""


def _build_vinted_description(item) -> str:
    model   = _get(item, "IS_Model")
    fit     = _get(item, "IS_Fit")
    colour  = _get(item, "IS_Colour")
    style    = _get(item, "IS_Style")
    material = _get(item, "IS_Exact Material") or _get(item, "IS_Material")
    closure  = _get(item, "IS_Closure")
    wash     = _get(item, "IS_Fabric Wash")
    tag_w    = _get(item, "Tag W")
    tag_l    = _get(item, "Tag L")
    waist    = _get(item, "Waist")
    leg      = _get(item, "Inside Leg")
    out_leg  = _get(item, "Out. Leg")
    rise     = _get(item, "Rise")
    hem      = _get(item, "Hem")

    parts = []

    # Opening line
    prefix = "NEW " if item.ebay_condition == "1000" else ""
    first_line = f"{prefix}{model} {style} {fit} {colour} Jeans." if style else f"{prefix}{model} {fit} {colour} Jeans."
    parts.append(_dedup_words(first_line.rstrip(".")) + ".")

    parts.append(f"Measured waist size: {waist}\" ({_to_cm(waist)}cm)")
    parts.append(f"Measured inside leg: {leg}\" ({_to_cm(leg)}cm)")

    def _differs(a, b):
        def _num(v):
            return float(re.sub(r'^[^\d.]+', '', str(v).strip()))
        try:
            return abs(_num(a) - _num(b)) >= 0.5
        except (ValueError, TypeError):
            return False

    if (tag_w and waist and _differs(tag_w, waist)) or (tag_l and leg and _differs(tag_l, leg)):
        parts.append("*** Please note these jeans have been listed as the measured size for a better fit and this differs from the tag size ***")

    # Tag vs actual size
    if tag_w:
        line = f"Tag size: W{tag_w}"
        if tag_l:
            line += f" L{tag_l}"
        parts.append(line)

    # Additional measurements
    extras = []
    if out_leg:
        extras.append(f"outside leg {out_leg}\"")
    if rise:
        extras.append(f"rise {rise}\"")
    if hem:
        extras.append(f"hem {hem}\"")
    if extras:
        parts.append("Additional measurements: " + ", ".join(extras) + ".")

    # Condition notes
    conditions = [_rewrite_condition(c) for c in item.conditions if c and c.strip()]
    conditions = [c for c in conditions if c]
    if conditions:
        parts.append("Condition: " + ". ".join(conditions))

    if material:
        parts.append(f"Material: {material}")
    if closure:
        parts.append(f"Fly: {closure}")
    if wash:
        parts.append(f"Wash code: {wash}")

    return "\n\n".join(parts)


def _xpath_str(text: str) -> str:
    """Return an XPath string literal that safely handles single quotes (e.g. Levi's)."""
    if "'" not in text:
        return f"'{text}'"
    parts = text.split("'")
    tokens = []
    for i, part in enumerate(parts):
        if part:
            tokens.append(f"'{part}'")
        if i < len(parts) - 1:
            tokens.append('"\'"')
    return "concat(" + ", ".join(tokens) + ")"


def _human_delay(low=0.4, high=1.4):
    time.sleep(random.uniform(low, high))


def _move_to(driver, element):
    """Hover element, first wheel-scrolling in human-sized steps if it's off-screen
    (avoids 'move target out of bounds')."""
    _offscreen_js = (
        "const r = arguments[0].getBoundingClientRect();"
        "const m = 140;"  # Vinted's header covers the top 120px or so
        "if (r.top < m) return r.top - m - Math.random() * 80;"
        "if (r.bottom > window.innerHeight - m) return r.bottom - window.innerHeight + m + Math.random() * 80;"
        "return 0;"
    )
    for _ in range(40):
        remaining = driver.execute_script(_offscreen_js, element)
        if not remaining:
            break
        step = int(min(abs(remaining), random.randint(80, 180)))
        ActionChains(driver).scroll_by_amount(0, step if remaining > 0 else -step).perform()
        time.sleep(random.uniform(0.03, 0.09))
    time.sleep(random.uniform(0.15, 0.35))
    ActionChains(driver).move_to_element(element).perform()


def _wander_mouse(driver):
    """Move the mouse to a few random nearby positions to simulate idle movement."""
    try:
        body = driver.find_element(By.TAG_NAME, "body")
        for _ in range(random.randint(2, 5)):
            x = random.randint(-150, 150)
            y = random.randint(-80, 80)
            ActionChains(driver).move_to_element_with_offset(body, x, y).perform()
            time.sleep(random.uniform(0.1, 0.35))
    except Exception:
        pass


def _perturb_image(path: str) -> str:
    """Return a temp copy of the image with imperceptible pixel noise to change its hash."""
    img = Image.open(path).convert("RGB")
    pixels = img.load()
    w, h = img.size
    for _ in range(max(1, int(w * h * 0.001))):
        x, y = random.randint(0, w - 1), random.randint(0, h - 1)
        r, g, b = pixels[x, y]
        channel = random.randint(0, 2)
        delta = random.choice([-1, 1])
        if channel == 0:
            r = max(0, min(255, r + delta))
        elif channel == 1:
            g = max(0, min(255, g + delta))
        else:
            b = max(0, min(255, b + delta))
        pixels[x, y] = (r, g, b)
    with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
        tmp_path = tmp.name
    img.save(tmp_path, "JPEG", quality=95)
    return tmp_path


def _vinted_category(item) -> tuple:
    """Return (department, category) as named in Vinted's category menu."""
    style = item["IS_Style"]
    fit = item["IS_Fit"]
    if item["IS_Department"] != "Men":
        if style in ("Bootcut", "Flared", "Wide-Leg"):
            return "Women", "Flared jeans"
        if style == "Boyfriend":
            return "Women", "Boyfriend jeans"
        if style in ("Skinny", "Tapered"):
            return "Women", "Skinny jeans"
        return "Women", "Straight jeans"
    if style == "Skinny":
        return "Men", "Skinny jeans"
    if style != "Straight" and fit == "Slim":
        return "Men", "Slim fit jeans"
    return "Men", "Straight fit jeans"


class VintedDestination(Destination):
    """Uploads items to Vinted via browser automation (undetected-chromedriver).

    The Chrome session is persistent: the user logs in once and the profile
    is reused on subsequent runs.  All uploads are serialised with a lock
    because a single driver instance cannot be driven concurrently.

    To start a session for the first time, call ensure_browser() and log in
    to Vinted in the opened browser before triggering any uploads.
    """

    _SELL_URL = "https://www.vinted.co.uk/items/new"
    _ITEM_URL = "https://www.vinted.co.uk/items/"
    _NEWEST_LISTINGS_URL = ("https://www.vinted.co.uk/api/v2/wardrobe/69028568/items"  # sarahughff's shop
                            "?page=1&per_page=20&order=newest_first")
    _BROWSE_URLS = [
        "https://www.vinted.co.uk/",
        "https://www.vinted.co.uk/catalog?search_text=jeans",
        "https://www.vinted.co.uk/member/inbox",
    ]

    def __init__(self, upload_config, health_store: HealthStore | None = None):
        self._health = health_store or HealthStore()
        self._timeout = 20          # seconds to wait for a field or option
        self._login_timeout = 600   # seconds to wait for the user to log in
        self._fallbacks_used = []
        self._capture = None        # FormCapture while a health check is running
        self._renamed = {}          # key -> original Field, for new names being tried by a check
        self._profile_dir = upload_config.vinted_profile_dir
        self._condition_labels = upload_config.condition_labels
        self._driver = None
        self._display = None
        self._lock = threading.Lock()
        self._upload_count = 0
        self._next_long_pause_at = random.randint(3, 6)
        self._ready_at = 0.0        # time.monotonic() when the next item may start
        self._refused = ""          # set if Vinted refuses a request, which stops uploads until a restart

    @property
    def name(self) -> str:
        return "Vinted"

    @property
    def label(self) -> str:
        return "Vinted"

    @property
    def fail_on_image_error(self) -> bool:
        return False

    def ensure_browser(self):
        """Start the Chrome browser if it is not already running."""
        if self._driver is not None:
            try:
                self._driver.current_url
            except Exception:  # the window was closed, so start a new one
                try:
                    self._driver.quit()
                except Exception:
                    pass
                self._driver = None
        if self._driver is None:
            import undetected_chromedriver as uc  # slow to load, so only when Chrome is needed
            profile_path = pathlib.Path(self._profile_dir).resolve()
            profile_path.mkdir(parents=True, exist_ok=True)
            options = uc.ChromeOptions()
            options.add_argument(f"--user-data-dir={profile_path}")
            options.add_argument("--start-maximized")
            options.add_argument("--window-size=1920,1080")
            self._driver = uc.Chrome(options=options, version_main=_chrome_major_version())
            _human_delay(1.5, 2.5)
            self._driver.get(self._SELL_URL)

    def _close_browser(self):
        """Close Chrome. The next check or upload starts it again."""
        driver, self._driver = self._driver, None
        if driver is None:
            return
        try:
            # Ask Chrome to exit first: quit() kills it, which can lose the saved login
            driver.execute_cdp_cmd("Browser.close", {})
            time.sleep(1)
        except Exception:
            pass
        try:
            driver.quit()
        except Exception:
            log.warning("Vinted: could not close Chrome", exc_info=True)

    def upload_images(self, paths: str, sku: str, title: str, display) -> list | None:
        """Vinted images are uploaded as local files inside upload_item.
        This just parses the paths so upload_item can pass them to the file input."""
        self._display = display
        path_list = [p for p in paths.split(";") if p]
        return path_list or None

    def seconds_until_ready(self) -> float:
        return max(0.0, self._ready_at - time.monotonic())

    def upload_item(self, item_batch, images: list | None, listing_number: int) -> UploadResult:
        result = self._upload_item(item_batch, images)
        result.website_fields["vinted_status"] = {
            UploadStatus.SUCCESS: "uploaded", UploadStatus.WARNING: "draft", UploadStatus.FAILURE: "failed",
        }[result.status]
        return result

    def _upload_item(self, item_batch, images: list | None) -> UploadResult:
        item = item_batch.original
        with self._lock:
            try:
                blocked = self._refused or self._check_before_upload()
            except Exception as e:
                blocked = f"form check could not finish, so nothing was uploaded: {e}"
            if blocked:
                return UploadResult(UploadStatus.FAILURE, message=f"Vinted: {blocked}")
            self._log_step(f"=== upload {item.sku} ===")
            try:
                result = self._do_upload(item, images)
            except Exception as e:
                result = UploadResult(UploadStatus.FAILURE, message=f"Vinted: {e}")
            self._log_step(f"upload result: {result.message}")
            self._upload_count += 1
            if self._upload_count >= self._next_long_pause_at:
                pause = random.uniform(300, 600)  # 5–10 min break every few items
                self._upload_count = 0
                self._next_long_pause_at = random.randint(3, 6)
            else:
                pause = random.uniform(45, 150)
            # The upload queue does the waiting, so the website hears about this item first
            self._ready_at = time.monotonic() + pause
            if result.status is UploadStatus.SUCCESS:
                result.website_fields["vinted_url"] = self._find_listing_url(item.sku)
        return result

    def _find_listing_url(self, sku: str) -> str:
        """Look for the new listing in the shop. Returns '' if it can't be found."""
        code = f"#{encode_sku(sku)}"
        try:
            for _ in range(2):
                _human_delay(55, 75)  # new listings take a moment to appear
                reply = self._fetch_newest_listings()
                self._log_step(f"find {code}: status {reply['status']}")
                if reply["status"] in (403, 429):
                    self._refused = ("uploads are stopped because Vinted refused a request "
                                     f"({reply['status']}). Check Vinted in the browser, then restart SevenBit")
                    self._notify(f"Vinted: {self._refused}")
                    return ""
                ids = [int(i["id"]) for i in reply["items"] or []
                       if i["title"].strip().endswith(code)
                       and not (i.get("is_draft") or i.get("is_closed") or i.get("is_hidden"))]
                if ids:
                    return f"{self._ITEM_URL}{max(ids)}"
            self._notify(f"Vinted: {sku} was uploaded, but its listing couldn't be found to get the link")
        except Exception as e:  # the item is already uploaded, so this mustn't count as a failure
            log.warning("Vinted: could not look up %s", sku, exc_info=True)
            self._log_step(f"find {code}: {type(e).__name__}: {str(e)[:300]}")
        return ""

    def _fetch_newest_listings(self) -> dict:
        """Ask Vinted for the shop's newest listings, from the logged-in page.
        Returns the HTTP status (0 if there was no reply) and the items (None if unreadable)."""
        return self._driver.execute_async_script("""
            const done = arguments[arguments.length - 1];
            fetch(arguments[0], {headers: {Accept: 'application/json'}})
                .then(async r => done({status: r.status, items: (await r.json().catch(() => ({}))).items || null}))
                .catch(() => done({status: 0, items: null}));""", self._NEWEST_LISTINGS_URL)

    def _notify(self, message: str):
        if self._display:
            self._display.push_error(message, "")

    def _log_step(self, message: str):
        """Add a line to vinted_checks/progress.log straight away, so that a run which
        freezes or is closed part-way still shows where it got to."""
        try:
            self._health.folder.mkdir(parents=True, exist_ok=True)
            with open(self._health.folder / "progress.log", "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {message}\n")
        except OSError:
            pass

    # ── Health check ──────────────────────────────────────────────────────────

    def check_form(self, notify=None) -> HealthReport:
        """Run the health check now. Raises RuntimeError if an upload is using the browser."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Vinted is busy uploading. Try again when it has finished.")
        try:
            report = self._run_health_check(notify or (lambda message: None))
            self._close_browser()
            return report
        finally:
            self._lock.release()

    def apply_repairs(self, repairs: dict):
        """Save new field names the user has approved."""
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Vinted is busy uploading. Try again when it has finished.")
        try:
            save_fields(repairs)
        finally:
            self._lock.release()

    def _check_before_upload(self) -> str:
        """Check the form once a day. Returns why uploads are blocked, or '' if they aren't."""
        report = self._health.load_today()
        if report is None:
            self._notify("Vinted: running today's form check before uploading")
            report = self._run_health_check(self._notify)
            self._notify(report.summary())
            if report.status is HealthStatus.RED:
                self._close_browser()  # nothing will be uploaded, so don't leave a blank tab open
        if report.status is HealthStatus.RED:
            return ("uploads are blocked because today's form check failed: " + "; ".join(report.problems)
                    + ". Press Check Vinted to try again.")
        return ""

    def _run_health_check(self, notify) -> HealthReport:
        """Fill in a made-up listing, reading every field back, then leave the page.
        Adds no photos and never presses Upload or Save draft."""
        self._log_step("=== form check ===")
        self.ensure_browser()
        driver = self._driver
        self._open_form(driver, notify)

        capture = FormCapture()
        self._capture = capture
        self._fallbacks_used = []
        self._renamed = {}
        normal_timeout, self._timeout = self._timeout, min(self._timeout, 10)

        def attempt(key, action):
            """Run one step, retrying once so a slow page isn't reported as a change."""
            for retry in (False, True):
                self._log_step(f"check {key}: {'retrying' if retry else 'start'}")
                try:
                    problem = action()
                except FormError as e:
                    problem = str(e)
                except Exception as e:
                    problem = f"{FIELDS[key].label} failed: {type(e).__name__}"
                    log.warning("Vinted check: %s failed", key, exc_info=True)
                    self._log_step(f"check {key}: {type(e).__name__}: {str(e)[:300]}")
                self._log_step(f"check {key}: {problem or 'ok'}")
                if not problem:
                    if key in self._renamed:
                        capture.repairs[key] = FIELDS[key]
                        capture.problems.append(f"{FIELDS[key].label} not found under its usual name")
                    return True
                self._close_open_menus(driver)
            capture.problems.append(problem)
            return False

        def text(key, value):
            self._fill_text(driver, key, value)
            return self._check_text(driver, key, value)

        def dropdown(key, value):
            self._select_dropdown_option(driver, key, value)
            return self._check_dropdown(driver, key, value)

        def only(key, value):
            self._select_only(driver, key, value)
            return self._check_dropdown(driver, key, value, only=True)

        def category():
            self._pick_category(driver, "Men", "Straight fit jeans", force=True)
            return self._check_category(driver, "Straight fit jeans")

        def condition():
            problem = dropdown("condition", "Good")
            offered = [o["name"] for o in self._menu_options(driver, "condition")]
            missing = [c for c in self._condition_labels.values()
                       if not any(shows_option(c, name) for name in offered)]
            return problem or (f"Condition no longer offers: {', '.join(missing)}" if missing else "")

        try:
            attempt("photos", lambda: self._find(driver, "photos") and "")
            attempt("title", lambda: text("title", "Form check"))
            attempt("description", lambda: text("description", "Form check, not a listing"))
            if attempt("category", category):
                attempt("brand", lambda: dropdown("brand", "Levi's"))
                attempt("size", lambda: dropdown("size", "W32"))
                attempt("condition", condition)
                attempt("colour", lambda: only("colour", "Blue"))
                attempt("material", lambda: only("material", "Denim"))
                attempt("parcel", lambda: self._select_medium_parcel(driver))
            else:
                capture.problems.append("Brand, size, condition, colour, material and parcel were not "
                                        "checked, because they depend on the category")
            attempt("price", lambda: text("price", "20"))
            attempt("save", lambda: self._find(driver, "save") and "")
            attempt("draft", lambda: self._find(driver, "draft") and "")

            for key in FIELDS:
                element, _ = find_now(driver, key)
                if element is not None:
                    capture.fields[key] = describe_field(driver, key, element)
                    if key in self._fallbacks_used:
                        repair = name_field(driver, key, element)
                        if repair and repair != FIELDS[key]:
                            capture.repairs[key] = repair
            capture.fallbacks = list(self._fallbacks_used)
            capture.page_html = driver.page_source
            try:
                capture.screenshot = driver.get_screenshot_as_png()
            except Exception:
                pass
        finally:
            FIELDS.update(self._renamed)  # new names are only kept if the user approves them
            self._renamed = {}
            self._capture = None
            self._timeout = normal_timeout
            self._leave_form(driver)
        return self._health.record(capture)

    @staticmethod
    def _leave_form(driver):
        """Abandon the half-filled form, accepting any 'leave this page?' prompt."""
        try:
            driver.get("about:blank")
        except Exception:
            pass
        try:
            driver.switch_to.alert.accept()
        except Exception:
            pass

    # ── Opening the form ──────────────────────────────────────────────────────

    def _open_form(self, driver, notify) -> bool:
        """Open the sell form, waiting for the user to log in if needed.
        Returns whether they were already logged in."""
        def form_showing(d):
            return any(find_now(d, key)[0] is not None for key in FORM_MARKERS)

        driver.get(self._SELL_URL)
        _human_delay(1.5, 3.0)
        self._dismiss_cookies(driver)
        try:
            WebDriverWait(driver, 10).until(form_showing)
            return True
        except TimeoutException:
            notify("Vinted: the sell form isn't showing. Please log in (or deal with whatever Vinted "
                   "is asking) in the browser window, and this will carry on automatically")
        try:
            WebDriverWait(driver, self._login_timeout).until(form_showing)
        except TimeoutException:
            raise FormError("the sell form never appeared. Check the browser window: you may need to log in")
        _human_delay(1.0, 2.0)
        self._dismiss_cookies(driver)
        return False

    def _find(self, driver, key: str):
        """Find a form field, noting it whenever the fallback name was needed."""
        try:
            element, used_fallback = find_field(driver, key, self._timeout)
        except FormError:
            # Only a check may guess at a renamed field. Real listings never do.
            repair = discover_field(driver, key) if self._capture and key not in self._renamed else None
            if repair is None:
                raise
            log.warning("Vinted: %s missing, trying %s", key, repair.selector)
            self._renamed[key], FIELDS[key] = FIELDS[key], repair
            element, used_fallback = find_field(driver, key, self._timeout)
        if used_fallback and key not in self._fallbacks_used:
            self._fallbacks_used.append(key)
            log.warning("Vinted: %s only found by fallback %s", key, FIELDS[key].fallback)
            if self._capture is None:
                self._notify(f"Vinted: {FIELDS[key].label} has been renamed. A fallback found it, "
                             "but the app needs updating")
        return element

    # ── Uploading ─────────────────────────────────────────────────────────────

    def _do_upload(self, item, images: list | None) -> UploadResult:
        self.ensure_browser()
        driver = self._driver
        wait = WebDriverWait(driver, self._timeout)

        already_logged_in = self._open_form(driver, self._notify)

        if already_logged_in and random.random() < 0.4:
            driver.get(random.choice(self._BROWSE_URLS))
            _human_delay(4.0, 10.0)
            self._dismiss_cookies(driver)
            driver.get(self._SELL_URL)
            _human_delay(1.5, 3.0)

        title = _build_vinted_title(item, encode_sku(item.sku))
        description = _build_vinted_description(item)
        price = _vinted_price(item)
        size = "W" + item["IS_Size"]
        condition = self._condition_labels.get(item.ebay_condition, "Good")
        colour = item["IS_Colour"]
        department, category = _vinted_category(item)

        temp_files = self._upload_photos(driver, images[::-1])
        try:
            self._fill_text(driver, "title", title)
            _wander_mouse(driver)
            self._fill_text(driver, "description", description)
            _wander_mouse(driver)
            self._pick_category(driver, department, category)
            self._select_dropdown_option(driver, "brand", item["IS_Brand"])
            _wander_mouse(driver)
            self._select_dropdown_option(driver, "size", size)
            self._select_dropdown_option(driver, "condition", condition)
            _wander_mouse(driver)
            # If one of these can't be set, carry on: the read-back below reports it
            for key, value in (("colour", colour), ("material", "Denim")):
                try:
                    self._select_only(driver, key, value)
                except FormError as e:
                    log.warning("Vinted: %s: %s", item.sku, e)
            self._close_open_menus(driver)
            self._fill_text(driver, "price", price)

            _wander_mouse(driver)
            self._remove_wrong_colours(driver, colour)
            _human_delay(0.5, 1.0)

            # Read everything back. Anything wrong means Save draft, never Upload.
            problems = self._collect_problems(
                lambda: self._select_medium_parcel(driver),
                lambda: self._check_text(driver, "title", title),
                lambda: self._check_text(driver, "description", description),
                lambda: self._check_category(driver, category),
                lambda: self._check_dropdown(driver, "brand", item["IS_Brand"]),
                lambda: self._check_dropdown(driver, "size", size),
                lambda: self._check_dropdown(driver, "condition", condition),
                lambda: self._check_dropdown(driver, "colour", colour, only=True),
                lambda: self._check_dropdown(driver, "material", "Denim", only=True),
                lambda: self._check_text(driver, "price", price),
            )
            _human_delay(0.5, 1.0)
            uploaded = False
            try:
                if problems:
                    raise FormError("; ".join(problems))
                save_btn = wait.until(EC.element_to_be_clickable(self._find(driver, "save")))
                ActionChains(driver).move_to_element(save_btn).perform()
                _human_delay(0.3, 0.8)
                ActionChains(driver).click(save_btn).perform()
                _human_delay(2.0, 4.0)
                uploaded = "items/new" not in self._driver.current_url
            except Exception:
                pass

            if uploaded:
                return UploadResult(UploadStatus.SUCCESS, message=f"Vinted: {item.sku} uploaded")

            # Something was wrong, or the page didn't navigate — fall back to Save Draft
            reason = "; ".join(problems) or "upload button did not work"
            try:
                draft_btn = wait.until(EC.element_to_be_clickable(self._find(driver, "draft")))
                ActionChains(driver).move_to_element(draft_btn).perform()
                _human_delay(0.3, 0.8)
                ActionChains(driver).click(draft_btn).perform()
                _human_delay(2.0, 4.0)
                return UploadResult(UploadStatus.WARNING,
                                    message=f"Vinted: {item.sku} saved as draft — {reason}")
            except Exception:
                pass

            return UploadResult(UploadStatus.FAILURE,
                                message=f"Vinted: {item.sku} not uploaded ({reason}) and save draft also failed — check browser")
        finally:
            for f in temp_files:
                try:
                    pathlib.Path(f).unlink()
                except Exception:
                    pass

    def _dismiss_cookies(self, driver):
        """Dismiss the cookie consent banner if present. Silently ignored if absent."""
        try:
            banner = WebDriverWait(driver, 5).until(EC.element_to_be_clickable(
                (By.XPATH,
                 "//*[@id='onetrust-accept-btn-handler'] | "
                 "//button[contains(translate(normalize-space(),'ACEPT','acept'),'accept all')]  | "
                 "//button[contains(translate(normalize-space(),'ACEPT','acept'),'accept cookies')] | "
                 "//button[normalize-space()='Agree'] | "
                 "//button[normalize-space()='I agree'] | "
                 "//button[normalize-space()='OK']")
            ))
            banner.click()
            _human_delay(0.5, 1.0)
        except Exception:
            pass

    def _upload_photos(self, driver, images: list | None) -> list:
        """Upload perturbed copies of the images. Returns temp file paths for cleanup."""
        if not images:
            return []
        file_input = self._find(driver, "photos")
        temp_paths = [_perturb_image(p) for p in images]
        file_input.send_keys("\n".join(str(pathlib.Path(p).resolve()) for p in temp_paths))
        _human_delay(1.0, 2.0)
        return temp_paths

    def _fill_text(self, driver, key: str, text: str):
        element = self._find(driver, key)
        ActionChains(driver).move_to_element(element).perform()
        _human_delay(0.2, 0.4)
        ActionChains(driver).click(element).perform()
        _human_delay(0.2, 0.5)
        element.clear()
        for char in text:
            element.send_keys(char)
            time.sleep(random.uniform(0.04, 0.12))
        if not text_matches(key, text, read_value(driver, element)):
            set_value(driver, element, text)  # typing sometimes drops letters

    # ── Reading back ──────────────────────────────────────────────────────────
    # Each check returns a description of what's wrong, or '' if the field is right.

    @staticmethod
    def _collect_problems(*checks) -> list:
        problems = []
        for check in checks:
            try:
                problem = check()
            except FormError as e:
                problem = str(e)
            if problem:
                problems.append(problem)
        return problems

    def _check_text(self, driver, key: str, expected: str) -> str:
        actual = read_value(driver, self._find(driver, key))
        if text_matches(key, expected, actual):
            return ""
        return f"{FIELDS[key].label} reads '{actual[:60]}' instead of '{expected[:60]}'"

    def _check_category(self, driver, expected: str) -> str:
        actual = read_value(driver, self._find(driver, "category"))
        return "" if expected.lower() in actual.lower() else f"Category shows '{actual}' instead of '{expected}'"

    def _check_dropdown(self, driver, key: str, expected: str, only: bool = False) -> str:
        """only: nothing else may be selected (for menus that allow several choices)."""
        matches = shows_only_option if only else shows_option
        shown = read_value(driver, self._find(driver, key))
        if matches(expected, shown):
            return ""
        # The closed menu may show its value differently, so look at what's ticked
        ticked = [o["name"] for o in self._menu_options(driver, key) if o["checked"]]
        if ticked and all(shows_option(expected, name) for name in ticked):
            return ""
        return f"{FIELDS[key].label} shows '{', '.join(ticked) or shown}' instead of '{expected}'"

    def _menu_options(self, driver, key: str) -> list:
        content = self._open_dropdown(driver, key)
        options = read_options(driver, content) if content is not None else []
        self._close_open_menus(driver)
        return options

    def _select_medium_parcel(self, driver) -> str:
        def is_chosen():
            radio = self._find(driver, "parcel")
            return radio.is_selected() or radio.get_attribute("aria-checked") == "true"

        if not is_chosen():
            # The real radio is often invisible behind a styled one, so click it directly
            driver.execute_script("arguments[0].click();", self._find(driver, "parcel"))
            _human_delay(0.3, 0.7)
        return "" if is_chosen() else "Medium parcel could not be selected"

    def _remove_wrong_colours(self, driver, correct_colour: str):
        """Remove any colour chips that don't match the intended colour."""
        try:
            colour_area = self._find(driver, "colour")
            chips = colour_area.find_elements(By.CSS_SELECTOR,
                "[data-testid*='close'], [data-testid*='remove'], [aria-label*='emove'], button[class*='close'], button[class*='remove']"
            )
            for chip in chips:
                try:
                    label = chip.get_attribute("aria-label") or chip.find_element(By.XPATH, "..").text
                    if correct_colour.lower() not in label.lower():
                        ActionChains(driver).move_to_element(chip).click(chip).perform()
                        _human_delay(0.2, 0.4)
                except Exception:
                    pass
        except Exception:
            pass

    def _open_menus(self, driver) -> list:
        """Which of the form's menus are open. Vinted has two styles, and an account can
        get either: newer boxes report aria-expanded, while older ones report nothing and
        just add a '...-content' element to the page while they're open."""
        boxes = [[key, FIELDS[key].selector, FIELDS[key].fallback] for key in MENU_KEYS]
        return driver.execute_script("""
            const visible = e => !!e && e.getClientRects().length > 0;
            return arguments[0].filter(([key, selector, fallback]) => {
                const e = document.querySelector(selector) || (fallback && document.querySelector(fallback));
                if (!e) return false;
                const box = e.closest('[aria-expanded]')
                    || (e.parentElement && e.parentElement.querySelector('[aria-expanded]')) || e;
                if (box.getAttribute('aria-expanded') === 'true') return true;
                const id = box.getAttribute('aria-controls');
                if (id && visible(document.getElementById(id))) return true;
                const testid = e.getAttribute('data-testid') || '';
                return testid.endsWith('-input') && visible(document.querySelector(
                    `[data-testid='${testid.replace(/-input$/, '-content')}']`));
            }).map(([key]) => key);
        """, boxes) or []

    def _close_open_menus(self, driver) -> list:
        """Close every open menu, returning any that refuse. A menu left open covers the
        fields below it, or swallows the next click, so later fields get skipped."""
        def closed():
            try:
                WebDriverWait(driver, 1.5, poll_frequency=0.1).until(lambda d: not self._open_menus(d))
                return True
            except TimeoutException:
                return False

        for _ in range(2):
            if not self._open_menus(driver):
                return []
            ActionChains(driver).send_keys(Keys.ESCAPE).perform()
            if closed():
                return []
            # Older menus ignore Escape, but close when something outside them is clicked
            driver.execute_script("""
                for (const type of ['mousedown', 'mouseup', 'click'])
                    document.body.dispatchEvent(new MouseEvent(type, {bubbles: true}));
            """)
            if closed():
                return []
            # Last resort: click the box itself. Only if still open, or this would reopen it
            for key in self._open_menus(driver):
                driver.execute_script("arguments[0].click();", self._find_trigger(driver, key))
            if closed():
                return []
        return self._open_menus(driver)

    def _find_trigger(self, driver, key: str):
        """The element that opens a menu and reports aria-expanded. The usual name is
        already that element; a fallback id may be on an input beside it."""
        return driver.execute_script("""
            const e = arguments[0];
            if (e.hasAttribute('aria-expanded')) return e;
            const near = e.closest('[aria-expanded]')
                || (e.parentElement && e.parentElement.querySelector('[aria-expanded]'));
            return near || e;
        """, self._find(driver, key))

    def _menu_content(self, driver, trigger):
        """The open menu belonging to a trigger, or None if it can't be located."""
        content_id = trigger.get_attribute("aria-controls")
        if content_id:
            found = driver.find_elements(By.ID, content_id)
            if found:
                return found[0]
        testid = (trigger.get_attribute("data-testid") or "").replace("-input", "-content")
        for css in (f"[data-testid='{testid}']", "[role='menu'][data-state='open']"):
            found = [e for e in driver.find_elements(By.CSS_SELECTOR, css) if e.is_displayed()]
            if found:
                return found[-1]
        return None

    def _record_menu(self, driver, key: str, content):
        """During a health check, keep a copy of each menu the first time it's opened."""
        if self._capture is not None and content is not None and key not in self._capture.menus:
            self._capture.add_menu(key, read_options(driver, content), content.get_attribute("outerHTML"))

    def _open_dropdown(self, driver, key: str):
        """Click a select trigger until its menu is open.
        Returns the open menu's content element, or None if it can't be located."""
        self._log_step(f"{key}: closing other menus")
        self._close_open_menus(driver)
        for _ in range(3):
            self._log_step(f"{key}: looking for the box")
            trigger = self._find_trigger(driver, key)
            self._log_step(f"{key}: scrolling to it")
            _move_to(driver, trigger)
            self._log_step(f"{key}: clicking it")
            _human_delay(0.3, 0.6)
            ActionChains(driver).click(trigger).perform()
            try:
                WebDriverWait(driver, 4).until(
                    lambda d: key in self._open_menus(d))
                break
            except TimeoutException:
                self._close_open_menus(driver)
        else:
            raise FormError(f"{FIELDS[key].label} menu would not open")
        _human_delay(0.8, 1.5)
        content = self._menu_content(driver, self._find_trigger(driver, key))
        self._record_menu(driver, key, content)
        return content

    def _select_only(self, driver, key: str, option: str):
        """Tick one option in a multiple-choice menu and untick any others
        (Vinted sometimes guesses them from the photos)."""
        try:
            content = self._open_dropdown(driver, key)
            s = _xpath_str(option.strip().lower())
            lc = lambda expr: (f"translate(normalize-space({expr}),"
                               f"'{string.ascii_uppercase}','{string.ascii_lowercase}')")
            roles = "(@role='checkbox' or @role='menuitemcheckbox' or @role='option' or @role='menuitem')"
            root = content if content is not None else driver
            dot = "." if content is not None else ""  # no menu found: search the whole page

            if content is not None:
                for name in [o["name"] for o in read_options(driver, content) if o["checked"]]:
                    if shows_option(option, name):
                        continue
                    wrong = _xpath_str(" ".join(name.split()))
                    for tile in root.find_elements(By.XPATH, f".//*[{roles}][normalize-space(@aria-label)={wrong} "
                                                             f"or normalize-space(.)={wrong}]")[:1]:
                        driver.execute_script("arguments[0].scrollIntoView({block: 'nearest'});", tile)
                        ActionChains(driver).move_to_element(tile).click(tile).perform()
                        _human_delay(0.2, 0.4)

            # Swatch tile or list row, matched by aria-label or text
            xpath = f"{dot}//*[{roles}][{lc('@aria-label')}={s} or {lc('.')}={s}]"
            try:
                tile = WebDriverWait(driver, 5).until(
                    lambda d: next((e for e in root.find_elements(By.XPATH, xpath) if e.is_displayed()), False))
            except TimeoutException:
                tile = None
            if tile is None:
                self._scroll_and_click(driver, key, option, root=content)
            else:
                driver.execute_script("arguments[0].scrollIntoView({block: 'nearest'});", tile)
                _human_delay(0.2, 0.4)
                if tile.get_attribute("aria-checked") != "true":
                    ActionChains(driver).move_to_element(tile).click(tile).perform()
            _human_delay(0.5, 1.0)
        finally:
            # The menu stays open after a choice; it must be closed or the next click is swallowed
            self._close_open_menus(driver)

    def _pick_category(self, driver, department: str, category: str, force: bool = False):
        """Open the category menu and click down through its levels.
        force: do it even if Vinted has already filled in the right category."""
        # Vinted often fills this in from the photos. "Skinny jeans" exists under both
        # Men and Women, so that one always has to be chosen properly.
        if not force and category != "Skinny jeans" and shows_option(
                category, read_value(driver, self._find(driver, "category"))):
            return
        self._open_dropdown(driver, "category")

        def row(label):
            """Look the menu up afresh each time, as every level redraws it."""
            s = _xpath_str(label.strip().lower())

            def find(d):
                content = self._menu_content(d, self._find_trigger(d, "category"))
                if content is None:
                    return False
                self._record_menu(d, "category", content)
                found = content.find_elements(By.XPATH,
                    f".//*[@role='button' or @role='radio'][descendant-or-self::*[translate(normalize-space(.),"
                    f"'{string.ascii_uppercase}','{string.ascii_lowercase}')={s}]]")
                return found[0] if found else False
            return find

        for label in (department, "Clothing", "Jeans", category):
            self._log_step(f"category: choosing {label}")
            try:
                btn = WebDriverWait(driver, self._timeout, ignored_exceptions=[StaleElementReferenceException]
                                    ).until(row(label))
            except TimeoutException:
                raise FormError(f"Category menu has no '{label}'")
            # Centre it, or the "Find a category" box can cover it and take the click
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
            ActionChains(driver).move_to_element(btn).perform()
            _human_delay(0.2, 0.4)
            ActionChains(driver).click(btn).perform()
            _human_delay(0.8, 1.5)
        self._log_step("category: closing the menu")
        if "category" in self._close_open_menus(driver):
            raise FormError("Category menu would not close")
        self._log_step("category: menu closed")

    def _select_dropdown_option(self, driver, key: str, option_text: str):
        content = self._open_dropdown(driver, key)
        self._scroll_and_click(driver, key, option_text, root=content)
        _human_delay(0.5, 1.0)
        self._close_open_menus(driver)

    def _scroll_and_click(self, driver, key: str, text: str, root=None):
        """Find an option by visible text, scroll it into view, and click it.
        root: optional element (the open menu) to search inside, so text elsewhere
        on the page (e.g. a select's current value) can't be clicked by mistake.
        Matching is case-insensitive and whitespace-normalised."""
        search = root if root is not None else driver
        s = _xpath_str(text.strip().lower())
        xpath = (f"{'.' if root is not None else ''}//*[self::span or self::button or self::li or @role='option' "
                 f"or @role='button' or not(*)][translate(normalize-space(.),"
                 f"'{string.ascii_uppercase}','{string.ascii_lowercase}')={s}]")

        def _first_visible(d):
            for el in search.find_elements(By.XPATH, xpath):
                if el.is_displayed() and el.is_enabled():
                    return el
            return False

        try:
            element = WebDriverWait(driver, self._timeout).until(_first_visible)
        except TimeoutException:
            raise FormError(f"{FIELDS[key].label} menu has no '{text}'")
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        _human_delay(0.2, 0.4)
        element.click()
