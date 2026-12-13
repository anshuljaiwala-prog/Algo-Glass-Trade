"""Plugin manager: dynamic discovery and activation of Environment plugins
(ported from environment/plugin_manager.py)."""
from __future__ import annotations

import importlib.util
import os
import sys
from typing import Any, Dict, List


class PluginBase:
    name: str = "base_plugin"
    version: str = "1.0.0"
    description: str = "Base plugin"

    def __init__(self, environment):
        self.env = environment

    def on_load(self):
        pass


class PluginManager:
    def __init__(self, plugins_dir: str, environment):
        self.plugins_dir = plugins_dir
        self.env = environment
        self.plugins: Dict[str, PluginBase] = {}

    def discover_and_load(self) -> None:
        if not os.path.exists(self.plugins_dir):
            os.makedirs(self.plugins_dir, exist_ok=True)
            return

        for fname in os.listdir(self.plugins_dir):
            if fname.endswith(".py") and not fname.startswith("__"):
                self.load_plugin_file(os.path.join(self.plugins_dir, fname))

    def load_plugin_file(self, file_path: str) -> None:
        mod_name = os.path.splitext(os.path.basename(file_path))[0]
        try:
            spec = importlib.util.spec_from_file_location(f"environment.plugins.{mod_name}", file_path)
            if not spec or not spec.loader:
                return
            mod = importlib.util.module_from_spec(spec)
            sys.modules[f"environment.plugins.{mod_name}"] = mod
            spec.loader.exec_module(mod)

            for attr_name in dir(mod):
                attr = getattr(mod, attr_name)
                if isinstance(attr, type) and issubclass(attr, PluginBase) and attr is not PluginBase:
                    plugin_instance = attr(self.env)
                    plugin_instance.on_load()
                    self.plugins[plugin_instance.name] = plugin_instance
                    print(f"[PluginManager] Loaded plugin: {plugin_instance.name} ({plugin_instance.version})")
        except Exception as exc:
            print(f"[PluginManager] Failed to load plugin {file_path}: {exc}")

    def list_plugins(self) -> List[Dict[str, Any]]:
        return [
            {"name": p.name, "version": p.version, "description": p.description}
            for p in self.plugins.values()
        ]
