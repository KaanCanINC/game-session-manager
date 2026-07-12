import asyncio
import logging
from typing import Optional

from events import WindowInfo
from hyprland import Hyprctl
from proc_util import (
    get_children_pids,
    get_process_name,
    is_descendant_of,
    is_steam_helper,
)
from state_machine import AppState, StateMachine
from steam import SteamManager

logger = logging.getLogger(__name__)


class SyncResult:
    """Immutable snapshot produced by a single sync cycle."""

    def __init__(
        self,
        launcher_address: Optional[str],
        launcher_pid: Optional[int],
        launcher_on_special: bool,
        launcher_on_game_ws: bool,
        game_addresses: list[str],
        active_game_address: Optional[str],
        has_launcher: bool,
        potential_launch_pid: Optional[int],
        potential_launch_name: Optional[str],
    ) -> None:
        self.launcher_address = launcher_address
        self.launcher_pid = launcher_pid
        self.launcher_on_special = launcher_on_special
        self.launcher_on_game_ws = launcher_on_game_ws
        self.game_addresses = list(game_addresses)
        self.active_game_address = active_game_address
        self.has_launcher = launcher_address is not None
        self.potential_launch_pid = potential_launch_pid
        self.potential_launch_name = potential_launch_name

    @property
    def game_window_count(self) -> int:
        return len(self.game_addresses)

    @property
    def has_potential_launch(self) -> bool:
        return self.potential_launch_pid is not None


class GameDetector:
    """
    Sync engine — single source of truth.

    Every Hyprland event calls :meth:`sync`, which:

    1. Reads the real Hyprland client list (``hyprctl clients -j``).
    2. Reads Steam's child processes from ``/proc`` to detect games
       *before* their windows appear.
    3. Rebuilds the internal window model.
    4. Determines the target :class:`AppState`.
    5. Executes only the actions required to reach that state.

    Fullscreen is handled natively by Hyprland via windowrulev2.
    """

    def __init__(self, hyprctl: Hyprctl, steam: SteamManager, config) -> None:
        self._hyprctl = hyprctl
        self._steam = steam
        self._config = config

        self._sm = StateMachine()
        self._windows: dict[str, WindowInfo] = {}
        self._game_stack: list[str] = []

        # Process-level prediction state
        self._known_steam_children: dict[int, str] = {}

    # ── public API ────────────────────────────────────────────────

    @property
    def state(self) -> AppState:
        return self._sm.state

    @property
    def active_game(self) -> Optional[WindowInfo]:
        if not self._game_stack:
            return None
        return self._windows.get(self._game_stack[-1])

    @property
    def has_games(self) -> bool:
        return len(self._game_stack) > 0

    async def sync(self) -> None:
        """Full synchronisation cycle — safe to call repeatedly."""
        model = await self._rebuild_model()
        target = self._determine_target(model)

        if target == self._sm.state:
            await self._apply_idempotent_actions(model, target)
            return

        self._sm.transition_to(target)
        await self._apply_transition_actions(model)

    async def shutdown_restore(self) -> None:
        """Restore Steam before the daemon exits."""
        if self._steam.active and self._steam.address:
            logger.info("Restoring Steam before shutdown")
            await self._steam.show()
            await self._steam.focus()

    # ── model rebuild ─────────────────────────────────────────────

    async def _rebuild_model(self) -> SyncResult:
        clients = await self._hyprctl.clients()

        game_ws = str(self._config.game_workspace)

        launcher_address: Optional[str] = None
        launcher_pid: Optional[int] = None
        launcher_on_special = False
        launcher_on_game_ws = False
        game_addrs: list[str] = []
        current_windows: dict[str, WindowInfo] = {}
        seen: set[str] = set()

        for c in clients:
            addr = c.get("address", "")
            if not addr:
                continue
            seen.add(addr)

            cls = c.get("class", "").lower()
            ws = c.get("workspace", {}) or {}
            ws_name = ws.get("name", "")
            ws_is_special = ws_name.startswith("special:") if ws_name else False

            raw_size = c.get("size") or [0, 0]
            size = (int(raw_size[0]), int(raw_size[1])) if len(raw_size) >= 2 else (0, 0)

            info = WindowInfo(
                address=addr,
                window_class=cls,
                title=c.get("title", ""),
                workspace=ws_name,
                workspace_is_special=ws_is_special,
                fullscreen=bool(c.get("fullscreen", False)),
                floating=bool(c.get("floating", False)),
                size=size,
                pid=c.get("pid", 0),
            )
            current_windows[addr] = info

            # Track launcher
            if cls in self._config.steam_classes:
                launcher_address = addr
                launcher_pid = c.get("pid")
                launcher_on_special = ws_is_special
                launcher_on_game_ws = ws_name == game_ws

            # Candidate game window
            elif cls not in self._config.ignored_classes:
                pid = c.get("pid")
                if isinstance(pid, int) and pid > 0:
                    if is_descendant_of(pid, set(self._config.steam_classes)):
                        info.is_game = True
                        game_addrs.append(addr)

        # Prune vanished windows
        for addr in list(self._windows.keys()):
            if addr not in seen:
                del self._windows[addr]
        self._windows.update(current_windows)

        # Prune closed games from stack, add new ones
        self._game_stack = [a for a in self._game_stack if a in seen and a in game_addrs]
        existing = set(self._game_stack)
        for addr in game_addrs:
            if addr not in existing:
                self._game_stack.append(addr)
        active_addr = self._game_stack[-1] if self._game_stack else None

        # ── Steam state ───────────────────────────────────────────
        if launcher_address:
            changed = self._steam.address != launcher_address
            self._steam.address = launcher_address
            self._steam.active = True
            if changed:
                logger.info("Steam detected")
        else:
            if self._steam.active:
                logger.info("Steam window gone")
            self._steam.address = None
            self._steam.active = False

        # ── Process-level prediction ──────────────────────────────
        potential_pid: Optional[int] = None
        potential_name: Optional[str] = None

        if launcher_pid and isinstance(launcher_pid, int) and launcher_pid > 0:
            current_children: dict[int, str] = {}
            for cpid in get_children_pids(launcher_pid):
                cname = get_process_name(cpid) or ""
                current_children[cpid] = cname

            for cpid, cname in current_children.items():
                if cpid not in self._known_steam_children:
                    if not is_steam_helper(cname):
                        has_window = any(
                            info.pid == cpid and info.is_game
                            for info in self._windows.values()
                        )
                        if not has_window:
                            potential_pid = cpid
                            potential_name = cname
                            break

            self._known_steam_children = current_children

        return SyncResult(
            launcher_address=launcher_address,
            launcher_pid=launcher_pid,
            launcher_on_special=launcher_on_special,
            launcher_on_game_ws=launcher_on_game_ws,
            game_addresses=list(self._game_stack),
            active_game_address=active_addr,
            has_launcher=launcher_address is not None,
            potential_launch_pid=potential_pid,
            potential_launch_name=potential_name,
        )

    # ── state determination ───────────────────────────────────────

    def _determine_target(self, m: SyncResult) -> AppState:
        if m.game_addresses:
            return AppState.GAME_RUNNING

        if m.has_potential_launch and m.has_launcher:
            logger.info(
                "Potential game launch detected (pid=%s, name=%s) — pre-hiding launcher",
                m.potential_launch_pid,
                m.potential_launch_name,
            )
            return AppState.GAME_RUNNING

        if not m.has_launcher:
            return AppState.IDLE

        if m.has_launcher:
            if self._sm.is_(AppState.RESTORING_STEAM):
                if m.launcher_on_game_ws or (not m.launcher_on_special):
                    return AppState.STEAM_READY
                return AppState.RESTORING_STEAM

            if m.launcher_on_special:
                return AppState.RESTORING_STEAM

            return AppState.STEAM_READY

        return AppState.IDLE

    # ── actions ───────────────────────────────────────────────────

    async def _apply_idempotent_actions(self, model: SyncResult, state: AppState) -> None:
        """Actions that must hold true while in a given state."""

        if state == AppState.GAME_RUNNING:
            if model.has_launcher and not model.launcher_on_special:
                logger.info("Launcher not hidden — hiding now")
                await self._steam.hide()

        elif state == AppState.STEAM_READY:
            if model.launcher_on_special:
                logger.info("Launcher still on special — restoring")
                await self._steam.show()
                await self._steam.focus()
            elif model.has_launcher and not model.launcher_on_game_ws:
                logger.info("Steam on wrong workspace — relocating to %s", self._config.game_workspace)
                await self._steam.show()
                await self._steam.focus()

        elif state == AppState.RESTORING_STEAM:
            if model.has_launcher and model.launcher_on_special:
                await self._steam.show()

    async def _apply_transition_actions(self, model: SyncResult) -> None:
        """Actions executed on state entry."""
        new = self._sm.state

        if new == AppState.GAME_RUNNING:
            # Move Steam to special, then focus game once.
            # Fullscreen is handled by Hyprland windowrulev2.
            if model.has_launcher and not model.launcher_on_special:
                await self._steam.hide()
            if model.active_game_address:
                try:
                    await self._hyprctl.focus_window(model.active_game_address)
                    logger.info("Focused game: %s", model.active_game_address)
                except Exception as e:
                    logger.error("Failed to focus game: %s", e)

        elif new == AppState.RESTORING_STEAM:
            if model.has_launcher:
                await self._steam.show()
                await self._steam.focus()

        elif new == AppState.STEAM_READY:
            if model.has_launcher:
                await self._steam.focus()
