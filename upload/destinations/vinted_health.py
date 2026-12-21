"""Results of the Vinted form check: comparing, reporting and saving them.

Saved under vinted_checks/ (never committed: the pages include account details):
    latest.json     result of the most recent check
    last_good/      form snapshot and HTML from the last check where everything worked
    <date>_<time>/  evidence for each amber or red check
"""
from __future__ import annotations

import json
import pathlib
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum

from upload.destinations.vinted_form import FIELDS

# Menus whose list of options is short and stable enough to compare day to day.
# Brand and category lists shift for reasons that have nothing to do with the form.
COMPARE_OPTIONS = ("size", "condition", "colour", "material")


class HealthStatus(Enum):
    GREEN = "Green"
    AMBER = "Amber"
    RED = "Red"


@dataclass
class FormCapture:
    """What a check saw."""
    fields: dict = field(default_factory=dict)      # key -> describe_field()
    menus: dict = field(default_factory=dict)       # key -> {"roles": [...], "options": [...]}
    problems: list = field(default_factory=list)
    fallbacks: list = field(default_factory=list)   # keys only found by their fallback
    repairs: dict = field(default_factory=dict)     # key -> Field with new names that worked
    menu_html: dict = field(default_factory=dict)
    page_html: str = ""
    screenshot: bytes = b""

    def add_menu(self, key: str, options: list, html: str):
        menu = {"roles": sorted({o["role"] for o in options})}
        if key in COMPARE_OPTIONS:
            menu["options"] = sorted(o["name"] for o in options)
        self.menus[key] = menu
        self.menu_html[key] = html

    def snapshot(self) -> dict:
        return {"fields": self.fields, "menus": self.menus}


@dataclass
class HealthReport:
    status: HealthStatus
    checked_at: datetime
    problems: list = field(default_factory=list)
    changes: list = field(default_factory=list)
    folder: str = ""
    repairs: dict = field(default_factory=dict)     # not saved: a new check works them out again

    def summary(self) -> str:
        if self.status is HealthStatus.GREEN:
            return "Vinted check GREEN: every field works"
        if self.status is HealthStatus.AMBER:
            head, lines = "Vinted check AMBER: everything works, but the form has changed", self.changes
        else:
            head, lines = "Vinted check RED: Vinted uploads are blocked", self.problems + self.changes
        text = "\n".join([head] + [f"  - {line}" for line in lines])
        return text + (f"\nDetails saved in {self.folder}" if self.folder else "")


def compare_snapshots(old: dict, new: dict) -> list:
    """Plain-English differences between two form snapshots."""
    changes = []
    for part, kind in (("fields", "field"), ("menus", "menu")):
        before, after = old.get(part, {}), new.get(part, {})
        for key in FIELDS:
            label = FIELDS[key].label
            if key in before and key not in after:
                changes.append(f"{label} {kind} was there last time, but not now")
            elif key in after and key not in before:
                changes.append(f"{label} {kind} is new")
            elif key in before:
                for name in sorted(set(before[key]) | set(after[key])):
                    a, b = before[key].get(name), after[key].get(name)
                    if a == b:
                        continue
                    if name == "options":
                        gone, added = sorted(set(a or []) - set(b or [])), sorted(set(b or []) - set(a or []))
                        if gone:
                            changes.append(f"{label} options removed: {', '.join(gone)}")
                        if added:
                            changes.append(f"{label} options added: {', '.join(added)}")
                    else:
                        changes.append(f"{label} {kind} {name} changed from {a!r} to {b!r}")
    return changes


class HealthStore:
    def __init__(self, folder="vinted_checks"):
        self.folder = pathlib.Path(folder)

    def load_today(self, now: datetime | None = None) -> HealthReport | None:
        """Today's latest result, or None if there hasn't been a check today."""
        try:
            data = json.loads((self.folder / "latest.json").read_text(encoding="utf-8"))
            report = HealthReport(HealthStatus(data["status"]), datetime.fromisoformat(data["checked_at"]),
                                  data["problems"], data["changes"], data["folder"])
        except (OSError, ValueError, KeyError):
            return None
        return report if report.checked_at.date() == (now or datetime.now()).date() else None

    def record(self, capture: FormCapture, now: datetime | None = None) -> HealthReport:
        """Grade a check against the last good one and save it."""
        now = now or datetime.now()
        good = self.folder / "last_good"
        try:
            previous = json.loads((good / "snapshot.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = None

        changes = [f"{FIELDS[k].label} was only found by its fallback name ({FIELDS[k].fallback})"
                   for k in capture.fallbacks]
        if previous is not None:
            changes += compare_snapshots(previous, capture.snapshot())
        if capture.problems:
            status = HealthStatus.RED
        else:
            status = HealthStatus.AMBER if changes else HealthStatus.GREEN

        report = HealthReport(status, now, list(capture.problems), changes, repairs=dict(capture.repairs))
        if status is not HealthStatus.GREEN:
            evidence = self.folder / now.strftime("%Y-%m-%d_%H%M%S")
            report.folder = str(evidence.resolve())
            self._write_capture(evidence, capture)
            if previous is not None:
                shutil.copytree(good, evidence / "previous_good")
            (evidence / "report.txt").write_text(report.summary(), encoding="utf-8")
        if status is not HealthStatus.RED:
            # An amber form works, so it becomes the new "last good" and each change is reported once
            if good.exists():
                shutil.rmtree(good)
            self._write_capture(good, capture)

        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / "latest.json").write_text(json.dumps({
            "status": status.value, "checked_at": now.isoformat(), "problems": report.problems,
            "changes": report.changes, "folder": report.folder,
        }, indent=2), encoding="utf-8")
        return report

    @staticmethod
    def _write_capture(folder: pathlib.Path, capture: FormCapture):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "snapshot.json").write_text(json.dumps(capture.snapshot(), indent=2), encoding="utf-8")
        (folder / "page.html").write_text(capture.page_html, encoding="utf-8")
        for key, html in capture.menu_html.items():
            (folder / f"menu_{key}.html").write_text(html, encoding="utf-8")
        if capture.screenshot:
            (folder / "screenshot.png").write_bytes(capture.screenshot)
