from __future__ import annotations

import html
import re
import string
import time
import random
import threading
import pathlib

from upload.destinations.sku_codec import encode_sku

import tempfile

from PIL import Image
import undetected_chromedriver as uc
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.common.keys import Keys
from selenium.common.exceptions import TimeoutException

from upload.destinations.base import Destination
from upload.models.upload_result import UploadResult, UploadStatus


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
    size = f"{waist} x {leg}" if waist and leg else item["IS_Size"]
    model = _title_case(item['IS_Model'])
    style = _title_case(item['IS_Style'])
    fit = _title_case(item['IS_Fit'])
    colour = _title_case(item['IS_Colour'])
    prefix = "NEW " if item.ebay_condition == "1000" else ""
    jeans = "Stretch Jeans" if _get(item, "IS_Features") == "Stretch" else "Jeans"
    return _dedup_words(f"{prefix}{model} {style} {fit} {jeans} {size} {colour}") + f" #{sku_tag}"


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
        "const m = 60;"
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


class VintedDestination(Destination):
    """Uploads items to Vinted via browser automation (undetected-chromedriver).

    The Chrome session is persistent: the user logs in once and the profile
    is reused on subsequent runs.  All uploads are serialised with a lock
    because a single driver instance cannot be driven concurrently.

    To start a session for the first time, call ensure_browser() and log in
    to Vinted in the opened browser before triggering any uploads.
    """

    _SELL_URL = "https://www.vinted.co.uk/items/new"
    _BROWSE_URLS = [
        "https://www.vinted.co.uk/",
        "https://www.vinted.co.uk/catalog?search_text=jeans",
        "https://www.vinted.co.uk/member/inbox",
    ]

    def __init__(self, upload_config):
        self._profile_dir = upload_config.vinted_profile_dir
        self._condition_labels = upload_config.condition_labels
        self._driver = None
        self._display = None
        self._lock = threading.Lock()
        self._upload_count = 0
        self._next_long_pause_at = random.randint(3, 6)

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
        if self._driver is None:
            profile_path = pathlib.Path(self._profile_dir).resolve()
            profile_path.mkdir(parents=True, exist_ok=True)
            options = uc.ChromeOptions()
            options.add_argument(f"--user-data-dir={profile_path}")
            options.add_argument("--start-maximized")
            options.add_argument("--window-size=1920,1080")
            self._driver = uc.Chrome(options=options, version_main=_chrome_major_version())
            _human_delay(1.5, 2.5)
            self._driver.get(self._SELL_URL)

    def upload_images(self, paths: str, sku: str, title: str, display) -> list | None:
        """Vinted images are uploaded as local files inside upload_item.
        This just parses the paths so upload_item can pass them to the file input."""
        self._display = display
        path_list = [p for p in paths.split(";") if p]
        return path_list or None

    def upload_item(self, item_batch, images: list | None, listing_number: int) -> UploadResult:
        item = item_batch.original
        with self._lock:
            try:
                result = self._do_upload(item, images)
            except Exception as e:
                result = UploadResult(UploadStatus.FAILURE, message=f"Vinted: {e}")
            self._upload_count += 1
            if self._upload_count >= self._next_long_pause_at:
                _human_delay(300, 600)  # 5–10 min break every few items
                self._upload_count = 0
                self._next_long_pause_at = random.randint(3, 6)
            else:
                _human_delay(45, 150)
        return result

    def _do_upload(self, item, images: list | None) -> UploadResult:
        self.ensure_browser()
        driver = self._driver
        wait = WebDriverWait(driver, 20)

        driver.get(self._SELL_URL)
        _human_delay(1.5, 3.0)

        self._dismiss_cookies(driver)

        already_logged_in = True
        try:
            WebDriverWait(driver, 5).until(EC.presence_of_element_located(
                (By.CSS_SELECTOR, "[data-testid='add-photos-input']")
            ))
        except TimeoutException:
            already_logged_in = False
            if self._display:
                self._display.push_error("Vinted: not logged in — please log in in the browser window, upload will resume automatically", "")
            self._dismiss_cookies(driver)
            WebDriverWait(driver, 600).until(EC.presence_of_element_located(
                (By.CSS_SELECTOR, "[data-testid='add-photos-input']")
            ))
            _human_delay(1.0, 2.0)
            self._dismiss_cookies(driver)

        if already_logged_in and random.random() < 0.4:
            driver.get(random.choice(self._BROWSE_URLS))
            _human_delay(4.0, 10.0)
            self._dismiss_cookies(driver)
            driver.get(self._SELL_URL)
            _human_delay(1.5, 3.0)

        temp_files = self._upload_photos(driver, wait, images[::-1])
        try:
            self._fill_text(driver, wait, "[data-testid='title--input']", _build_vinted_title(item, encode_sku(item.sku)))
            _wander_mouse(driver)
            self._fill_textarea(driver, wait, "[data-testid='description--input']", _build_vinted_description(item))
            _wander_mouse(driver)
            self._select_category(driver, wait, item)
            self._select_dropdown_option(driver, wait, "[data-testid='brand-select-dropdown-input']",
                                         item["IS_Brand"])
            _wander_mouse(driver)
            self._select_dropdown_option(driver, wait, "[data-testid='category-size-single-grid-input']",
                                         "W" + item["IS_Size"])
            self._select_dropdown_option(driver, wait, "[data-testid='category-condition-single-list-input']",
                                         self._condition_labels.get(item.ebay_condition, "Good"))
            _wander_mouse(driver)
            self._clear_and_select_colour(driver, wait, item["IS_Colour"])
            try:
                self._select_dropdown_option(driver, wait, "[data-testid='category-material-multi-list-input']",
                                             "Denim")
            except TimeoutException:
                pass
            self._close_open_menus(driver)
            self._fill_text(driver, wait, "[data-testid='price-input--input']", _vinted_price(item))

            _wander_mouse(driver)
            self._remove_wrong_colours(driver, item["IS_Colour"])
            _human_delay(0.5, 1.0)
            try:
                medium_parcel = wait.until(EC.element_to_be_clickable(
                    (By.CSS_SELECTOR, "[data-testid='package_type_selector_2--input']")
                ))
                ActionChains(driver).move_to_element(medium_parcel).perform()
                _human_delay(0.2, 0.5)
                ActionChains(driver).click(medium_parcel).perform()
                _human_delay(0.3, 0.7)
            except TimeoutException:
                pass
            _human_delay(0.5, 1.0)
            uploaded = False
            try:
                save_btn = wait.until(EC.element_to_be_clickable(
                    (By.CSS_SELECTOR, "[data-testid='upload-form-save-button']")
                ))
                ActionChains(driver).move_to_element(save_btn).perform()
                _human_delay(0.3, 0.8)
                ActionChains(driver).click(save_btn).perform()
                _human_delay(2.0, 4.0)
                uploaded = "items/new" not in self._driver.current_url
            except Exception:
                pass

            if uploaded:
                return UploadResult(UploadStatus.SUCCESS, message=f"Vinted: {item.sku} uploaded")

            # Upload button failed or page didn't navigate — fall back to Save Draft
            try:
                draft_btn = wait.until(EC.element_to_be_clickable(
                    (By.CSS_SELECTOR, "[data-testid='upload-form-save-draft-button']")
                ))
                ActionChains(driver).move_to_element(draft_btn).perform()
                _human_delay(0.3, 0.8)
                ActionChains(driver).click(draft_btn).perform()
                _human_delay(2.0, 4.0)
                return UploadResult(UploadStatus.WARNING,
                                    message=f"Vinted: {item.sku} saved as draft — upload button did not work")
            except Exception:
                pass

            return UploadResult(UploadStatus.FAILURE,
                                message="Vinted: page did not navigate after submit and save draft also failed — check browser")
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

    def _upload_photos(self, driver, wait, images: list | None) -> list:
        """Upload perturbed copies of the images. Returns temp file paths for cleanup."""
        if not images:
            return []
        temp_paths = [_perturb_image(p) for p in images]
        file_input = wait.until(EC.presence_of_element_located(
            (By.CSS_SELECTOR, "[data-testid='add-photos-input']")
        ))
        file_input.send_keys("\n".join(str(pathlib.Path(p).resolve()) for p in temp_paths))
        _human_delay(1.0, 2.0)
        return temp_paths

    def _fill_text(self, driver, wait, selector: str, text: str):
        element = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, selector)))
        ActionChains(driver).move_to_element(element).perform()
        _human_delay(0.2, 0.4)
        ActionChains(driver).click(element).perform()
        _human_delay(0.2, 0.5)
        element.clear()
        for char in text:
            element.send_keys(char)
            time.sleep(random.uniform(0.04, 0.12))

    def _fill_textarea(self, driver, wait, selector: str, text: str):
        self._fill_text(driver, wait, selector, text)

    def _remove_wrong_colours(self, driver, correct_colour: str):
        """Remove any colour chips that don't match the intended colour."""
        try:
            colour_area = driver.find_element(By.CSS_SELECTOR, "[data-testid='color-select-dropdown-input']")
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

    _OPEN_TRIGGER_CSS = "button.select-root[aria-expanded='true'], [aria-haspopup='menu'][aria-expanded='true']"

    def _close_open_menus(self, driver):
        """Press Escape until no select menu is open. The new 'bloom' selects are
        modal menus: while one is open, a click anywhere else only closes it and
        does NOT reach the element clicked — which made later fields get skipped."""
        for _ in range(4):
            if not driver.find_elements(By.CSS_SELECTOR, self._OPEN_TRIGGER_CSS):
                return
            ActionChains(driver).send_keys(Keys.ESCAPE).perform()
            _human_delay(0.3, 0.6)

    def _open_dropdown(self, driver, wait, trigger_selector: str):
        """Click a select trigger until it reports aria-expanded=true.
        Returns the open menu's content element, or None if it can't be located."""
        self._close_open_menus(driver)
        for _ in range(3):
            trigger = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, trigger_selector)))
            _move_to(driver, trigger)
            _human_delay(0.3, 0.6)
            ActionChains(driver).click(trigger).perform()
            try:
                WebDriverWait(driver, 4).until(lambda d: d.find_element(
                    By.CSS_SELECTOR, trigger_selector).get_attribute("aria-expanded") == "true")
                break
            except TimeoutException:
                self._close_open_menus(driver)
        else:
            raise TimeoutException(f"dropdown {trigger_selector} would not open")
        _human_delay(0.8, 1.5)

        trigger = driver.find_element(By.CSS_SELECTOR, trigger_selector)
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

    def _clear_and_select_colour(self, driver, wait, colour: str):
        try:
            content = self._open_dropdown(driver, wait, "[data-testid='color-select-dropdown-input']")
            s = _xpath_str(colour.strip().lower())
            lc = lambda expr: (f"translate(normalize-space({expr}),"
                               f"'{string.ascii_uppercase}','{string.ascii_lowercase}')")
            # Swatch tile: role checkbox/option/menuitem, matched by aria-label or text
            xpath = (f".//*[@role='checkbox' or @role='menuitemcheckbox' or @role='option' "
                     f"or @role='menuitem'][{lc('@aria-label')}={s} or {lc('.')}={s}]")
            root = content or driver
            if content is None:
                xpath = xpath[1:]  # search the whole document
            try:
                tile = WebDriverWait(driver, 5).until(
                    lambda d: next((e for e in root.find_elements(By.XPATH, xpath) if e.is_displayed()), False))
            except TimeoutException:
                tile = None
            if tile is None:
                self._scroll_and_click(driver, wait, colour, root=content)
            else:
                driver.execute_script("arguments[0].scrollIntoView({block: 'nearest'});", tile)
                _human_delay(0.2, 0.4)
                if tile.get_attribute("aria-checked") != "true":
                    ActionChains(driver).move_to_element(tile).click(tile).perform()
            _human_delay(0.5, 1.0)
        except TimeoutException:
            pass
        finally:
            # Colour is multi-select so the menu stays open; it must be closed
            # or the next click is swallowed
            self._close_open_menus(driver)

    def _select_category(self, driver, wait, item):
        """Open the category modal and navigate the hierarchy by scrolling and clicking."""
        style = item["IS_Style"]
        fit = item["IS_Fit"]
        is_women = item["IS_Department"] != "Men"
        if is_women:
            if style in ("Bootcut", "Flared", "Wide-Leg"):
                category_label = "Flared jeans"
            elif style == "Boyfriend":
                category_label = "Boyfriend jeans"
            elif style in ("Skinny", "Tapered"):
                category_label = "Skinny jeans"
            else:
                category_label = "Straight jeans"
        else:
            if style == "Straight":
                category_label = "Straight fit jeans"
            elif style == "Skinny":
                category_label = "Skinny jeans"
            elif fit == "Slim":
                category_label = "Slim fit jeans"
            else:
                category_label = "Straight fit jeans"
        department = "Women" if is_women else "Men"

        trigger = wait.until(EC.element_to_be_clickable(
            (By.CSS_SELECTOR, "[data-testid='catalog-select-dropdown-input']")
        ))
        ActionChains(driver).move_to_element(trigger).perform()
        _human_delay(0.3, 0.6)
        ActionChains(driver).click(trigger).perform()
        _human_delay(0.8, 1.5)

        for label in (department, "Clothing", "Jeans", category_label):
            s = _xpath_str(label.strip().lower())
            btn = wait.until(EC.presence_of_element_located((By.XPATH,
                f"//div[@data-testid='catalog-select-dropdown-content']"
                f"//div[@role='button' or @role='radio'][.//*[translate(normalize-space(.),"
                f"'{string.ascii_uppercase}','{string.ascii_lowercase}')={s}]]"
            )))
            ActionChains(driver).move_to_element(btn).perform()
            _human_delay(0.2, 0.4)
            ActionChains(driver).click(btn).perform()
            _human_delay(0.8, 1.5)
        self._close_open_menus(driver)

    def _select_via_search(self, driver, wait, trigger_selector: str, search_input_id: str, search_text: str):
        """Open a search-based modal dropdown, type the search term, scroll to and click the result."""
        wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, trigger_selector))).click()
        _human_delay(0.8, 1.5)

        search_input = wait.until(EC.element_to_be_clickable((By.ID, search_input_id)))
        for char in search_text:
            search_input.send_keys(char)
            time.sleep(random.uniform(0.05, 0.12))
        _human_delay(0.8, 1.5)

        self._scroll_and_click(driver, wait, search_text)

    def _select_dropdown_option(self, driver, wait, trigger_selector: str, option_text: str, scope: str = ""):
        content = self._open_dropdown(driver, wait, trigger_selector)
        self._scroll_and_click(driver, wait, option_text, extra=scope, root=content)
        _human_delay(0.5, 1.0)
        self._close_open_menus(driver)

    def _scroll_and_click(self, driver, wait, text: str, extra: str = "", root=None):
        """Find an element by visible text, scroll it into view, and click it.
        extra: optional XPath prefix to scope the search (e.g. '//li[@role=\"tab\"]').
        root: optional element (the open menu) to search inside, so text elsewhere
        on the page (e.g. a select's current value) can't be clicked by mistake.
        Matching is case-insensitive and whitespace-normalised."""
        prefix = extra or "//*"
        if root is not None and prefix.startswith("/"):
            prefix = "." + prefix
        search = root if root is not None else driver
        s = _xpath_str(text.strip().lower())
        def _lc(expr):
            return f"translate(normalize-space({expr}),'{string.ascii_uppercase}','{string.ascii_lowercase}')"
        xpath = (f"{prefix}[self::span or self::button or self::li or @role='option' "
                 f"or @role='button' or not(*)][{_lc('.')}={s}]")

        def _first_visible(d):
            for el in search.find_elements(By.XPATH, xpath):
                if el.is_displayed() and el.is_enabled():
                    return el
            return False

        element = wait.until(_first_visible)
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        _human_delay(0.2, 0.4)
        element.click()
