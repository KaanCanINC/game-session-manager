import logging
from typing import Optional

logger = logging.getLogger(__name__)

STEAM_HELPER_NAMES: frozenset[str] = frozenset({
    "steam", "steamwebhelper", "steamservice", "steamerrorreporter",
})


def get_process_name(pid: int) -> Optional[str]:
    try:
        with open(f"/proc/{pid}/comm") as f:
            return f.read().strip()
    except (FileNotFoundError, ProcessLookupError, OSError):
        return None


def get_parent_pid(pid: int) -> Optional[int]:
    try:
        with open(f"/proc/{pid}/stat") as f:
            parts = f.read().split()
            return int(parts[3])
    except (FileNotFoundError, ProcessLookupError, IndexError, ValueError, OSError):
        return None


def get_children_pids(pid: int) -> list[int]:
    try:
        with open(f"/proc/{pid}/children") as f:
            text = f.read().strip()
            return [int(p) for p in text.split()] if text else []
    except (FileNotFoundError, ProcessLookupError, ValueError, OSError):
        return []


def is_steam_helper(name: str) -> bool:
    return name.lower() in STEAM_HELPER_NAMES


def _is_descendant_via_proc(pid: int, ancestor_names: set[str]) -> bool:
    current = pid
    seen: set[int] = set()
    while current is not None and current > 0:
        if current in seen:
            break
        seen.add(current)
        name = get_process_name(current)
        if name and name.lower() in ancestor_names:
            return True
        current = get_parent_pid(current)
    return False


def is_descendant_of(pid: int, ancestor_names: set[str]) -> bool:
    try:
        import psutil
        try:
            proc = psutil.Process(pid)
            if proc.name().lower() in ancestor_names:
                return True
            for parent in proc.parents():
                if parent.name().lower() in ancestor_names:
                    return True
            return False
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    except ImportError:
        logger.debug("psutil not available, falling back to /proc")
    return _is_descendant_via_proc(pid, ancestor_names)
