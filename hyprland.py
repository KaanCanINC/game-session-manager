import asyncio
import json
import logging
import os
import socket as sock_module
from typing import Any, AsyncGenerator, Optional

logger = logging.getLogger(__name__)


def _safe_json_loads(text: str) -> Optional[Any]:
    if not text or not text.strip():
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        logger.warning("Failed to parse hyprctl response as JSON: %s", e)
        return None


def get_socket_dir() -> Optional[str]:
    instance = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    runtime_dir = os.environ.get("XDG_RUNTIME_DIR")
    if instance and runtime_dir:
        return os.path.join(runtime_dir, "hypr", instance)
    return None


def find_socket_path(name: str = ".socket2.sock") -> str:
    socket_dir = get_socket_dir()
    if not socket_dir:
        raise RuntimeError(
            "Cannot find Hyprland socket: HYPRLAND_INSTANCE_SIGNATURE and "
            "XDG_RUNTIME_DIR must be set"
        )
    path = os.path.join(socket_dir, name)
    if not os.path.exists(path):
        raise RuntimeError(f"Hyprland socket not found: {path}")
    return path


class Hyprctl:
    def __init__(self, timeout: float = 2.0) -> None:
        self._socket_path = find_socket_path(".socket.sock")
        self._timeout = timeout

    async def _send_command(self, command: str) -> str:
        loop = asyncio.get_running_loop()

        def _blocking_send() -> str:
            with sock_module.socket(sock_module.AF_UNIX, sock_module.SOCK_STREAM) as sock:
                sock.settimeout(self._timeout)
                sock.connect(self._socket_path)
                sock.sendall(command.encode())
                chunks: list[bytes] = []
                while True:
                    chunk = sock.recv(8192)
                    if not chunk:
                        break
                    chunks.append(chunk)
                return b"".join(chunks).decode()

        try:
            return await loop.run_in_executor(None, _blocking_send)
        except sock_module.timeout:
            logger.error("Hyprctl command timed out: %s", command)
            raise
        except (OSError, sock_module.error) as e:
            logger.error("Hyprctl command failed: %s", command)
            raise RuntimeError(f"Hyprctl command failed: {command}: {e}") from e

    async def dispatch(self, arg: str) -> str:
        return await self._send_command(f"dispatch {arg}")

    async def clients(self) -> list[dict[str, Any]]:
        result = await self._send_command("j/clients")
        parsed = _safe_json_loads(result)
        if isinstance(parsed, list):
            return parsed
        return []

    async def monitors(self) -> list[dict[str, Any]]:
        result = await self._send_command("j/monitors")
        parsed = _safe_json_loads(result)
        if isinstance(parsed, list):
            return parsed
        return []

    async def get_client_by_address(self, address: str) -> Optional[dict[str, Any]]:
        for c in await self.clients():
            if c.get("address", "") == address:
                return c
        return None

    async def focus_window(self, address: str) -> None:
        await self.dispatch(f"focuswindow address:{address}")

    async def move_to_workspace_silent(self, workspace: str, address: str) -> None:
        await self.dispatch(f"movetoworkspacesilent {workspace},address:{address}")

    async def workspace(self, name: str) -> None:
        await self.dispatch(f"workspace {name}")


class HyprlandEventSocket:
    def __init__(self, event_buffer_size: int = 4096) -> None:
        self._socket_path = find_socket_path(".socket2.sock")
        self._buffer_size = event_buffer_size
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None

    async def connect(self) -> None:
        try:
            self._reader, self._writer = await asyncio.open_unix_connection(
                self._socket_path
            )
            logger.info("Connected to Hyprland event socket")
        except Exception:
            logger.error("Failed to connect to Hyprland event socket: %s", self._socket_path)
            raise

    async def close(self) -> None:
        if self._writer:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
            self._reader = None
            self._writer = None
            logger.info("Disconnected from Hyprland event socket")

    async def events(self) -> AsyncGenerator[str, None]:
        while True:
            if not self._reader:
                raise RuntimeError("Event socket not connected")
            try:
                line = await self._reader.readline()
                if not line:
                    logger.warning("Event socket closed by peer, reconnecting...")
                    await self.close()
                    await asyncio.sleep(1)
                    await self.connect()
                    continue
                decoded = line.decode().strip()
                if decoded:
                    yield decoded
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error reading event socket: %s", e)
                await self.close()
                await asyncio.sleep(1)
                try:
                    await self.connect()
                except Exception:
                    logger.error("Reconnection failed, will retry...")
                    await asyncio.sleep(3)
