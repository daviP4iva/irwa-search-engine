"""Saves the analytics tables in one JSON file and loads them at start-up."""
import json
import os
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Union

from myapp.analytics.models import Click, Mission, Search, Session, Visitor

SCHEMA_VERSION = 1
TABLES = {"visitors": Visitor, "sessions": Session, "missions": Mission,
          "searches": Search, "clicks": Click}

Tables = Dict[str, Dict[str, Any]]  # table name -> {id: row}


class AnalyticsStorageError(RuntimeError):
    """The analytics file exists but cannot be used."""


class JsonStorage:
    def __init__(self, path: Union[str, Path]):
        self.path = Path(path)

    def load(self) -> Tables:
        """Return the saved tables (empty if there is no file). A damaged file is never overwritten."""
        if not self.path.exists():
            return {name: {} for name in TABLES}
        try:
            content = json.loads(self.path.read_text(encoding="utf-8"))
            if content["schema_version"] != SCHEMA_VERSION:
                raise ValueError("unsupported schema_version {}".format(content["schema_version"]))
            return {name: {row_id: row_class(**row) for row_id, row in content[name].items()}
                    for name, row_class in TABLES.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise AnalyticsStorageError(
                "Cannot read the analytics file {} ({!r}). It was not changed: fix it, or move it "
                "somewhere else to start with empty data.".format(self.path, error)) from error

    def save(self, tables: Tables) -> None:
        """Write a temporary file and then replace the old one, so a crash never leaves half a file."""
        content = {"schema_version": SCHEMA_VERSION}
        for name in TABLES:
            content[name] = {row_id: asdict(row) for row_id, row in tables[name].items()}

        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=self.path.parent, prefix=".analytics-", suffix=".tmp")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(content, file, ensure_ascii=False, indent=2, allow_nan=False)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
