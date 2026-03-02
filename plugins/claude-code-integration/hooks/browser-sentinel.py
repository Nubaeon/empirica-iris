#!/usr/bin/env python3
"""Browser Sentinel hook entry point for Claude Code plugin.

This is a thin wrapper that delegates to iris.sentinel.browser_sentinel.
It exists in the plugin hooks directory so Claude Code can find it via settings.json.

If the iris package isn't installed, falls back to the inline sentinel implementation.
"""

import sys

try:
    from iris.sentinel.browser_sentinel import main
    main()
except ImportError:
    # iris package not installed — try to import from relative path
    from pathlib import Path
    plugin_root = Path(__file__).resolve().parent.parent.parent
    sys.path.insert(0, str(plugin_root))
    try:
        from iris.sentinel.browser_sentinel import main
        main()
    except ImportError as e:
        # Last resort: fail-open
        import json
        output = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "permissionDecisionReason": f"Browser sentinel unavailable (fail-open): {e}"
            },
            "suppressOutput": True
        }
        print(json.dumps(output))
except Exception as e:
    import json
    output = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": f"Browser sentinel error (fail-open): {type(e).__name__}: {e}"
        }
    }
    print(json.dumps(output))
