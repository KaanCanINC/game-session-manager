from dataclasses import dataclass


@dataclass
class HyprlandEvent:
    name: str
    data: str


@dataclass
class WindowInfo:
    address: str
    window_class: str = ""
    title: str = ""
    workspace: str = ""
    workspace_is_special: bool = False
    fullscreen: bool = False
    floating: bool = False
    size: tuple[int, int] = (0, 0)
    pid: int = 0
    is_game: bool = False


@dataclass
class OpenWindowData:
    address: str
    workspace: str
    window_class: str
    title: str


@dataclass
class ActiveWindowData:
    window_class: str
    title: str


@dataclass
class WindowTitleData:
    address: str
    title: str


RAW_EVENTS: set[str] = {
    "workspace",
    "workspacev2",
    "focusedmon",
    "focusedmonv2",
    "activewindow",
    "activewindowv2",
    "fullscreen",
    "openwindow",
    "closewindow",
    "windowtitle",
    "windowtitlev2",
    "movewindow",
    "movewindowv2",
    "createworkspace",
    "createworkspacev2",
    "destroyworkspace",
    "destroyworkspacev2",
    "monitoradded",
    "monitoraddedv2",
    "monitorremoved",
    "monitorremovedv2",
    "changefloatingmode",
    "activespecial",
    "activespecialv2",
    "configreloaded",
    "urgent",
    "screencast",
    "openlayer",
    "closelayer",
    "submap",
    "activelayout",
    "togglegroup",
    "moveintogroup",
    "moveoutofgroup",
    "ignoregrouplock",
    "lockgroups",
    "minimized",
    "pin",
    "bell",
    "kill",
}


def parse_event(line: str) -> HyprlandEvent:
    if ">>" not in line:
        return HyprlandEvent(name="unknown", data=line)
    name, _, data = line.partition(">>")
    return HyprlandEvent(name=name, data=data)


def parse_openwindow(data: str) -> OpenWindowData:
    parts = data.split(",", 3)
    address = parts[0] if len(parts) > 0 else ""
    workspace = parts[1] if len(parts) > 1 else ""
    window_class = parts[2] if len(parts) > 2 else ""
    title = parts[3] if len(parts) > 3 else ""
    return OpenWindowData(
        address=address,
        workspace=workspace,
        window_class=window_class.lower(),
        title=title,
    )


def parse_closewindow(data: str) -> str:
    return data.strip()


def parse_activewindow(data: str) -> ActiveWindowData:
    parts = data.split(",", 1)
    window_class = parts[0] if len(parts) > 0 else ""
    title = parts[1] if len(parts) > 1 else ""
    return ActiveWindowData(window_class=window_class.lower(), title=title)


def parse_activewindowv2(data: str) -> str:
    return data.strip()


def parse_fullscreen(data: str) -> bool:
    return data.strip() == "1"


def parse_windowtitlev2(data: str) -> WindowTitleData:
    parts = data.split(",", 1)
    address = parts[0] if len(parts) > 0 else ""
    title = parts[1] if len(parts) > 1 else ""
    return WindowTitleData(address=address, title=title)
