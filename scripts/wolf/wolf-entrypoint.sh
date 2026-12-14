#!/bin/sh
set -eu

runtime_dir=${XDG_RUNTIME_DIR:-/tmp/sockets}

clear_socket_placeholder() {
    path=$1
    if [ -d "$path" ] && [ ! -L "$path" ]; then
        # A restored app's bind mount can create an empty directory at a socket path.
        rmdir -- "$path"
        printf 'Cleared stale socket directory %s\n' "$path"
    fi
}

clear_socket_placeholder "$runtime_dir/pulse-socket"
for path in "$runtime_dir"/wayland-*; do
    case "${path##*/}" in
        wayland-|wayland-*[!0-9]*) continue ;;
    esac
    clear_socket_placeholder "$path"
done

exec /entrypoint.sh "$@"
