#!/bin/bash
set -e

# Docker creates a private node for --device. Grant the hall user access and start the bridge.
if [[ -c /dev/uinput && -d /run/udev/data ]]; then
    gid=$(id -g "${UNAME:-retro}")
    chgrp "$gid" /dev/uinput
    chmod 0660 /dev/uinput
    moondock steam-input-bridge "$gid" &
fi
