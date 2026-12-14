#!/bin/bash
set -euo pipefail
# Pegasus waits for this script; keep the process lifetime tied to the selected app.
case "$1" in
  windows)
    exec moondock play-windows "$2"
    ;;
  galgame)
    exec moondock play-galgame "$2"
    ;;
  steam)
    exec moondock play-steam "$2"
    ;;
  steam-client)
    exec moondock steam-client
    ;;
  lutris)
    exec lutris
    ;;
  *)
    exit 2
    ;;
esac
