#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
setsid python "$DIR/game_session.py" > /dev/null 2>&1 &
