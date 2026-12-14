"""Centralized paths, platform registry, and safe filesystem utilities."""
from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PlatformSpec:
    """Declarative specification for a supported console or handheld platform."""

    name: str
    shortname: str
    extensions: tuple[str, ...]
    cores: tuple[str, ...] = ()
    hardware_gl: bool = False
    retroarch_saves: bool = True


# Single source of truth used by ROM scanning, RetroArch launching, and Wolf directory setup.
PLATFORMS: tuple[PlatformSpec, ...] = (
    PlatformSpec("FC", "nes", (".nes",), cores=("fceumm",)),
    PlatformSpec("SFC", "snes", (".sfc", ".smc"), cores=("snes9x",)),
    PlatformSpec("GBC", "gbc", (".gb", ".gbc"), cores=("gambatte",)),
    PlatformSpec("GBA", "gba", (".gba",), cores=("mgba",)),
    PlatformSpec("NDS", "nds", (".nds", ".dsi"), cores=("melonds", "desmume", "desmume2015")),
    PlatformSpec(
        "PS1",
        "psx",
        (".chd", ".cue", ".pbp", ".m3u", ".iso"),
        cores=("swanstation", "beetle_psx_hw", "pcsx_rearmed"),
    ),
    PlatformSpec("PSP", "psp", (".iso", ".cso", ".pbp"), cores=("ppsspp",), hardware_gl=True),
    PlatformSpec("PS2", "ps2", (".iso", ".chd"), cores=("play",), hardware_gl=True),
    PlatformSpec("3DS", "3ds", (".3ds", ".cci", ".cxi", ".cia"), cores=("azahar",), hardware_gl=True),
    PlatformSpec(
        "Wii",
        "wii",
        (".iso", ".gcz", ".wbfs", ".rvz", ".wad"),
        cores=("dolphin",),
        hardware_gl=True,
    ),
    PlatformSpec("Switch", "switch", (".nsp", ".xci"), cores=(), retroarch_saves=False),
)

PLATFORM_MAP: dict[str, PlatformSpec] = {spec.name: spec for spec in PLATFORMS}
SYSTEM_NAMES: tuple[str, ...] = tuple(spec.name for spec in PLATFORMS)


@dataclass(frozen=True)
class MoonDockPaths:
    """Runtime filesystem layout (overrideable in tests)."""

    library: Path = Path("/library")
    roms: Path = Path("/rom-source")
    covers: Path = Path("/covers")
    cover_cache: Path = Path("/cover-cache")
    saves: Path = Path("/player-saves")
    cheats: Path = Path("/cheats")
    app_root: Path = Path("/opt/moondock")
    emulators: Path = Path("/opt/moondock-emulators")
    system_cores: Path = Path("/usr/lib64/libretro")
    home: Path = Path.home()

    @property
    def pc_generated(self) -> Path:
        return self.library / "PC/generated"

    @property
    def media(self) -> Path:
        return self.library / "Media"

    @property
    def windows(self) -> Path:
        return self.library / "Windows"

    @property
    def galgame(self) -> Path:
        return self.library / "Galgame"

    @property
    def wine(self) -> Path:
        return self.library / "Wine"

    @property
    def steam(self) -> Path:
        return self.library / "Steam"

    @property
    def bios(self) -> Path:
        return self.library / "BIOS"

    @property
    def galgame_profiles(self) -> Path:
        return self.library / "Emulators/Profiles/Galgame"

    @property
    def switch_profiles(self) -> Path:
        return self.library / "Emulators/Profiles/Switch"

    @property
    def prepared(self) -> Path:
        return self.library / "Emulators/prepared"

    @property
    def config_dir(self) -> Path:
        return self.app_root / "config"

    @property
    def core_dirs(self) -> tuple[Path, Path]:
        return (self.emulators / "cores", self.system_cores)


def clean_text(value: object) -> str:
    """Collapse line breaks and surrounding whitespace for Pegasus metadata fields."""
    return " ".join(str(value).splitlines()).strip()


def atomic_write_text(path: Path, content: str, *, mode: int | None = None) -> bool:
    """Atomically write UTF-8 text if changed. Returns True when the file was updated."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == content:
                return False
        except OSError:
            pass
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        if mode is not None:
            tmp_path.chmod(mode)
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
    return True


def prune_stale_files(directory: Path, suffix: str, active_names: set[str]) -> int:
    """Remove generated marker files in `directory` that are no longer active."""
    removed = 0
    if not directory.is_dir():
        return 0
    for entry in directory.glob(f"*{suffix}"):
        if entry.name not in active_names:
            entry.unlink(missing_ok=True)
            removed += 1
    return removed
