"""Multi-console ROM dispatcher for RetroArch cores and Switch (Eden)."""
from __future__ import annotations

import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

from moondock.config import PLATFORM_MAP, MoonDockPaths
from moondock.runners.controls import launch_retroarch
from moondock.runners.formats import prepare_3ds, prepare_gcz
from moondock.runners.switch import launch_switch


def _show_message(text: str) -> None:
    subprocess.run(["zenity", "--info", "--title=MoonDock", "--text", text], check=False)


def has_valid_ps2_bios(bios_dir: Path) -> bool:
    if not bios_dir.is_dir():
        return False
    for entry in bios_dir.glob("*"):
        if entry.is_file() and entry.stat().st_size == 4 * 1024 * 1024:
            if b"ROMVER" in entry.read_bytes():
                return True
    return False


def resolve_core(
    platform: str,
    *,
    bios_dir: Path | None = None,
    core_dirs: tuple[Path, ...] | None = None,
    paths: MoonDockPaths | None = None,
) -> tuple[str, Path]:
    """Select the highest-priority installed Libretro core for a given platform."""
    paths = paths or MoonDockPaths()
    spec = PLATFORM_MAP[platform]
    candidates = spec.cores
    if platform == "PS2" and has_valid_ps2_bios(bios_dir or (paths.bios / "pcsx2/bios")):
        candidates = ("pcsx2", "play")

    search_dirs = core_dirs or paths.core_dirs
    for name in candidates:
        for directory in search_dirs:
            lib = directory / f"{name}_libretro.so"
            if lib.is_file():
                return name, lib
    return candidates[0], search_dirs[0] / f"{candidates[0]}_libretro.so"


def play_rom_entry(platform: str, marker: Path, *, paths: MoonDockPaths | None = None) -> int:
    """Resolve a ROM marker file, preprocess formats if needed, and run the emulator."""
    paths = paths or MoonDockPaths()
    if platform not in PLATFORM_MAP:
        print(f"Unsupported platform: {platform}", file=sys.stderr)
        return 2

    rom = Path(marker.read_text(encoding="utf-8").strip())
    if not rom.is_file() or not rom.resolve().is_relative_to(paths.roms.resolve()):
        print("ROM missing", file=sys.stderr)
        return 1

    if platform == "Switch":
        keys = paths.home / ".local/share/eden/keys/prod.keys"
        if not keys.is_file():
            _show_message("请将自己设备导出的 prod.keys 放入 library/BIOS/Switch/keys/。")
            return 1
        env = dict(
            os.environ,
            LC_ALL="C.UTF-8",
            SDL_VIDEODRIVER="x11",
            SDL_VIDEO_DRIVER="x11",
            XDG_SESSION_TYPE="x11",
            QT_QPA_PLATFORM="xcb",
        )
        env.pop("WAYLAND_DISPLAY", None)
        return launch_switch(paths.emulators / "eden/bin/eden-cli", rom, env, paths=paths)

    game = rom
    if platform == "3DS":
        try:
            prepared = prepare_3ds(rom, paths.prepared / "3ds")
        except (ValueError, KeyError, OSError, IndexError) as exc:
            _show_message(f"这份 3DS 文件无法读取。{exc}")
            return 1
        if not prepared:
            _show_message("这份 3DS 文件仍然加密，请提供自己导出的解密版。")
            return 1
        game = prepared

    if platform == "Wii" and rom.suffix.lower() == ".gcz":
        game_id = hashlib.sha256(str(rom).encode()).hexdigest()[:20]
        try:
            game = prepare_gcz(rom, paths.prepared / "wii", game_id) or rom
        except (ValueError, OSError, struct.error, zlib.error) as exc:
            _show_message(f"这份 Wii GCZ 文件无法读取。{exc}")
            return 1

    core, lib = resolve_core(platform, paths=paths)
    if not lib.is_file():
        _show_message(f"未找到 {platform} 模拟器核心（{lib.name}）。")
        return 1

    relative = rom.relative_to(paths.roms).parent
    save_dir = paths.saves / "RetroArch" / relative
    state_dir = paths.saves / "States" / relative
    save_dir.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)

    spec = PLATFORM_MAP[platform]
    configs: list[Path | str] = [paths.config_dir / "retroarch.cfg"]
    if spec.hardware_gl or core in ("swanstation", "beetle_psx_hw"):
        configs.append(paths.config_dir / "hardware.cfg")

    env = dict(os.environ, LC_ALL="C.UTF-8")
    if core == "play":
        env["LD_LIBRARY_PATH"] = f"{paths.emulators / 'compat'}:{env.get('LD_LIBRARY_PATH', '')}"

    with tempfile.NamedTemporaryFile(mode="w", suffix=".cfg", encoding="utf-8") as override:
        override.write(
            f'savefile_directory = "{save_dir}"\n'
            f'savestate_directory = "{state_dir}"\n'
            f'cheat_database_path = "{paths.cheats / "RetroArch"}"\n'
            'sort_savefiles_enable = "false"\n'
            'sort_savestates_enable = "false"\n'
            'sort_savefiles_by_content_enable = "false"\n'
            'sort_savestates_by_content_enable = "false"\n'
        )
        override.flush()
        return launch_retroarch(
            lib,
            game,
            [*configs, override.name],
            env,
            hotkeys_cfg=paths.config_dir / "hotkeys.cfg",
        )
