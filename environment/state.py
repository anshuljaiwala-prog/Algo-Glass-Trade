"""Persisted app state (bots, plans, backtests, custom strategies, config,
learned weights, agent pipeline, paper banker book)."""
from __future__ import annotations

import copy
import time
from typing import Any, Dict

from knowledgebase import db
from environment.config import DEFAULT_CONFIG, merge_config


def _default_state() -> Dict[str, Any]:
    return {
        "id": "main",
        "harvester": copy.deepcopy(DEFAULT_CONFIG),
        "weights": {},
        "bots": [],
        "toolbox": {},
        "plans": [],
        "bookOverrides": {},
        "backtests": [],
        "customStrategies": [],
        "agentPipeline": None,
        "banker": {"capital": 100000.0, "open": {}, "history": []},
        "critiques": [],
        "controls": {"paused": False, "pauseBuys": False},
    }


def load() -> Dict[str, Any]:
    stored = db.get_json("app_state", "main")
    if not stored:
        state = _default_state()
        db.put_json("app_state", "main", state)
        return state
    merged = {**_default_state(), **stored}
    merged["harvester"] = merge_config(DEFAULT_CONFIG, stored.get("harvester") or {})
    if not isinstance(merged.get("bots"), list):
        merged["bots"] = []
    return merged


def save(state: Dict[str, Any]) -> None:
    db.put_json("app_state", "main", state)


def now_ms() -> int:
    return int(time.time() * 1000)
