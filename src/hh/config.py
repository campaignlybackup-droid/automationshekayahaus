"""Settings and paths. The repo root is found from HH_HOME or from this file's location."""
from __future__ import annotations

import os
import tomllib
from functools import lru_cache
from pathlib import Path
from typing import Any


def root() -> Path:
    env = os.environ.get("HH_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def config_path() -> Path:
    env = os.environ.get("HH_CONFIG")
    return Path(env).expanduser().resolve() if env else root() / "config" / "hh.toml"


def state_dir() -> Path:
    p = Path(os.environ.get("HH_STATE", root() / "state"))
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    p = Path(os.environ.get("HH_LOGS", root() / "logs"))
    p.mkdir(parents=True, exist_ok=True)
    return p


@lru_cache(maxsize=1)
def _load(path: str) -> dict[str, Any]:
    with open(path, "rb") as f:
        return tomllib.load(f)


def settings() -> dict[str, Any]:
    return _load(str(config_path()))


def reload() -> dict[str, Any]:
    _load.cache_clear()
    return settings()


def get(dotted: str, default: Any = None) -> Any:
    node: Any = settings()
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node
