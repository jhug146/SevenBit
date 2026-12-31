from __future__ import annotations

import json
import logging
import os
import pathlib
import re
import time

log = logging.getLogger(__name__)


class UnreportedStore:
    """Uploads the website hasn't confirmed yet, kept on disk so they survive a crash.

    One JSON file per upload, not per SKU, as the same SKU can be uploaded again before the
    first upload has been reported. File names start with the time, so they sort oldest first.
    """

    def __init__(self, folder="unreported_uploads"):
        self.folder = pathlib.Path(folder)

    def new_path(self, sku: str) -> pathlib.Path:
        return self.folder / f"{time.time_ns()}-{re.sub(r'[^A-Za-z0-9-]', '_', sku)}.json"

    def save(self, path: pathlib.Path, record: dict):
        self.folder.mkdir(parents=True, exist_ok=True)
        # Written elsewhere first, so a crash part-way can't leave half a record
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(record), encoding="utf-8")
        os.replace(temp, path)

    def load(self, account: str) -> list:
        """(path, record) for everything this account still has to report, oldest first."""
        found = []
        for path in sorted(self.folder.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if record["account"] == account:
                    found.append((path, record))
            except (OSError, ValueError, KeyError, TypeError):
                log.warning("Could not read %s", path, exc_info=True)
        return found
