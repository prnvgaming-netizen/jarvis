"""Runs one JARVIS self-built tool in its own process: plugin_runner.py <file.py> <json-args>.

Prints one JSON line: {"ok": true, "result": "..."} or {"ok": false, "error": "...", "trace": "..."}.
"""

import importlib.util
import json
import sys
import traceback


def main():
    path, raw = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "{}"
    try:
        args = json.loads(raw)
        if args == "__TEST__":
            args = None
        spec = importlib.util.spec_from_file_location("jarvis_plugin", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if args is None:
            args = getattr(mod, "TEST_ARGS", {}) or {}
        result = mod.run(**args)
        print(json.dumps({"ok": True, "result": str(result)[:6000]}, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:600],
                          "trace": traceback.format_exc()[-1500:]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
