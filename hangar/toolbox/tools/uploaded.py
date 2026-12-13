"""Uploaded tool modules: a `.py` file dropped into `data/uploads/tool` becomes
a tool the toolbox can invoke.

A module must define one callable entry point:

    def run(context):
        closes = context["closes"]   # list[float], oldest bar first
        bars = context["bars"]       # list[{"t","o","h","l","c","v"}]
        params = context["params"]   # operator knobs (may be empty)
        return {"value": closes[-1]} # any JSON-serialisable result

Modules are imported from their own file path and nothing is added to
`sys.path`; a module that fails to import, or lacks `run`, is reported as
non-invocable instead of breaking the toolbox listing.
"""
from __future__ import annotations

import importlib.util
import json
import os
from typing import Any, Dict, List, Optional

ENTRYPOINT = "run"
TOOL_PREFIX = "upload:"

_CACHE: Dict[str, Dict[str, Any]] = {}


class ToolError(Exception):
    """A tool module could not be loaded, or its entry point failed."""


def upload_dir() -> str:
    """`<project>/data/uploads/tool` — where the upload endpoints store modules."""
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))),
        "data", "uploads", "tool",
    )


def key_for(name: str) -> str:
    return TOOL_PREFIX + os.path.splitext(os.path.basename(name))[0]


def _load(path: str) -> Dict[str, Any]:
    """Import the module once per file version and cache its entry point."""
    try:
        mtime = os.path.getmtime(path)
    except OSError as exc:
        raise ToolError(f"cannot read {os.path.basename(path)}: {exc}") from exc
    cached = _CACHE.get(path)
    if cached and cached["mtime"] == mtime:
        if cached["error"]:
            raise ToolError(cached["error"])
        return cached

    entry: Dict[str, Any] = {"mtime": mtime, "error": None, "run": None, "description": ""}
    if not path.endswith(".py"):
        entry["error"] = "tool modules must be Python (.py) files"
    else:
        module_name = "htf_uploaded_" + "".join(
            ch if ch.isalnum() else "_" for ch in os.path.splitext(os.path.basename(path))[0]
        )
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            entry["error"] = "could not build an import spec for this file"
        else:
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except Exception as exc:  # uploaded code can fail in any way
                entry["error"] = f"module failed to import: {type(exc).__name__}: {exc}"
            else:
                run = getattr(module, ENTRYPOINT, None)
                if not callable(run):
                    entry["error"] = f"module must define a callable {ENTRYPOINT}(context)"
                else:
                    entry["run"] = run
                    doc = (module.__doc__ or "").strip().splitlines()
                    entry["description"] = doc[0] if doc else ""
    _CACHE[path] = entry
    if entry["error"]:
        raise ToolError(entry["error"])
    return entry


def validate(path: str) -> None:
    """Raise ToolError unless `path` is a module the toolbox can invoke."""
    _load(path)


def catalog(folder: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every uploaded module with its invocation status, for toolbox listings."""
    directory = folder or upload_dir()
    if not os.path.isdir(directory):
        return []
    out: List[Dict[str, Any]] = []
    for name in sorted(os.listdir(directory)):
        path = os.path.join(directory, name)
        if name.startswith("__") or not os.path.isfile(path):
            continue
        row: Dict[str, Any] = {
            "key": key_for(name), "name": os.path.splitext(name)[0],
            "source": "upload", "file": name,
        }
        try:
            entry = _load(path)
        except ToolError as exc:
            row.update({"description": str(exc), "invocable": False, "error": str(exc)})
        else:
            row.update({"description": entry["description"] or "Uploaded tool module",
                        "invocable": True, "error": None})
        out.append(row)
    return out


def path_for(key: str, folder: Optional[str] = None) -> str:
    """Resolve a tool key to its module path, rejecting path escapes."""
    directory = folder or upload_dir()
    stem = key[len(TOOL_PREFIX):] if key.startswith(TOOL_PREFIX) else key
    if not stem or os.path.basename(stem) != stem or stem in (".", ".."):
        raise ToolError(f"unknown tool {key}")
    return os.path.join(directory, f"{stem}.py")


def remove(key: str, folder: Optional[str] = None) -> str:
    """Delete an uploaded tool module file and return its filename."""
    path = path_for(key, folder)
    if not os.path.isfile(path):
        raise ToolError(f"tool module {os.path.basename(path)} is not registered")
    os.remove(path)
    _CACHE.pop(path, None)
    return os.path.basename(path)


def invoke(key: str, context: Dict[str, Any], folder: Optional[str] = None) -> Any:
    """Call an uploaded module's `run(context)` and return its JSON-safe result."""
    path = path_for(key, folder)
    stem = key[len(TOOL_PREFIX):] if key.startswith(TOOL_PREFIX) else key
    if not os.path.isfile(path):
        raise ToolError(f"tool module {stem}.py is not registered")
    run = _load(path)["run"]
    try:
        result = run(dict(context))
    except Exception as exc:  # tool code is untrusted by construction
        raise ToolError(f"{stem} raised {type(exc).__name__}: {exc}") from exc
    try:
        json.dumps(result)
    except (TypeError, ValueError) as exc:
        raise ToolError(f"{stem} returned a value that is not JSON-serialisable") from exc
    return result
