from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import uuid4

from fundamenta.domain.models import CompanyInput, SavedFilter, SavedFilterCreate

PACKAGE = Path(__file__).resolve().parents[1]
LEGACY_FILTERS = PACKAGE.parent / "data" / "cache" / "saved_filters.json"


def data_directory() -> Path:
    return Path(os.environ.get("FUNDAMENTA_DATA_DIR") or Path.home() / ".local" / "share" / "fundamenta")


def read_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            json.dump(value, handle, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def demo_companies() -> list[CompanyInput]:
    return [CompanyInput.model_validate(item) for item in read_json(PACKAGE / "storage" / "demo.json", [])]


class Repository:
    def __init__(self, directory: Path, *, legacy_filters: Path | None = None):
        self.directory = directory
        self.legacy_filters = legacy_filters
        self.filters_file = directory / "saved_filters.json"
        self.live_file = directory / "live.json"
        self.lock = RLock()

    def load_live(self) -> dict:
        return read_json(self.live_file, {})

    def save_live(self, state: dict) -> None:
        write_json(self.live_file, state)

    def load_saved_filters(self) -> list[SavedFilter]:
        with self.lock:
            if self.legacy_filters and not self.filters_file.exists() and self.legacy_filters.is_file():
                write_json(self.filters_file, read_json(self.legacy_filters, []))
            data = read_json(self.filters_file, [])
            return [SavedFilter.model_validate(item) for item in data if item.get("id") != "default-growth"]

    def save_filters(self, filters: list[SavedFilter]) -> None:
        write_json(self.filters_file, [item.model_dump() for item in filters])

    def create_saved_filter(self, payload: SavedFilterCreate) -> SavedFilter:
        with self.lock:
            filters = self.load_saved_filters()
            saved = SavedFilter(id=str(uuid4()), **payload.model_dump())
            self.save_filters([*filters, saved])
            return saved

    def replace_saved_filter(self, filter_id: str, payload: SavedFilterCreate) -> SavedFilter | None:
        with self.lock:
            filters = self.load_saved_filters()
            for index, existing in enumerate(filters):
                if existing.id == filter_id:
                    saved = SavedFilter(id=filter_id, **payload.model_dump())
                    filters[index] = saved
                    self.save_filters(filters)
                    return saved
            return None

    def delete_saved_filter(self, filter_id: str) -> bool:
        with self.lock:
            filters = self.load_saved_filters()
            kept = [item for item in filters if item.id != filter_id]
            if len(kept) == len(filters):
                return False
            self.save_filters(kept)
            return True
