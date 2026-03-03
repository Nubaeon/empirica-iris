"""Lesson storage — save and load BrowserLessons as JSON files.

Simple file-based storage for browser lessons. Each lesson is stored as
a JSON file named after the lesson. Supports listing, searching by domain,
and loading by name.

Storage directory defaults to .empirica/iris-lessons/ in the project root,
or can be configured explicitly.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from iris.lessons.browser_schema import BrowserLesson


def _sanitize_filename(name: str) -> str:
    """Convert lesson name to a safe filename."""
    return re.sub(r"[^\w\-.]", "_", name.strip().lower())


class LessonStore:
    """File-based storage for BrowserLessons."""

    def __init__(self, storage_dir: str | Path | None = None):
        if storage_dir:
            self._dir = Path(storage_dir)
        else:
            self._dir = Path.cwd() / ".empirica" / "iris-lessons"

    @property
    def storage_dir(self) -> Path:
        return self._dir

    def save(self, lesson: BrowserLesson) -> Path:
        """Save a lesson to storage. Returns the file path."""
        self._dir.mkdir(parents=True, exist_ok=True)
        filename = _sanitize_filename(lesson.name) + ".json"
        path = self._dir / filename
        path.write_text(json.dumps(lesson.to_dict(), indent=2))
        return path

    def load(self, name: str) -> Optional[BrowserLesson]:
        """Load a lesson by name. Returns None if not found."""
        filename = _sanitize_filename(name) + ".json"
        path = self._dir / filename
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
            return BrowserLesson.from_dict(data)
        except (json.JSONDecodeError, KeyError):
            return None

    def delete(self, name: str) -> bool:
        """Delete a lesson by name. Returns True if deleted."""
        filename = _sanitize_filename(name) + ".json"
        path = self._dir / filename
        if path.exists():
            path.unlink()
            return True
        return False

    def list_lessons(self) -> list[str]:
        """List all available lesson names."""
        if not self._dir.exists():
            return []
        names = []
        for path in sorted(self._dir.glob("*.json")):
            try:
                data = json.loads(path.read_text())
                names.append(data.get("name", path.stem))
            except (json.JSONDecodeError, KeyError):
                names.append(path.stem)
        return names

    def search_by_domain(self, domain: str) -> list[BrowserLesson]:
        """Find lessons matching a domain pattern."""
        if not self._dir.exists():
            return []
        results = []
        for path in self._dir.glob("*.json"):
            try:
                data = json.loads(path.read_text())
                lesson_domain = data.get("domain", "")
                if domain in lesson_domain or lesson_domain in domain:
                    results.append(BrowserLesson.from_dict(data))
            except (json.JSONDecodeError, KeyError):
                continue
        return results

    def search_by_url(self, url: str) -> list[BrowserLesson]:
        """Find lessons whose url_pattern matches the given URL."""
        if not self._dir.exists():
            return []
        results = []
        for path in self._dir.glob("*.json"):
            try:
                data = json.loads(path.read_text())
                pattern = data.get("url_pattern", "")
                if pattern and re.search(pattern, url):
                    results.append(BrowserLesson.from_dict(data))
            except (json.JSONDecodeError, KeyError, re.error):
                continue
        return results
