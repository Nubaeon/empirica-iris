"""SVG coordinate mapping — vectorize page layouts into spatial indexes."""

from iris.mapper.page_map import MappedElement, PageMap
from iris.mapper.svg_generator import generate_svg

__all__ = ["MappedElement", "PageMap", "generate_svg"]
