"""Resolve configuration locations.

Only settings are merged here. Method materials are packaged read-only data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from data_agent.config import get_config








def resolve_settings() -> dict[str, Any]:
    """Merge user settings with optional workspace settings."""
    cfg = get_config()
    settings: dict[str, Any] = {}

    for path in (cfg.global_settings_path, cfg.project_resolved / "settings.yaml"):
        if path.exists():
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            settings.update(data)

    return settings
