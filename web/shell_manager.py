"""Pluggable UI/UX Shell Manager.

Enables dynamic swapping of front-end UI shells at runtime. Two kinds of shell
are supported:

* HTML shells: `web/shells/<name>/index.html` (dropped in at any time).
* Static SPA shells: a built front-end directory registered by name (the React
  app is built to `dist/` and registered as the `htf` shell).
"""
from __future__ import annotations

import os
from typing import Dict, List, Optional

from fastapi.responses import HTMLResponse


class ShellManager:
    def __init__(self, shells_dir: str = "web/shells", active_shell: str = "default"):
        self.shells_dir = shells_dir
        self.active_shell_name = active_shell
        self.shells: Dict[str, str] = {}
        self.static_shells: Dict[str, str] = {}
        self.discover_shells()

    # --- discovery ----------------------------------------------------
    def discover_shells(self) -> None:
        if not os.path.exists(self.shells_dir):
            os.makedirs(self.shells_dir, exist_ok=True)
            return

        for item in os.listdir(self.shells_dir):
            shell_path = os.path.join(self.shells_dir, item)
            index_path = os.path.join(shell_path, "index.html")
            if os.path.isdir(shell_path) and os.path.exists(index_path):
                self.shells[item] = index_path
                print(f"[ShellManager] Found UI/UX Shell: '{item}'")

    def register_static_shell(self, name: str, directory: str) -> bool:
        index_path = os.path.join(directory, "index.html")
        if os.path.isdir(directory) and os.path.exists(index_path):
            self.static_shells[name] = directory
            print(f"[ShellManager] Registered SPA UI/UX Shell: '{name}'")
            return True
        return False

    # --- selection ----------------------------------------------------
    def available_shells(self) -> List[str]:
        names = list(self.static_shells.keys())
        names.extend(name for name in self.shells.keys() if name not in self.static_shells)
        return names

    def set_active_shell(self, shell_name: str) -> bool:
        if shell_name in self.available_shells():
            self.active_shell_name = shell_name
            print(f"[ShellManager] Active UI/UX shell set to: {shell_name}")
            return True
        return False

    def active_static_dir(self) -> Optional[str]:
        return self.static_shells.get(self.active_shell_name)

    def active_index_path(self) -> Optional[str]:
        static_dir = self.active_static_dir()
        if static_dir:
            return os.path.join(static_dir, "index.html")
        return self.shells.get(self.active_shell_name)

    def render_active_shell(self) -> HTMLResponse:
        self.discover_shells()
        path = self.active_index_path()
        if not path or not os.path.exists(path):
            available = self.available_shells()
            if available:
                self.active_shell_name = available[0]
                path = self.active_index_path()
            if not path or not os.path.exists(path):
                return HTMLResponse("<h3>No UI/UX shells found in web/shells/</h3>", status_code=404)

        with open(path, "r", encoding="utf-8") as handle:
            content = handle.read()
        return HTMLResponse(content)
