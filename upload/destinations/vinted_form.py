"""Everything the app knows about the layout of Vinted's "Sell an item" form.

Both the uploader and the daily health check use this list, so when Vinted
renames something, this is the only place that needs changing.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import time
from dataclasses import dataclass, replace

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

# The fields that open a menu
MENU_KEYS = ("category", "brand", "size", "condition", "colour", "material")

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


# ── Working out a renamed field ───────────────────────────────────────────────

_TEXT_BOX = "input:not([type]), input[type=text], input[type=number], textarea"
_MENU = "button, [aria-haspopup], [aria-expanded]"

# What each field looks like to a person: (kind of element, words it's labelled with)
_LOOKS_LIKE = {
    "photos":      ("input[type=file][multiple]", ()),
    "title":       (_TEXT_BOX, ("title",)),
    "description": (_TEXT_BOX, ("description",)),
    "category":    (_MENU, ("category",)),
    "brand":       (_MENU, ("brand",)),
    "size":        (_MENU, ("size",)),
    "condition":   (_MENU, ("condition",)),
    "colour":      (_MENU, ("colour", "colours", "color", "colors")),
    "material":    (_MENU, ("material", "materials")),
    "price":       (_TEXT_BOX, ("price",)),
    "parcel":      ("input[type=radio]", ("medium",)),
    "save":        ("button", ("upload",)),
    "draft":       ("button", ("save draft",)),
}


def discover_field(driver, key: str) -> Field | None:
    """Look for a missing field by its visible label and return its new names.
    Returns None unless exactly one element fits."""
    css, words = _LOOKS_LIKE[key]
    found = driver.execute_script("""
        const [css, words] = arguments;
        const clean = t => (t || '').replace(/\\([^)]*\\)|\\*/g, ' ').replace(/\\s+/g, ' ').trim().toLowerCase();
        const byId = id => id && document.getElementById(id);
        const names = e => [
            ...[...(e.labels || [])].map(l => l.innerText),
            ...[...document.querySelectorAll('label[for]')].filter(l => e.id && l.htmlFor === e.id).map(l => l.innerText),
            e.getAttribute('aria-label'),
            // This can point at a whole card, such as the parcel sizes, so take it line by line
            ...(e.getAttribute('aria-labelledby') || '').split(/\\s+/).flatMap(i => ((byId(i) || {}).innerText || '').split('\\n')),
            words.length && css === 'button' ? e.innerText : '',
        ].map(clean);
        return [...document.querySelectorAll(css)].filter(e => !words.length || names(e).some(n => words.includes(n)));
    """, css, list(words)) or []
    return name_field(driver, key, found[0]) if len(found) == 1 else None


def name_field(driver, key: str, element) -> Field | None:
    """The field entry that would find this element, or None if it has no dependable name."""
    old = FIELDS[key]
    selectors = []
    testid, element_id = element.get_attribute("data-testid") or "", element.get_attribute("id") or ""
    if re.fullmatch(r"[\w.:-]+", testid):
        selectors.append(f"[data-testid='{testid}']")
    # Ids with long numbers or odd punctuation are generated afresh on each visit
    if re.fullmatch(r"[A-Za-z][\w-]*", element_id) and not re.search(r"\d{3}|^radix", element_id):
        selectors.append(f"#{element_id}")
    selectors = [s for s in selectors if len(driver.find_elements(By.CSS_SELECTOR, s)) == 1]
    if not selectors:
        return None
    fallback = selectors[1] if len(selectors) > 1 else ""
    if old.fallback and old.fallback != selectors[0] and driver.execute_script(
            "return arguments[0].matches(arguments[1]);", element, old.fallback):
        fallback = old.fallback
    return replace(old, selector=selectors[0], fallback=fallback)


def save_fields(repairs: dict, path=__file__):
    """Write new names into the FIELDS list in this file, and use them from now on."""
    path = pathlib.Path(path)
    with open(path, encoding="utf-8", newline="") as f:
        source = f.read()
    for key, field in repairs.items():
        names = [field.label, field.selector] + ([field.fallback] if field.fallback else [])
        entry = "Field(" + ", ".join(json.dumps(n, ensure_ascii=False) for n in names) + "),"
        source, count = re.subn(rf'(?m)^(    "{key}":\s*)Field\(.*\),(?=\r?$)', lambda m: m.group(1) + entry, source)
        if count != 1:
            raise FormError(f"could not find {field.label} in {path.name}, so nothing was changed")
    compile(source, str(path), "exec")  # never save a file that won't load
    temp = path.with_suffix(".tmp")
    with open(temp, "w", encoding="utf-8", newline="") as f:
        f.write(source)
    os.replace(temp, path)
    FIELDS.update(repairs)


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
