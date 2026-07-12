import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class Config:
    steam_classes: list[str] = field(default_factory=lambda: ["steam"])
    ignored_classes: list[str] = field(
        default_factory=lambda: ["steam", "waybar", "rofi", "dunst", "xdg-desktop-portal"]
    )
    game_workspace: int = 7
    steam_workspace: str = "special:steam"
    power_saver_enabled: bool = True
    shutdown_guard_enabled: bool = False
    shutdown_window_start: int = 23
    shutdown_window_end: int = 2
    shutdown_idle_minutes: int = 15

    @classmethod
    def from_dict(cls, data: dict) -> "Config":
        return cls(
            steam_classes=data.get("steam_classes", ["steam"]),
            ignored_classes=data.get(
                "ignored_classes",
                ["steam", "waybar", "rofi", "dunst", "xdg-desktop-portal"],
            ),
            game_workspace=data.get("game_workspace", 7),
            steam_workspace=data.get("steam_workspace", "special:steam"),
            power_saver_enabled=data.get("power_saver_enabled", True),
            shutdown_guard_enabled=data.get("shutdown_guard_enabled", False),
            shutdown_window_start=data.get("shutdown_window_start", 23),
            shutdown_window_end=data.get("shutdown_window_end", 2),
            shutdown_idle_minutes=data.get("shutdown_idle_minutes", 15),
        )


def find_config_path() -> Path:
    xdg_config = Path.home() / ".config" / "game-session-manager" / "config.json"
    if xdg_config.exists():
        return xdg_config
    local = Path(__file__).resolve().parent / "config.json"
    if local.exists():
        return local
    return xdg_config


def load_config(path: Optional[str] = None) -> Config:
    config_path = Path(path) if path else find_config_path()
    if config_path.exists():
        with open(config_path) as f:
            data = json.load(f)
        return Config.from_dict(data)
    return Config()
