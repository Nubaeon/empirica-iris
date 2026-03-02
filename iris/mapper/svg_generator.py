"""Generate schematic SVG spatial indexes from page elements.

The SVG is NOT a visual replica — it's a spatial index with labeled rectangles
at precise viewport positions. Cheaper than screenshots (text vs image tokens),
more precise for coordinate targeting.
"""

from __future__ import annotations

from xml.sax.saxutils import escape

from iris.mapper.page_map import MappedElement, PageMap, Viewport

# Color palette by ARIA role
ROLE_COLORS: dict[str, str] = {
    "button": "#4A90D9",
    "link": "#7B68EE",
    "textbox": "#2ECC71",
    "input": "#2ECC71",
    "checkbox": "#E67E22",
    "radio": "#E67E22",
    "combobox": "#9B59B6",
    "select": "#9B59B6",
    "menuitem": "#1ABC9C",
    "tab": "#F39C12",
    "img": "#95A5A6",
    "heading": "#E74C3C",
    "navigation": "#34495E",
    "search": "#16A085",
}
DEFAULT_COLOR = "#7F8C8D"

FONT_SIZE = 10
LABEL_PADDING = 2
RECT_OPACITY = 0.15
STROKE_OPACITY = 0.8
STROKE_WIDTH = 1.5


def _role_color(role: str) -> str:
    """Get color for an ARIA role."""
    role_lower = role.lower()
    for key, color in ROLE_COLORS.items():
        if key in role_lower:
            return color
    return DEFAULT_COLOR


def _truncate(text: str, max_len: int = 25) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 3] + "..."


def generate_svg(
    elements: list[MappedElement],
    viewport: Viewport,
    *,
    show_labels: bool = True,
    show_centers: bool = True,
    show_refs: bool = True,
    min_area: float = 0.0,
) -> str:
    """Generate a schematic SVG from mapped elements.

    Args:
        elements: List of MappedElements with bounds.
        viewport: Viewport dimensions.
        show_labels: Include text labels on elements.
        show_centers: Show center-point markers.
        show_refs: Include ref_id annotations.
        min_area: Skip elements smaller than this area (pixels²).

    Returns:
        SVG string — a spatial index, not a visual replica.
    """
    vw, vh = viewport.width, viewport.height

    parts: list[str] = []
    parts.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {vw} {vh}" '
        f'width="{vw}" height="{vh}">'
    )

    # Background
    parts.append(f'  <rect width="{vw}" height="{vh}" fill="#FAFAFA" />')

    # Viewport grid (every 100px)
    parts.append('  <g id="grid" stroke="#E0E0E0" stroke-width="0.5" opacity="0.5">')
    for x in range(0, vw, 100):
        parts.append(f'    <line x1="{x}" y1="0" x2="{x}" y2="{vh}" />')
    for y in range(0, vh, 100):
        parts.append(f'    <line x1="0" y1="{y}" x2="{vw}" y2="{y}" />')
    parts.append("  </g>")

    # Elements
    parts.append('  <g id="elements">')
    for el in elements:
        b = el.bounds
        if b.area < min_area:
            continue

        color = _role_color(el.role)
        cx, cy = el.center

        # Bounding rectangle
        parts.append(
            f'    <rect x="{b.x:.1f}" y="{b.y:.1f}" '
            f'width="{b.width:.1f}" height="{b.height:.1f}" '
            f'fill="{color}" fill-opacity="{RECT_OPACITY}" '
            f'stroke="{color}" stroke-opacity="{STROKE_OPACITY}" '
            f'stroke-width="{STROKE_WIDTH}" '
            f'data-ref="{escape(el.ref_id)}" '
            f'data-role="{escape(el.role)}" />'
        )

        # Center marker
        if show_centers:
            parts.append(
                f'    <circle cx="{cx:.1f}" cy="{cy:.1f}" r="2" '
                f'fill="{color}" opacity="0.8" />'
            )

        # Label
        if show_labels and el.name and b.height >= FONT_SIZE + LABEL_PADDING * 2:
            label = _truncate(el.name)
            label_y = b.y + FONT_SIZE + LABEL_PADDING
            if label_y > b.y + b.height:
                label_y = cy + FONT_SIZE / 2
            parts.append(
                f'    <text x="{b.x + LABEL_PADDING:.1f}" y="{label_y:.1f}" '
                f'font-size="{FONT_SIZE}" font-family="monospace" '
                f'fill="#333" clip-path="url(#clip-{escape(el.ref_id)})">'
                f"{escape(label)}</text>"
            )

        # Ref ID annotation
        if show_refs:
            parts.append(
                f'    <text x="{b.x + b.width - LABEL_PADDING:.1f}" '
                f'y="{b.y + FONT_SIZE + LABEL_PADDING:.1f}" '
                f'font-size="8" font-family="monospace" fill="#999" '
                f'text-anchor="end">{escape(el.ref_id)}</text>'
            )

    parts.append("  </g>")

    # Legend
    parts.append('  <g id="legend" transform="translate(10, 10)">')
    parts.append('    <rect width="120" height="18" fill="white" opacity="0.9" rx="3" />')
    parts.append(
        f'    <text x="5" y="13" font-size="9" font-family="monospace" fill="#666">'
        f"Iris PageMap ({len(elements)} els)</text>"
    )
    parts.append("  </g>")

    parts.append("</svg>")
    return "\n".join(parts)


def generate_page_map_svg(page_map: PageMap, **kwargs) -> str:
    """Generate SVG from a PageMap and update its svg field.

    Convenience wrapper that calls generate_svg with the PageMap's elements
    and viewport, then stores the result back on the PageMap.
    """
    svg = generate_svg(page_map.elements, page_map.viewport, **kwargs)
    page_map.svg = svg
    return svg
