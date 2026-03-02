"""Page context provider — browser-specific context injection at CHECK time.

When the Sentinel gates a browser praxic action through CHECK, this module
provides page-awareness context: current URL, active PageMap summary,
matched lessons for the page domain, and batch-executable assessment.

This is analogous to how the code-domain CHECK does NOETIC RAG with
calibration corrections — but for browser context.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from iris.mapper.page_map import PageMap


@dataclass
class PageContext:
    """Browser context available during CHECK assessment."""

    url: str = ""
    domain: str = ""
    page_title: str = ""
    has_page_map: bool = False
    page_map_summary: Optional[dict] = None
    page_map_age_seconds: float = 0.0
    matched_lesson_count: int = 0
    matched_lesson_names: list[str] = field(default_factory=list)
    batch_executable: bool = False
    batch_coverage: float = 0.0  # fraction of lesson steps matchable to PageMap
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def from_page_map(cls, page_map: PageMap, *, lessons: list | None = None) -> PageContext:
        """Build context from an active PageMap and optional matched lessons."""
        ctx = cls(
            url=page_map.url,
            domain=_extract_domain(page_map.url),
            has_page_map=True,
            page_map_summary=page_map.summary(),
            page_map_age_seconds=page_map.age_seconds,
        )

        # Staleness warning
        if page_map.age_seconds > 60:
            ctx.warnings.append(
                f"PageMap is {page_map.age_seconds:.0f}s old — consider refreshing"
            )

        # Lesson matching (placeholder for Phase 4 integration)
        if lessons:
            ctx.matched_lesson_count = len(lessons)
            ctx.matched_lesson_names = [
                getattr(l, "name", str(l)) for l in lessons[:5]
            ]

        return ctx

    @classmethod
    def empty(cls, url: str = "", warnings: list[str] | None = None) -> PageContext:
        """Build empty context when no PageMap is available."""
        ctx = cls(
            url=url,
            domain=_extract_domain(url),
            has_page_map=False,
        )
        if warnings:
            ctx.warnings = warnings
        else:
            ctx.warnings = [
                "No PageMap available — praxic actions without spatial understanding "
                "carry higher risk. Consider running iris_map first."
            ]
        return ctx

    def to_check_context(self) -> dict:
        """Format for injection into CHECK submission context."""
        ctx = {
            "browser_context": {
                "url": self.url,
                "domain": self.domain,
                "has_spatial_map": self.has_page_map,
            }
        }
        if self.page_map_summary:
            ctx["browser_context"]["map"] = self.page_map_summary
        if self.matched_lesson_count > 0:
            ctx["browser_context"]["lessons"] = {
                "count": self.matched_lesson_count,
                "names": self.matched_lesson_names,
                "batch_executable": self.batch_executable,
                "batch_coverage": self.batch_coverage,
            }
        if self.warnings:
            ctx["browser_context"]["warnings"] = self.warnings
        return ctx


def _extract_domain(url: str) -> str:
    """Extract domain from URL."""
    if not url:
        return ""
    try:
        from urllib.parse import urlparse
        parsed = urlparse(url)
        return parsed.netloc or parsed.path.split("/")[0]
    except Exception:
        return ""
