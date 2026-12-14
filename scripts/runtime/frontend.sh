#!/bin/bash
set -e
export XDG_SESSION_TYPE=x11 QT_QPA_PLATFORM=xcb
unset WAYLAND_DISPLAY
exec pegasus-fe
