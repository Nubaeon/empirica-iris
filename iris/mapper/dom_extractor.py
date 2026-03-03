"""JavaScript snippets for extracting element data from the browser DOM.

These JS snippets are designed to be executed via mcp__claude-in-chrome__javascript_tool.
They extract bounding boxes, accessibility info, and structural data from interactive
page elements.
"""

from __future__ import annotations

from iris.mapper.page_map import Bounds, MappedElement, PageMap, Viewport

# JS to extract all interactive elements with bounding boxes.
# Returns JSON array of {ref_id, role, name, tag, bounds: {x, y, width, height}, selector, value, visible}
EXTRACT_INTERACTIVE_ELEMENTS_JS = """
(() => {
  const INTERACTIVE_ROLES = new Set([
    'button', 'link', 'textbox', 'checkbox', 'radio', 'combobox',
    'menuitem', 'tab', 'switch', 'slider', 'spinbutton', 'searchbox',
    'option', 'menuitemcheckbox', 'menuitemradio', 'treeitem'
  ]);

  const INTERACTIVE_TAGS = new Set([
    'A', 'BUTTON', 'INPUT', 'SELECT', 'TEXTAREA', 'DETAILS', 'SUMMARY'
  ]);

  function getSelector(el) {
    if (el.id) return '#' + CSS.escape(el.id);
    let path = [];
    let current = el;
    while (current && current !== document.body) {
      let selector = current.tagName.toLowerCase();
      if (current.id) {
        selector = '#' + CSS.escape(current.id);
        path.unshift(selector);
        break;
      }
      const parent = current.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(c => c.tagName === current.tagName);
        if (siblings.length > 1) {
          const idx = siblings.indexOf(current) + 1;
          selector += ':nth-of-type(' + idx + ')';
        }
      }
      path.unshift(selector);
      current = parent;
    }
    return path.join(' > ');
  }

  function getRole(el) {
    const explicit = el.getAttribute('role');
    if (explicit) return explicit;
    const tag = el.tagName;
    if (tag === 'A' && el.href) return 'link';
    if (tag === 'BUTTON') return 'button';
    if (tag === 'INPUT') {
      const type = (el.type || 'text').toLowerCase();
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'submit' || type === 'button') return 'button';
      if (type === 'search') return 'searchbox';
      return 'textbox';
    }
    if (tag === 'SELECT') return 'combobox';
    if (tag === 'TEXTAREA') return 'textbox';
    if (tag === 'SUMMARY') return 'button';
    return tag.toLowerCase();
  }

  function getName(el) {
    // Check associated <label for="id"> element
    const labelFor = el.id && document.querySelector('label[for="' + CSS.escape(el.id) + '"]');
    return el.getAttribute('aria-label')
      || el.getAttribute('aria-labelledby') && document.getElementById(el.getAttribute('aria-labelledby'))?.textContent?.trim()
      || (labelFor && labelFor.textContent?.trim()?.substring(0, 80))
      || el.getAttribute('title')
      || el.getAttribute('placeholder')
      || el.innerText?.trim()?.substring(0, 80)
      || el.getAttribute('alt')
      || (el.tagName === 'INPUT' && el.value ? el.value : null)
      || el.getAttribute('name')
      || '';
  }

  function isVisible(el) {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0;
  }

  // Collect elements with ref_ids from a11y tree (if available) or DOM
  const elements = [];
  const seen = new Set();

  // Strategy 1: Elements with data-ref from read_page
  document.querySelectorAll('[data-ref]').forEach(el => {
    if (!isVisible(el)) return;
    const rect = el.getBoundingClientRect();
    seen.add(el);
    elements.push({
      ref_id: el.getAttribute('data-ref'),
      role: getRole(el),
      name: getName(el),
      tag: el.tagName.toLowerCase(),
      bounds: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
      selector: getSelector(el),
      value: el.value || '',
      visible: true
    });
  });

  // Strategy 2: Interactive elements without data-ref
  const allInteractive = document.querySelectorAll(
    'a[href], button, input, select, textarea, [role], [tabindex], summary, details'
  );

  let refCounter = elements.length;
  allInteractive.forEach(el => {
    if (seen.has(el) || !isVisible(el)) return;
    const role = getRole(el);
    const rect = el.getBoundingClientRect();
    if (rect.width < 1 || rect.height < 1) return;

    seen.add(el);
    elements.push({
      ref_id: 'iris_' + (refCounter++),
      role: role,
      name: getName(el),
      tag: el.tagName.toLowerCase(),
      bounds: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
      selector: getSelector(el),
      value: el.value || '',
      visible: true
    });
  });

  return JSON.stringify({
    elements: elements,
    viewport: {
      width: window.innerWidth,
      height: window.innerHeight,
      devicePixelRatio: window.devicePixelRatio,
      scrollX: window.scrollX,
      scrollY: window.scrollY
    },
    url: window.location.href,
    timestamp: Date.now()
  });
})()
"""

# Lightweight JS fingerprint for quick staleness check (no full extraction).
# Returns JSON: {element_count, position_hash}
STALENESS_FINGERPRINT_JS = """
(() => {
  const els = document.querySelectorAll(
    'a[href], button, input, select, textarea, [role], [tabindex], summary'
  );
  let hash = 0;
  let count = 0;
  const visible = [];
  els.forEach(el => {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return;
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return;
    count++;
    // Simple position hash: sum of positions for top N elements
    if (visible.length < 20) {
      hash += Math.round(r.x * 100) + Math.round(r.y * 100) + Math.round(r.width * 10) + Math.round(r.height * 10);
      visible.push(1);
    }
  });
  return JSON.stringify({ element_count: count, position_hash: hash });
})()
"""


def parse_extraction_result(js_result: str, url: str | None = None) -> PageMap:
    """Parse the JSON result from EXTRACT_INTERACTIVE_ELEMENTS_JS into a PageMap.

    Args:
        js_result: JSON string returned by the JS extraction snippet.
        url: Override URL (uses the one from JS if not provided).

    Returns:
        A fully constructed PageMap with elements and viewport.
    """
    import json

    data = json.loads(js_result)

    viewport = Viewport(
        width=data["viewport"]["width"],
        height=data["viewport"]["height"],
        device_pixel_ratio=data["viewport"].get("devicePixelRatio", 1.0),
        scroll_x=data["viewport"].get("scrollX", 0.0),
        scroll_y=data["viewport"].get("scrollY", 0.0),
    )

    elements: list[MappedElement] = []
    for raw in data["elements"]:
        b = raw["bounds"]
        elements.append(
            MappedElement(
                ref_id=raw["ref_id"],
                role=raw["role"],
                name=raw["name"],
                bounds=Bounds(x=b["x"], y=b["y"], width=b["width"], height=b["height"]),
                css_selector=raw.get("selector", ""),
                tag=raw.get("tag", ""),
                value=raw.get("value", ""),
                is_visible=raw.get("visible", True),
            )
        )

    page_url = url or data.get("url", "")

    return PageMap(
        url=page_url,
        viewport=viewport,
        elements=elements,
        timestamp=data.get("timestamp", 0) / 1000,  # JS ms → Python s
    )
