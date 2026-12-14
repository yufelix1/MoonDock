"""Generate Pegasus collections from read-only console ROM and cover directories."""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

from moondock.catalog.cover_art import ensure_cached_cover
from moondock.catalog.discovery import display_title, is_switch_addon
from moondock.config import PLATFORMS, MoonDockPaths, atomic_write_text, clean_text, prune_stale_files

IMAGE_EXTS = (".jpg", ".png", ".jpeg", ".webp")
VIDEO_EXTS = (".webm", ".mp4")
SWITCH_ADDON_NAME_RE = re.compile(r"\b(?:DLC|update|patch)\b|追加内容|更新包", re.I)


def sidecar_file(paths: MoonDockPaths, rom: Path, rel: Path, exts: tuple[str, ...]) -> Path | None:
    """Look up sidecar media/text next to the ROM or under /covers/<rel.parent>."""
    for parent in (paths.covers / rel.parent, rom.parent):
        for ext in exts:
            candidate = parent / f"{rom.stem}{ext}"
            if candidate.is_file():
                return candidate
    return None


def playlist_members(root: Path) -> set[Path]:
    """Collect disc images referenced by .m3u playlists so multi-disc games list once."""
    hidden: set[Path] = set()
    resolved_root = root.resolve()
    for m3u in root.rglob("*.m3u"):
        if not m3u.is_file():
            continue
        try:
            for line in m3u.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                entry = line.strip()
                if not entry or entry.startswith("#"):
                    continue
                target = (m3u.parent / entry.replace("\\", "/")).resolve()
                if target.is_relative_to(resolved_root):
                    hidden.add(target)
        except OSError:
            continue
    return hidden


def scan_roms(paths: MoonDockPaths | None = None) -> list[Path]:
    """Scan all configured console ROM directories and generate Pegasus metadata."""
    paths = paths or MoonDockPaths()
    non_empty_dirs: list[Path] = []
    resolved_rom_root = paths.roms.resolve() if paths.roms.exists() else paths.roms

    for spec in PLATFORMS:
        out_folder = paths.library / "ROMs" / spec.name
        entry_dir = out_folder / "entry"
        entry_dir.mkdir(parents=True, exist_ok=True)

        rows = [
            f"collection: {spec.name}",
            f"shortname: {spec.shortname}",
            f'launch: moondock play-rom {spec.name} "{{file.path}}"',
        ]
        active_markers: set[str] = set()
        platform_root = paths.roms / spec.name

        if platform_root.is_dir():
            ext_set = set(spec.extensions)
            hidden = playlist_members(platform_root) if ".m3u" in ext_set else set()

            for rom in sorted(platform_root.rglob("*")):
                if not rom.is_file() or rom.suffix.lower() not in ext_set:
                    continue
                rel = rom.relative_to(paths.roms)
                if any(part.startswith(".") for part in rel.parts):
                    continue
                if any(clean_text(part) != part for part in rel.parts):
                    print(
                        f"Skipping {rel}: remove line breaks and leading/trailing spaces from its path",
                        file=sys.stderr,
                    )
                    continue
                resolved = rom.resolve()
                if not resolved.is_relative_to(resolved_rom_root):
                    continue
                if resolved in hidden:
                    continue
                if spec.name == "Switch" and (
                    SWITCH_ADDON_NAME_RE.search(rom.stem) or is_switch_addon(rom)
                ):
                    continue

                key = hashlib.sha256(str(rel).encode()).hexdigest()[:20]
                title_file = sidecar_file(paths, rom, rel, (".title.txt",))
                title = (
                    clean_text(title_file.read_text(encoding="utf-8-sig", errors="replace"))
                    if title_file
                    else display_title(rom.stem)
                ) or rom.stem

                marker = entry_dir / f"{key}.rom"
                atomic_write_text(marker, f"{rom}\n")
                active_markers.add(marker.name)

                img = sidecar_file(paths, rom, rel, IMAGE_EXTS)
                art = ensure_cached_cover(
                    paths.cover_cache / "ROM" / spec.name,
                    key,
                    img,
                    title,
                    spec.name,
                    quality=89,
                )
                rows.extend(
                    [
                        "",
                        f"game: {title}",
                        f"file: {marker.relative_to(out_folder)}",
                        f"assets.boxFront: {art}",
                    ]
                )

                desc = sidecar_file(paths, rom, rel, (".txt",))
                if desc:
                    text = desc.read_text(encoding="utf-8-sig", errors="replace")
                    rows.append("description: " + clean_text(text))
                preview = sidecar_file(paths, rom, rel, VIDEO_EXTS)
                if preview:
                    rows.append(f"assets.video: {preview}")

        prune_stale_files(entry_dir, ".rom", active_markers)
        atomic_write_text(out_folder / "metadata.pegasus.txt", "\n".join(rows) + "\n")
        if len(rows) > 3:
            non_empty_dirs.append(out_folder)

    return non_empty_dirs


def refresh_rom_library(paths: MoonDockPaths | None = None) -> Path:
    """Scan ROMs and write Pegasus's game_dirs.txt including PC collections."""
    paths = paths or MoonDockPaths()
    rom_dirs = scan_roms(paths)
    pc_dirs = [paths.pc_generated / name for name in ("galgame", "steam", "windows", "tools")]
    all_dirs = [str(d) for d in (*rom_dirs, *pc_dirs)]
    game_dirs_file = paths.home / ".config/pegasus-frontend/game_dirs.txt"
    atomic_write_text(game_dirs_file, "\n".join(all_dirs) + "\n")
    return game_dirs_file
