#!/usr/bin/env python3

import argparse
import asyncio
import logging
import os
import signal
import subprocess
import sys
import time
from datetime import datetime
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import load_config
from events import parse_event
from game_detector import GameDetector
from hyprland import Hyprctl, HyprlandEventSocket
from state_machine import AppState
from steam import SteamManager

logging.basicConfig(
    level=logging.INFO,
    format="[%(levelname)s] %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

SYNC_TRIGGER_EVENTS = frozenset({
    "openwindow",
    "closewindow",
    "activewindowv2",
    "fullscreen",
    "workspacev2",
    "focusedmon",
    "changefloatingmode",
    "windowtitlev2",
    "movewindowv2",
    "openlayer",
    "closelayer",
})


# ── Power Profiles ────────────────────────────────────────────────

def _set_power_profile(profile: str) -> bool:
    """Set CPU power profile via powerprofilesctl. Returns True on success."""
    try:
        result = subprocess.run(
            ["powerprofilesctl", "set", profile],
            timeout=5,
            capture_output=True,
        )
        if result.returncode == 0:
            logger.info("Power profile set to %s", profile)
            return True
        logger.warning("powerprofilesctl failed (code %d): %s", result.returncode, result.stderr)
        return False
    except FileNotFoundError:
        logger.debug("powerprofilesctl not found — skipping power profile change")
        return False
    except subprocess.TimeoutExpired:
        logger.warning("powerprofilesctl timed out")
        return False


def _restore_power_profile() -> None:
    """Restore balanced profile on daemon exit."""
    _set_power_profile("balanced")


# ── Shutdown Guard ────────────────────────────────────────────────

class ShutdownGuard:
    """3-layer safety auto-shutdown for late-night idle sessions.

    Layer 1: Time window check (23:00–02:00 only)
    Layer 2: Game-active check (never during GAME_RUNNING)
    Layer 3: Two-check confirmation + 5s grace period
    """

    def __init__(
        self,
        game_workspace: int,
        idle_minutes: int = 15,
        window_start: int = 23,
        window_end: int = 2,
    ) -> None:
        self._game_ws = game_workspace
        self._idle_seconds = idle_minutes * 60
        self._window_start = window_start
        self._window_end = window_end
        self._last_input_time: float = time.monotonic()
        self._game_active: bool = False
        self._shutdown_pending: bool = False
        self._cancelled: bool = False
        self._hyprctl: Optional[Hyprctl] = None

    def set_hyprctl(self, hyprctl: Hyprctl) -> None:
        self._hyprctl = hyprctl

    def notify_input(self) -> None:
        """Call on ANY input event."""
        self._last_input_time = time.monotonic()
        self._shutdown_pending = False

    def set_game_active(self, active: bool) -> None:
        """Call when game state changes."""
        was_active = self._game_active
        self._game_active = active
        if active:
            self._shutdown_pending = False
        elif was_active:
            self._last_input_time = time.monotonic()

    def _in_time_window(self) -> bool:
        """Check if current time is within the shutdown window."""
        hour = datetime.now().hour
        if self._window_start <= self._window_end:
            return self._window_start <= hour <= self._window_end
        return hour >= self._window_start or hour <= self._window_end

    async def monitor(self) -> None:
        """Background loop — checks every 5 seconds."""
        while not self._cancelled:
            await asyncio.sleep(5)

            if not self._in_time_window():
                self._shutdown_pending = False
                continue

            if self._game_active:
                self._shutdown_pending = False
                continue

            idle_time = time.monotonic() - self._last_input_time
            if idle_time < self._idle_seconds:
                self._shutdown_pending = False
                continue

            if not self._shutdown_pending:
                self._shutdown_pending = True
                logger.info("Shutdown guard: idle timeout reached, confirming...")
                continue

            logger.info("Shutdown guard: confirmed — executing shutdown in 5s")
            await asyncio.sleep(5)

            if self._cancelled or self._game_active:
                continue

            logger.info("Shutdown guard: executing sudo shutdown now")
            try:
                subprocess.run(["sudo", "shutdown", "now"], timeout=10)
            except Exception as e:
                logger.error("Shutdown failed: %s", e)

    def cancel(self) -> None:
        self._cancelled = True


# ── Helpers ───────────────────────────────────────────────────────

def _setup_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()

    def _on_signal() -> None:
        logger.info("Shutting down...")
        stop_event.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _on_signal)
        except NotImplementedError:
            signal.signal(sig, lambda *_: stop_event.set())


async def _relocate_steam_on_startup(hyprctl: Hyprctl, config) -> None:
    """If Steam is on a workspace other than game_workspace, force it to game_workspace."""
    game_ws = str(config.game_workspace)
    clients = await hyprctl.clients()

    for c in clients:
        cls = c.get("class", "").lower()
        if cls not in config.steam_classes:
            continue

        ws = c.get("workspace", {}) or {}
        ws_name = ws.get("name", "")
        ws_is_special = ws_name.startswith("special:") if ws_name else False

        if ws_name == game_ws or ws_is_special:
            continue

        addr = c.get("address", "")
        if not addr:
            continue

        logger.info("Steam on workspace %s — relocating to %s", ws_name, game_ws)
        await hyprctl.move_to_workspace_silent(game_ws, addr)

    await hyprctl.workspace(game_ws)


# ── Main ──────────────────────────────────────────────────────────

async def main() -> None:
    parser = argparse.ArgumentParser(description="Hyprland Game Session Manager")
    parser.add_argument("--big-picture", action="store_true", help="Launch Steam Big Picture on start")
    parser.add_argument("--config", type=str, help="Path to config file")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)

    config = load_config(args.config)
    stop_event = asyncio.Event()

    hyprctl = Hyprctl()
    steam = SteamManager(hyprctl, config)
    detector = GameDetector(hyprctl, steam, config)

    logger.info("Starting Hyprland Game Session Manager")

    if args.big_picture:
        logger.info("--big-picture flag is not yet implemented")

    event_socket = HyprlandEventSocket()
    try:
        await event_socket.connect()
    except RuntimeError as e:
        logger.error(e)
        sys.exit(1)

    # Power saver on startup
    if config.power_saver_enabled:
        _set_power_profile("power-saver")

    # Relocate Steam if it landed on the wrong workspace
    await _relocate_steam_on_startup(hyprctl, config)

    # Initial sync
    await detector.sync()

    # Shutdown guard
    guard: Optional[ShutdownGuard] = None
    guard_task: Optional[asyncio.Task] = None
    if config.shutdown_guard_enabled:
        guard = ShutdownGuard(
            game_workspace=config.game_workspace,
            idle_minutes=config.shutdown_idle_minutes,
            window_start=config.shutdown_window_start,
            window_end=config.shutdown_window_end,
        )
        guard.set_hyprctl(hyprctl)
        guard_task = asyncio.create_task(guard.monitor())
        logger.info(
            "Shutdown guard enabled: window %02d:00–%02d:00, idle %dm",
            config.shutdown_window_start,
            config.shutdown_window_end,
            config.shutdown_idle_minutes,
        )

    _setup_signal_handlers(stop_event)

    prev_state = detector.state

    try:
        async for raw_line in event_socket.events():
            if stop_event.is_set():
                break

            if guard:
                guard.notify_input()

            try:
                event = parse_event(raw_line)
                if event.name in SYNC_TRIGGER_EVENTS:
                    await detector.sync()

                    # Track game state for shutdown guard
                    if guard:
                        is_running = detector.state == AppState.GAME_RUNNING
                        guard.set_game_active(is_running)

            except Exception as e:
                logger.error("Unhandled error processing event: %s", e)

    except asyncio.CancelledError:
        pass
    finally:
        if guard:
            guard.cancel()
        if guard_task:
            guard_task.cancel()
            try:
                await guard_task
            except asyncio.CancelledError:
                pass

        await detector.shutdown_restore()

        if config.power_saver_enabled:
            _restore_power_profile()

        await event_socket.close()
        logger.info("Disconnected")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
