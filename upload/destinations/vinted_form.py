"""Everything the app knows about the layout of Vinted's "Sell an item" form.

Both the uploader and the daily health check use this list, so when Vinted
renames something, this is the only place that needs changing.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from selenium.webdriver.common.by import By


class FormError(Exception):
    """A form field is missing, or would not take its value."""


@dataclass(frozen=True)
class Field:
    label: str
    selector: str          # what Vinted currently calls it
    fallback: str = ""     # tried only when `selector` finds nothing


FIELDS = {
    "photos":      Field("Photo box", "[data-testid='add-photos-input']", "input[type='file']"),
    "title":       Field("Title", "[data-testid='title--input']", "#title"),
    "description": Field("Description", "[data-testid='description--input']", "#description"),
    "category":    Field("Category", "[data-testid='catalog-select-dropdown-input']", "#category"),
    "brand":       Field("Brand", "[data-testid='brand-select-dropdown-input']", "#brand"),
    "size":        Field("Size", "[data-testid='category-size-single-grid-input']", "#size"),
    "condition":   Field("Condition", "[data-testid='category-condition-single-list-input']", "#condition"),
    "colour":      Field("Colour", "[data-testid='color-select-dropdown-input']", "#color"),
    "material":    Field("Material", "[data-testid='category-material-multi-list-input']", "#material"),
    "price":       Field("Price", "[data-testid='price-input--input']", "#price"),
    "parcel":      Field("Medium parcel", "[data-testid='package_type_selector_2--input']", "#package_type_selector_2"),
    "save":        Field("Upload button", "[data-testid='upload-form-save-button']"),
    "draft":       Field("Save draft button", "[data-testid='upload-form-save-draft-button']"),
}

# Any one of these on the page means the sell form is showing, so we're logged in
FORM_MARKERS = ("photos", "title", "description", "category")

# How long to give a field's usual name before trying its fallback
_FALLBACK_AFTER = 3.0


def find_now(driver, key: str):
    """Return (element, used_fallback) or (None, False), without waiting."""
    field = FIELDS[key]
    found = driver.find_elements(By.CSS_SELECTOR, field.selector)
    if found:
        return found[0], False
    if field.fallback:
        found = driver.find_elements(By.CSS_SELECTOR, field.fallback)
        if found:
            return found[0], True
    return None, False


def find_field(driver, key: str, timeout: float):
    """Wait for a field. Returns (element, used_fallback); raises FormError if absent."""
    start = time.monotonic()
    while True:
        element, used_fallback = find_now(driver, key)
        waited = time.monotonic() - start
        if element is not None and (not used_fallback or waited >= min(_FALLBACK_AFTER, timeout)):
            return element, used_fallback
        if waited >= timeout:
            raise FormError(f"{FIELDS[key].label} not found on the form")
        time.sleep(0.25)


# ── Reading values back ───────────────────────────────────────────────────────

def _norm(text) -> str:
    return " ".join(str(text or "").replace("\u2019", "'").split()).lower()


def _pieces(text) -> list:
    return [p for p in (_norm(x) for x in re.split(r"[\n,]", str(text or ""))) if p]


def shows_option(expected: str, shown: str) -> bool:
    """Whether a menu's displayed text names this option. Whole pieces only,
    so 'Very good' does not count as 'Good'."""
    return _norm(expected) == _norm(shown) or _norm(expected) in _pieces(shown)


def shows_only_option(expected: str, shown: str) -> bool:
    return _norm(expected) == _norm(shown) or set(_pieces(shown)) == {_norm(expected)}


def text_matches(key: str, expected: str, actual: str) -> bool:
    if key == "price":  # Vinted may reformat 25 as £25.00
        try:
            return float(re.sub(r"[^\d.]", "", actual)) == float(expected)
        except ValueError:
            return False
    return " ".join(expected.split()) == " ".join(actual.split())


def read_value(driver, element) -> str:
    return driver.execute_script(
        "const e = arguments[0]; return e.value || e.innerText || '';", element) or ""


def set_value(driver, element, text: str):
    """Set a text field in one go, firing the events the page listens for."""
    driver.execute_script("""
        const e = arguments[0];
        Object.getOwnPropertyDescriptor(Object.getPrototypeOf(e), 'value').set.call(e, arguments[1]);
        e.dispatchEvent(new Event('input', {bubbles: true}));
        e.dispatchEvent(new Event('change', {bubbles: true}));
    """, element, text)


def read_options(driver, content) -> list:
    """List an open menu's options as [{name, role, checked}]."""
    return driver.execute_script("""
        const roles = ['radio', 'checkbox', 'option', 'menuitem', 'menuitemradio', 'menuitemcheckbox', 'button'];
        const css = roles.map(r => `[role=${r}]`).join(',');
        const seen = new Map();
        arguments[0].querySelectorAll(css).forEach(o => {
            const name = (o.getAttribute('aria-label') || o.innerText || '').trim();
            if (!name) return;
            const checked = o.getAttribute('aria-checked') === 'true'
                || o.getAttribute('aria-selected') === 'true' || !!o.querySelector('input:checked');
            const old = seen.get(name);
            if (old) old.checked = old.checked || checked;
            else seen.set(name, {name, role: o.getAttribute('role'), checked});
        });
        return [...seen.values()];
    """, content) or []


def describe_field(driver, key: str, element) -> dict:
    """The parts of a field that matter to the app, for comparing between days.
    Styling classes and generated ids are left out because they change constantly."""
    described = driver.execute_script("""
        const e = arguments[0], a = n => e.getAttribute(n);
        return {tag: e.tagName.toLowerCase(), type: a('type'), role: a('role'),
                testid: a('data-testid'), popup: a('aria-haspopup')};
    """, element)
    fallback = FIELDS[key].fallback
    if fallback:
        described["fallback_works"] = driver.execute_script(
            "return arguments[0].matches(arguments[1]);", element, fallback)
    return described
