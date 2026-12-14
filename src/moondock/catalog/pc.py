"""Generate Pegasus collections for Windows, Galgame, Steam, and launcher tools."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from moondock.catalog.cover_art import ensure_cached_cover
from moondock.config import MoonDockPaths, atomic_write_text, clean_text, prune_stale_files
from moondock.runners.wine import find_executable, load_profile

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")
VIDEO_EXTS = (".webm", ".mp4")


def _load_media_index(paths: MoonDockPaths) -> dict:
    index_file = paths.media / "index.json"
    if not index_file.is_file():
        return {}
    try:
        data = json.loads(index_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _external_media(
    paths: MoonDockPaths, group: str, name: str, exts: tuple[str, ...] = IMAGE_EXTS
) -> Path | None:
    for ext in exts:
        candidate = paths.covers / group / f"{name}{ext}"
        if candidate.is_file():
            return candidate
    return None


def _local_media(folder: Path, stem: str, exts: tuple[str, ...] = IMAGE_EXTS) -> Path | None:
    for ext in exts:
        candidate = folder / f"{stem}{ext}"
        if candidate.is_file():
            return candidate
    return None


def _append_presentation(
    rows: list[str],
    paths: MoonDockPaths,
    index: dict,
    key: str,
    *,
    original: Path | None = None,
    custom: Path | None = None,
    title: str = "",
    system: str = "",
    intro: Path | None = None,
    clip: Path | None = None,
    fallback_description: str = "",
) -> None:
    details = index.get(key, {})
    cover: Path | None = paths.media / key / "cover.jpg"
    cache_dir = paths.cover_cache / "PC"

    if custom and custom.is_file():
        cover = ensure_cached_cover(cache_dir, key, custom, title, system)
    elif not cover.is_file() and title:
        source = original if original and original.is_file() else None
        cover = ensure_cached_cover(cache_dir, key, source, title, system)

    if cover and cover.is_file():
        rows.append(f"assets.boxFront: {cover}")

    if intro and intro.is_file():
        description = intro.read_text(encoding="utf-8-sig", errors="replace")
    else:
        description = fallback_description or details.get("description", "")
    if description:
        rows.append(f"description: {clean_text(description)}")

    if clip and clip.is_file():
        rows.append(f"assets.video: {clip}")
        return
    for ext in ("webm", "mp4"):
        video = paths.media / key / f"preview.{ext}"
        if video.is_file():
            rows.append(f"assets.video: {video}")
            break


def _scan_folder_collection(
    paths: MoonDockPaths,
    index: dict,
    *,
    collection: str,
    source_root: Path,
    out_name: str,
    launch_cmd: str,
    key_prefix: str,
    marker_suffix: str,
    is_galgame: bool,
) -> Path:
    rows = [f"collection: {collection}", f'launch: {launch_cmd} "{{file.path}}"']
    out_dir = paths.pc_generated / out_name
    out_dir.mkdir(parents=True, exist_ok=True)
    source_root.mkdir(parents=True, exist_ok=True)
    active: set[str] = set()

    for folder in sorted(source_root.iterdir()):
        if not folder.is_dir() or folder.is_symlink() or folder.name.startswith("."):
            continue
        profile = load_profile(folder, is_galgame=is_galgame, profile_dir=paths.galgame_profiles)
        exe = find_executable(folder, profile=profile, filter_helpers=is_galgame)
        if exe is None:
            continue

        key = key_prefix + hashlib.sha256(folder.name.encode()).hexdigest()[:16]
        marker = out_dir / f"{key}{marker_suffix}"
        atomic_write_text(marker, f"{exe}\n")
        active.add(marker.name)

        title_file = _external_media(paths, collection, folder.name, (".title.txt",)) or _local_media(
            folder, folder.name, (".title.txt",)
        )
        profile_title = profile.get("title") if isinstance(profile.get("title"), str) else ""
        title = clean_text(
            profile_title
            or (title_file.read_text(encoding="utf-8-sig", errors="replace") if title_file else "")
            or index.get(key, {}).get("title")
            or folder.name
        ) or folder.name

        rows.extend(["", f"game: {title}", f"file: {marker.name}"])

        local_cover = _local_media(folder, "cover")
        original = local_cover or exe.with_suffix(".png")
        custom = _external_media(paths, collection, folder.name) or local_cover
        intro = _external_media(paths, collection, folder.name, (".txt",)) or folder / "description.txt"
        clip = _external_media(paths, collection, folder.name, VIDEO_EXTS) or _local_media(
            folder, "preview", VIDEO_EXTS
        )
        fallback_desc = profile.get("description", "") if isinstance(profile.get("description"), str) else ""
        _append_presentation(
            rows,
            paths,
            index,
            key,
            original=original,
            custom=custom,
            title=title,
            system=collection,
            intro=intro,
            clip=clip,
            fallback_description=fallback_desc,
        )

    prune_stale_files(out_dir, marker_suffix, active)
    atomic_write_text(out_dir / "metadata.pegasus.txt", "\n".join(rows) + "\n")
    return out_dir


def _scan_steam(paths: MoonDockPaths, index: dict) -> Path:
    rows = ["collection: Steam", 'launch: moondock play-steam "{file.path}"']
    out_dir = paths.pc_generated / "steam"
    out_dir.mkdir(parents=True, exist_ok=True)
    active: set[str] = set()
    steamapps = paths.steam / "steamapps"

    if steamapps.is_dir():
        for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
            fields = dict(
                re.findall(
                    r'^\s*"(appid|name|StateFlags)"\s+"([^"]+)"',
                    manifest.read_text(errors="replace"),
                    re.M,
                )
            )
            appid = fields.get("appid", "")
            raw_title = clean_text(fields.get("name", ""))
            flags = fields.get("StateFlags", "")
            if (
                not appid.isascii()
                or not appid.isdecimal()
                or not raw_title
                or not flags.isascii()
                or not flags.isdecimal()
                or not (int(flags) & 4)
            ):
                continue
            if re.match(r"^(Proton |Steam Linux Runtime|Steamworks Common Redistributables)", raw_title):
                continue

            marker = out_dir / f"{appid}.steam"
            marker.touch(exist_ok=True)
            active.add(marker.name)

            key = f"steam-{appid}"
            title = clean_text(index.get(key, {}).get("title", raw_title)) or raw_title
            rows.extend(["", f"game: {title}", f"file: {marker.name}"])

            custom = paths.library / "PC" / f"{appid}.png"
            cached = paths.steam / "appcache/librarycache"
            art_candidates: list[Path] = [custom, cached / f"{appid}_library_600x900.jpg"]
            if (cached / appid).is_dir():
                art_candidates.extend(sorted((cached / appid).rglob("*600x900*")))

            _append_presentation(
                rows,
                paths,
                index,
                key,
                original=next((p for p in art_candidates if p.is_file()), None),
                custom=_external_media(paths, "Steam", appid) or custom,
                title=title,
                system="Steam",
                intro=_external_media(paths, "Steam", appid, (".txt",)) or custom.with_suffix(".txt"),
                clip=_external_media(paths, "Steam", appid, VIDEO_EXTS) or custom.with_suffix(".webm"),
            )

    prune_stale_files(out_dir, ".steam", active)
    atomic_write_text(out_dir / "metadata.pegasus.txt", "\n".join(rows) + "\n")
    return out_dir


def _scan_tools(paths: MoonDockPaths, index: dict) -> Path:
    rows = ["collection: 启动器"]
    out_dir = paths.pc_generated / "tools"
    out_dir.mkdir(parents=True, exist_ok=True)
    for title, action in (("Steam", "steam-client"), ("Lutris", "lutris")):
        marker = out_dir / f"{action}.entry"
        marker.touch(exist_ok=True)
        rows.extend(
            ["", f"game: {title}", f"file: {marker.name}", f"launch: /opt/moondock/launch.sh {action}"]
        )
        _append_presentation(rows, paths, index, f"tool-{title.lower()}")
    atomic_write_text(out_dir / "metadata.pegasus.txt", "\n".join(rows) + "\n")
    return out_dir


def scan_pc_catalog(paths: MoonDockPaths | None = None) -> list[Path]:
    """Refresh Pegasus metadata for Windows, Galgame, Steam, and launcher tools."""
    paths = paths or MoonDockPaths()
    paths.pc_generated.mkdir(parents=True, exist_ok=True)
    paths.galgame_profiles.mkdir(parents=True, exist_ok=True)
    index = _load_media_index(paths)

    windows_dir = _scan_folder_collection(
        paths,
        index,
        collection="Windows",
        source_root=paths.windows,
        out_name="windows",
        launch_cmd="moondock play-windows",
        key_prefix="win-",
        marker_suffix=".win",
        is_galgame=False,
    )
    galgame_dir = _scan_folder_collection(
        paths,
        index,
        collection="Galgame",
        source_root=paths.galgame,
        out_name="galgame",
        launch_cmd="moondock play-galgame",
        key_prefix="gal-",
        marker_suffix=".gal",
        is_galgame=True,
    )
    steam_dir = _scan_steam(paths, index)
    tools_dir = _scan_tools(paths, index)
    return [galgame_dir, steam_dir, windows_dir, tools_dir]
