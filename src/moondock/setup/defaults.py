"""Apply initial Chinese language, widescreen layout, and BIOS/Galgame defaults."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

from moondock.config import MoonDockPaths


def merge_ini_file(path: Path, sections: dict[str, dict[str, str]], separator: str) -> None:
    """Atomically update or create a flat/sectioned INI/CFG file preserving unrelated lines."""
    before = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    remaining = {section: dict(items) for section, items in sections.items()}
    section = ""
    result: list[str] = []

    def append_missing() -> None:
        for key, value in remaining.pop(section, {}).items():
            result.append(key + separator + value)

    for line in before.splitlines():
        header = re.fullmatch(r"\s*\[([^]]+)\]\s*", line)
        if header:
            append_missing()
            section = header[1]
        elif "=" in line and not line.lstrip().startswith(("#", ";")):
            key = line.split("=", 1)[0].strip()
            if key in sections.get(section, {}):
                line = key + separator + sections[section][key]
                remaining.get(section, {}).pop(key, None)
        result.append(line)

    append_missing()
    for sec_name, items in remaining.items():
        if sec_name:
            result.extend(["", f"[{sec_name}]"])
        result.extend(key + separator + value for key, value in items.items())

    after = "\n".join(result) + "\n"
    if after == before:
        return

    path.parent.mkdir(parents=True, exist_ok=True)
    st = path.stat() if path.exists() else path.parent.stat()
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as out:
        out.write(after)
        tmp = Path(out.name)
    try:
        tmp.chmod(st.st_mode & 0o777 if path.exists() else 0o644)
        if os.geteuid() == 0:
            os.chown(tmp, st.st_uid, st.st_gid)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _seed_if_missing(path: Path, sections: dict[str, dict[str, str]], separator: str) -> None:
    if not path.exists():
        merge_ini_file(path, sections, separator)


def _link_once(link: Path, target: Path) -> None:
    if not link.exists() and not link.is_symlink():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target, target_is_directory=True)


def initialize_user_defaults(paths: MoonDockPaths | None = None) -> None:
    """Seed RetroArch, core options, Eden language, BIOS links, and Galgame folders."""
    paths = paths or MoonDockPaths()
    cfg_root = paths.home / ".config"
    retro = cfg_root / "retroarch"

    _seed_if_missing(retro / "retroarch.cfg", {"": {"user_language": '"12"'}}, " = ")

    core_defaults = {
        "Azahar": {
            "citra_language_value": "Simplified Chinese",
            "citra_layout_option": "side_by_side",
            "citra_swap_screen": "Top",
        },
        "DeSmuME 2015": {"desmume_screens_layout": "left/right"},
        "melonDS": {"melonds_screen_layout": "Left/Right"},
        "PPSSPP": {"ppsspp_language": "Chinese Simplified"},
        "dolphin-emu": {"dolphin_language": "7"},
    }
    for core_name, values in core_defaults.items():
        quoted = {k: f'"{v}"' for k, v in values.items()}
        _seed_if_missing(retro / "config" / core_name / f"{core_name}.opt", {"": quoted}, " = ")

    eden_system = {"language_index": "15", r"language_index\default": "false"}
    _seed_if_missing(cfg_root / "eden/sdl2-config.ini", {"System": eden_system}, "=")
    _seed_if_missing(
        cfg_root / "eden/qt-config.ini",
        {
            "System": eden_system,
            "UI": {r"Paths\language": "zh_CN", r"Paths\language\default": "false"},
        },
        "=",
    )

    for system_asset in ("PPSSPP", "dolphin-emu"):
        _link_once(paths.bios / system_asset, paths.emulators / "system" / system_asset)

    switch_keys = paths.bios / "Switch/keys"
    switch_keys.mkdir(parents=True, exist_ok=True)
    _link_once(paths.home / ".local/share/eden/keys", switch_keys)

    paths.galgame.mkdir(parents=True, exist_ok=True)
    paths.galgame_profiles.mkdir(parents=True, exist_ok=True)
