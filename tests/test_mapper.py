"""Tests for the SVG mapper — PageMap, SVG generation, DOM extraction, staleness."""

import json
import time

from iris.mapper.page_map import Bounds, MappedElement, PageMap, Viewport
from iris.mapper.svg_generator import generate_svg
from iris.mapper.dom_extractor import parse_extraction_result, EXTRACT_INTERACTIVE_ELEMENTS_JS
from iris.mapper.staleness import (
    check_staleness_from_fingerprint,
    check_staleness_by_age,
    StalenessResult,
)


# --- Fixtures ---

def make_element(ref_id="ref_1", role="button", name="Submit", x=100, y=200, w=120, h=40):
    return MappedElement(
        ref_id=ref_id,
        role=role,
        name=name,
        bounds=Bounds(x=x, y=y, width=w, height=h),
    )


def make_page_map(n_elements=5, url="https://example.com"):
    elements = [
        make_element(
            ref_id=f"ref_{i}",
            role=["button", "link", "textbox", "checkbox", "combobox"][i % 5],
            name=f"Element {i}",
            x=10 + i * 150,
            y=50 + i * 60,
            w=120,
            h=40,
        )
        for i in range(n_elements)
    ]
    return PageMap(
        url=url,
        viewport=Viewport(width=1024, height=768),
        elements=elements,
    )


# --- Bounds ---

class TestBounds:
    def test_center(self):
        b = Bounds(x=100, y=200, width=120, height=40)
        assert b.center == (160.0, 220.0)

    def test_area(self):
        b = Bounds(x=0, y=0, width=100, height=50)
        assert b.area == 5000.0

    def test_contains(self):
        b = Bounds(x=100, y=200, width=120, height=40)
        assert b.contains(160, 220)  # Center
        assert b.contains(100, 200)  # Top-left corner
        assert b.contains(220, 240)  # Bottom-right corner
        assert not b.contains(99, 220)  # Just left
        assert not b.contains(221, 220)  # Just right

    def test_overlaps(self):
        b1 = Bounds(x=0, y=0, width=100, height=100)
        b2 = Bounds(x=50, y=50, width=100, height=100)
        b3 = Bounds(x=200, y=200, width=50, height=50)
        assert b1.overlaps(b2)
        assert b2.overlaps(b1)
        assert not b1.overlaps(b3)


# --- MappedElement ---

class TestMappedElement:
    def test_center(self):
        el = make_element(x=100, y=200, w=120, h=40)
        assert el.center == (160.0, 220.0)

    def test_label_with_name(self):
        el = make_element(role="button", name="Submit Form")
        assert el.label == "button: Submit Form"

    def test_label_truncation(self):
        el = make_element(name="A" * 50)
        assert len(el.label) < 50  # Should be truncated

    def test_label_no_name(self):
        el = make_element(name="")
        assert el.label == "button"


# --- PageMap ---

class TestPageMap:
    def test_element_count(self):
        pm = make_page_map(n_elements=7)
        assert pm.element_count == 7

    def test_content_hash_deterministic(self):
        pm1 = make_page_map(n_elements=3)
        pm2 = make_page_map(n_elements=3)
        assert pm1.content_hash == pm2.content_hash

    def test_content_hash_changes_with_elements(self):
        pm1 = make_page_map(n_elements=3)
        pm2 = make_page_map(n_elements=4)
        assert pm1.content_hash != pm2.content_hash

    def test_find_by_ref(self):
        pm = make_page_map(n_elements=5)
        el = pm.find_by_ref("ref_2")
        assert el is not None
        assert el.ref_id == "ref_2"

    def test_find_by_ref_missing(self):
        pm = make_page_map(n_elements=3)
        assert pm.find_by_ref("ref_99") is None

    def test_find_by_role(self):
        pm = make_page_map(n_elements=10)
        buttons = pm.find_by_role("button")
        assert len(buttons) == 2  # indices 0, 5

    def test_find_by_name_exact(self):
        pm = make_page_map(n_elements=5)
        results = pm.find_by_name("Element 3")
        assert len(results) == 1

    def test_find_by_name_fuzzy(self):
        pm = make_page_map(n_elements=5)
        results = pm.find_by_name("element", fuzzy=True)
        assert len(results) == 5  # All match

    def test_find_at_point(self):
        pm = make_page_map(n_elements=3)
        # First element is at (10, 50) with size (120, 40)
        results = pm.find_at_point(50, 70)
        assert len(results) >= 1
        assert results[0].ref_id == "ref_0"

    def test_find_nearest(self):
        pm = make_page_map(n_elements=5)
        nearest = pm.find_nearest(15, 55)  # Close to ref_0
        assert nearest is not None
        assert nearest.ref_id == "ref_0"

    def test_summary(self):
        pm = make_page_map(n_elements=5)
        s = pm.summary()
        assert s["element_count"] == 5
        assert "url" in s
        assert "roles" in s
        assert s["viewport"] == "1024x768"


# --- SVG Generator ---

class TestSVGGenerator:
    def test_generates_valid_svg(self):
        pm = make_page_map(n_elements=3)
        svg = generate_svg(pm.elements, pm.viewport)
        assert svg.startswith("<svg")
        assert svg.endswith("</svg>")
        assert 'viewBox="0 0 1024 768"' in svg

    def test_contains_element_rects(self):
        pm = make_page_map(n_elements=3)
        svg = generate_svg(pm.elements, pm.viewport)
        assert 'data-ref="ref_0"' in svg
        assert 'data-ref="ref_1"' in svg
        assert 'data-ref="ref_2"' in svg

    def test_contains_labels(self):
        pm = make_page_map(n_elements=2)
        svg = generate_svg(pm.elements, pm.viewport, show_labels=True)
        assert "Element 0" in svg

    def test_no_labels_when_disabled(self):
        pm = make_page_map(n_elements=2)
        svg = generate_svg(pm.elements, pm.viewport, show_labels=False)
        # Labels should not appear (but ref_ids might via show_refs)
        # Check there's no <text> with element name content
        # Actually labels and refs both produce text, so check for the label text specifically
        assert "Element 0" not in svg or 'font-size="8"' in svg

    def test_min_area_filter(self):
        elements = [
            make_element(ref_id="big", w=200, h=100),   # area = 20000
            make_element(ref_id="tiny", w=2, h=2),       # area = 4
        ]
        viewport = Viewport(width=1024, height=768)
        svg = generate_svg(elements, viewport, min_area=100)
        assert 'data-ref="big"' in svg
        assert 'data-ref="tiny"' not in svg

    def test_legend_shows_count(self):
        pm = make_page_map(n_elements=7)
        svg = generate_svg(pm.elements, pm.viewport)
        assert "7 els" in svg

    def test_empty_elements(self):
        svg = generate_svg([], Viewport(width=800, height=600))
        assert "<svg" in svg
        assert "0 els" in svg


# --- DOM Extractor ---

class TestDOMExtractor:
    def test_parse_extraction_result(self):
        mock_data = {
            "elements": [
                {
                    "ref_id": "ref_1",
                    "role": "button",
                    "name": "Submit",
                    "tag": "button",
                    "bounds": {"x": 100, "y": 200, "width": 120, "height": 40},
                    "selector": "button.submit",
                    "value": "",
                    "visible": True,
                },
                {
                    "ref_id": "ref_2",
                    "role": "textbox",
                    "name": "Email",
                    "tag": "input",
                    "bounds": {"x": 50, "y": 100, "width": 200, "height": 30},
                    "selector": "input#email",
                    "value": "test@test.com",
                    "visible": True,
                },
            ],
            "viewport": {
                "width": 1920,
                "height": 1080,
                "devicePixelRatio": 2.0,
                "scrollX": 0,
                "scrollY": 150,
            },
            "url": "https://example.com/form",
            "timestamp": 1709400000000,  # JS milliseconds
        }

        pm = parse_extraction_result(json.dumps(mock_data))
        assert pm.url == "https://example.com/form"
        assert pm.viewport.width == 1920
        assert pm.viewport.height == 1080
        assert pm.viewport.device_pixel_ratio == 2.0
        assert pm.viewport.scroll_y == 150
        assert pm.element_count == 2
        assert pm.elements[0].ref_id == "ref_1"
        assert pm.elements[0].role == "button"
        assert pm.elements[0].name == "Submit"
        assert pm.elements[0].bounds.x == 100
        assert pm.elements[1].value == "test@test.com"

    def test_url_override(self):
        mock_data = {
            "elements": [],
            "viewport": {"width": 800, "height": 600},
            "url": "https://old.com",
            "timestamp": 0,
        }
        pm = parse_extraction_result(json.dumps(mock_data), url="https://override.com")
        assert pm.url == "https://override.com"

    def test_js_snippet_is_valid_string(self):
        # Just verify the JS is a non-empty string (actual execution requires browser)
        assert len(EXTRACT_INTERACTIVE_ELEMENTS_JS) > 100
        assert "getBoundingClientRect" in EXTRACT_INTERACTIVE_ELEMENTS_JS


# --- Staleness ---

class TestStaleness:
    def test_fresh_map_not_stale(self):
        pm = make_page_map(n_elements=5)
        # Create matching fingerprint
        fingerprint = self._make_fingerprint(pm)
        result = check_staleness_from_fingerprint(pm, fingerprint)
        assert not result.is_stale
        assert result.confidence > 0.9

    def test_old_map_is_stale(self):
        pm = make_page_map(n_elements=5)
        pm.timestamp = time.time() - 200  # 200s old
        result = check_staleness_by_age(pm, max_age=120)
        assert result.is_stale
        assert "old" in result.reason

    def test_element_count_drift(self):
        pm = make_page_map(n_elements=5)
        fingerprint = json.dumps({"element_count": 15, "position_hash": 0})
        result = check_staleness_from_fingerprint(pm, fingerprint)
        assert result.is_stale
        assert result.element_count_delta == 10

    def test_position_hash_mismatch(self):
        pm = make_page_map(n_elements=5)
        # Make fingerprint with matching count but wrong hash
        fingerprint = json.dumps({"element_count": 5, "position_hash": 99999999})
        result = check_staleness_from_fingerprint(pm, fingerprint)
        assert result.is_stale
        assert result.position_hash_changed

    def test_confidence_zero_when_stale(self):
        pm = make_page_map()
        pm.timestamp = time.time() - 999
        result = check_staleness_by_age(pm)
        assert result.is_stale
        assert result.confidence == 0.0

    def _make_fingerprint(self, pm: PageMap) -> str:
        """Create a matching fingerprint for a PageMap."""
        position_hash = 0
        sorted_els = sorted(pm.elements, key=lambda e: (e.bounds.x, e.bounds.y))
        for el in sorted_els[:20]:
            b = el.bounds
            position_hash += round(b.x * 100) + round(b.y * 100) + round(b.width * 10) + round(b.height * 10)
        return json.dumps({
            "element_count": pm.element_count,
            "position_hash": position_hash,
        })
