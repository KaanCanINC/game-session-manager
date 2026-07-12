import logging
from typing import Optional

from hyprland import Hyprctl

logger = logging.getLogger(__name__)


class SteamManager:
    def __init__(self, hyprctl: Hyprctl, config) -> None:
        self._hyprctl = hyprctl
        self._config = config
        self.address: Optional[str] = None
        self.active: bool = False

    async def verify_alive(self) -> bool:
        clients = await self._hyprctl.clients()
        for c in clients:
            cls = c.get("class", "").lower()
            if cls in self._config.steam_classes:
                addr = c.get("address", "")
                if addr:
                    changed = addr != self.address
                    self.address = addr
                    self.active = True
                    if changed:
                        logger.info("Steam detected")
                    return True
        was_active = self.active
        self.address = None
        self.active = False
        if was_active:
            logger.warning("Steam window no longer exists")
        return False

    async def locate(self) -> Optional[str]:
        if await self.verify_alive():
            return self.address
        return None

    async def hide(self) -> None:
        if not self.address:
            logger.warning("Cannot hide Steam: no address known")
            return
        try:
            target = self._config.steam_workspace
            await self._hyprctl.move_to_workspace_silent(target, self.address)
            logger.info("Moving Steam to %s", target)
        except Exception as e:
            logger.error("Failed to hide Steam: %s", e)

    async def show(self) -> None:
        if not self.address:
            logger.warning("Cannot show Steam: no address known")
            return
        try:
            target = str(self._config.game_workspace)
            await self._hyprctl.move_to_workspace_silent(target, self.address)
            logger.info("Restoring Steam to workspace %s", target)
        except Exception as e:
            logger.error("Failed to show Steam: %s", e)

    async def focus(self) -> None:
        if not self.address:
            logger.warning("Cannot focus Steam: no address known")
            return
        try:
            await self._hyprctl.focus_window(self.address)
            logger.info("Focusing Steam")
        except Exception as e:
            logger.error("Failed to focus Steam: %s", e)
