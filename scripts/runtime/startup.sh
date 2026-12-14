#!/bin/bash
set -eo pipefail
source /opt/gow/launch-comp.sh

exec 9>/library/Saves/.moondock-session.lock
flock -n 9 || { echo "MoonDock 正在另一台终端使用"; exit 1; }

for steam_lock in /library/Steam/config/htmlcache/Singleton{Lock,Socket,Cookie}; do
  if [[ -L "$steam_lock" ]]; then
    unlink -- "$steam_lock"
  fi
done

mkdir -p "$HOME/.config/pegasus-frontend" "$HOME/.config/retroarch"
settings="$HOME/.config/pegasus-frontend/settings.txt"
if [[ ! -f "$settings" ]]; then
  printf '%s\n' 'general.locale: zh' 'providers.steam.enabled: false' > "$settings"
fi

moondock init-defaults
moondock scan
launcher /opt/moondock/frontend.sh
