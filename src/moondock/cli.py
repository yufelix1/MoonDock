"""Unified CLI entrypoint for all MoonDock runtime and Wolf server operations."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="moondock", description="MoonDock runtime & Wolf CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-defaults", help="Seed default Chinese/landscape emulator configs and symlinks")

    scan_cmd = sub.add_parser("scan", help="Refresh Pegasus catalogs for PC, Galgame, Steam, and ROMs")
    scan_cmd.add_argument("--pc-only", action="store_true", help="Only scan PC/Galgame/Steam collections")
    scan_cmd.add_argument("--roms-only", action="store_true", help="Only scan console ROM collections")

    play_rom = sub.add_parser("play-rom", help="Launch a console ROM entry via RetroArch or Eden")
    play_rom.add_argument("platform")
    play_rom.add_argument("marker", type=Path)

    play_win = sub.add_parser("play-windows", help="Launch a Windows PC entry via Wine")
    play_win.add_argument("marker", type=Path)

    play_gal = sub.add_parser("play-galgame", help="Launch a Galgame entry via Galgame-tuned Wine")
    play_gal.add_argument("marker", type=Path)

    play_steam = sub.add_parser("play-steam", help="Launch and track a Steam game by marker file")
    play_steam.add_argument("marker", type=Path)

    sub.add_parser("steam-client", help="Open Steam library management window and wait for close")

    bridge = sub.add_parser("steam-input-bridge", help="Expose Steam Input virtual pads inside container")
    bridge.add_argument("gid", type=int)

    fetch = sub.add_parser("fetch-emulators", help="Fetch and verify upstream Libretro cores and Eden")
    fetch.add_argument("--manifest", type=Path, default=None, help="Path to downloads.json")
    fetch.add_argument("--out", type=Path, default=None, help="Target emulator directory")

    wolf = sub.add_parser("wolf-init", help="Initialize Wolf NAS mounts, config.toml, and exec Wolf")
    wolf.add_argument("wolf_args", nargs=argparse.REMAINDER)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "init-defaults":
        from moondock.setup.defaults import initialize_user_defaults

        initialize_user_defaults()
        return 0

    if args.command == "scan":
        from moondock.catalog.pc import scan_pc_catalog
        from moondock.catalog.roms import refresh_rom_library

        if not args.roms_only:
            scan_pc_catalog()
        if not args.pc_only:
            refresh_rom_library()
        return 0

    if args.command == "play-rom":
        from moondock.runners.retroarch import play_rom_entry

        return play_rom_entry(args.platform, args.marker)

    if args.command == "play-windows":
        from moondock.runners.wine import launch_windows_marker

        return launch_windows_marker(args.marker)

    if args.command == "play-galgame":
        from moondock.runners.wine import launch_galgame_marker

        return launch_galgame_marker(args.marker)

    if args.command == "play-steam":
        from moondock.runners.steam import launch_steam_game

        return launch_steam_game(args.marker)

    if args.command == "steam-client":
        from moondock.runners.steam import launch_steam_client

        return launch_steam_client()

    if args.command == "steam-input-bridge":
        from moondock.runners.steam import run_steam_input_bridge

        run_steam_input_bridge(args.gid)
        return 0

    if args.command == "fetch-emulators":
        from moondock.setup.fetch import fetch_all

        fetch_all(manifest_path=args.manifest, out_dir=args.out)
        return 0

    if args.command == "wolf-init":
        from moondock.wolf.server import run_wolf_server

        run_wolf_server(args.wolf_args)
        return 0

    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
