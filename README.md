# Hyprland Game Session Manager

Manages game sessions on Hyprland with Sunshine + Steam Big Picture.

## Overview

When a game is launched via Steam Big Picture during a Sunshine streaming
session, this daemon:

1. Detects the game window via Hyprland's event socket
2. Moves Steam to a special workspace (`special:steam`)
3. Focuses the game window — **fullscreen handled natively by Hyprland via `windowrulev2`**
4. On game close, restores Steam Big Picture to the game workspace
5. Optionally powers down the system after late-night idle timeout

## Architecture

```
game_session.py          Entry point — event loop, startup, signal handling, power/shutdown
game_detector.py         State machine + sync engine (event → model → state → action)
steam.py                 Steam window operations (hide/show/focus)
hyprland.py              Hyprctl command socket + event socket clients
state_machine.py         AppState transitions with guards
events.py                Hyprland event parsing + WindowInfo model
config.py                Config loading from JSON
proc_util.py             /proc child-process detection (proactive game launch)
config.json              User-facing defaults
start_session.sh         Sunshine launcher script
sunshine_backup/         Placeholder for Sunshine config backups (see SANITIZATION_GUIDE.md)
```

### State Machine

```
IDLE ──→ STEAM_READY ──→ GAME_RUNNING
              ↑               │
              └───────────────┘
                    │
              RESTORING_STEAM
```

| State | Meaning |
|---|---|
| `IDLE` | No Steam window detected |
| `STEAM_READY` | Steam is on workspace 7, Big Picture is visible |
| `GAME_RUNNING` | A game is active; Steam is in `special:steam` |
| `RESTORING_STEAM` | Game closed; Steam is being brought back |

### Fullscreen Strategy

Python does **not** dispatch fullscreen commands. Hyprland handles it natively:

```conf
windowrulev2 = fullscreen, workspace:7
```

### Power Management

The daemon optionally manages CPU power profiles via `powerprofilesctl`:

- **Startup**: Sets `power-saver` profile
- **Shutdown**: Restores `balanced` profile

Enable/disable via `power_saver_enabled` in config.

### Auto-Shutdown Guard

Optional late-night idle shutdown with 3-layer safety:

1. **Time window**: Only active between configurable hours (default 23:00–02:00)
2. **Game-active check**: Never triggers during `GAME_RUNNING` state
3. **Two-check confirmation**: Requires two consecutive idle detections + 5s grace period

Enable via `shutdown_guard_enabled` in config.

## Usage

### Sunshine Integration

```bash
./start_session.sh    # do command (runs daemon in background)
kill <PID>            # undo command (sends SIGTERM)
```

### Manual

```bash
python game_session.py --debug
```

### Arguments

| Argument | Description |
|---|---|
| `--config PATH` | Path to config file (default: `~/.config/game-session-manager/config.json`) |
| `--big-picture` | Launch Steam Big Picture on start (not yet implemented) |
| `--debug` | Enable debug logging |

## Configuration

Config is loaded from `~/.config/game-session-manager/config.json`
or `./config.json` (relative to script).

```json
{
    "steam_classes": ["steam"],
    "ignored_classes": ["steam", "waybar", "rofi", "dunst", "xdg-desktop-portal"],
    "game_workspace": 7,
    "steam_workspace": "special:steam",
    "power_saver_enabled": true,
    "shutdown_guard_enabled": false,
    "shutdown_window_start": 23,
    "shutdown_window_end": 2,
    "shutdown_idle_minutes": 15
}
```

| Key | Type | Default | Description |
|---|---|---|---|
| `steam_classes` | list | `["steam"]` | Window classes considered as Steam |
| `ignored_classes` | list | see above | Window classes ignored by game detection |
| `game_workspace` | int | `7` | Workspace where games run (streamed via Moonlight) |
| `steam_workspace` | string | `"special:steam"` | Hidden workspace for Steam during game sessions |
| `power_saver_enabled` | bool | `true` | Set power-saver on startup, balanced on exit |
| `shutdown_guard_enabled` | bool | `false` | Enable late-night idle auto-shutdown |
| `shutdown_window_start` | int | `23` | Start of shutdown window (hour, 0–23) |
| `shutdown_window_end` | int | `2` | End of shutdown window (hour, 0–23) |
| `shutdown_idle_minutes` | int | `15` | Idle minutes before shutdown triggers |

### Required Hyprland Rule

Add to `~/.config/hypr/hyprland.conf`:

```conf
windowrulev2 = fullscreen, workspace:7
```

## Requirements

- Python 3.12+
- Hyprland
- Sunshine + Moonlight
- `power-profiles-daemon` (optional, for power management)
- `sudo` access for shutdown guard (optional)

## License

MIT
