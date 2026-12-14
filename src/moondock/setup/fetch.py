"""Fetch and verify upstream Libretro cores, assets, and Eden AppImage during image builds."""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile

from moondock.config import MoonDockPaths


def allow_rolling_cores() -> bool:
    return os.environ.get("ALLOW_ROLLING_CORES", "0").strip().lower() in ("1", "true", "yes")


def verify_digest(name: str, actual: str, expected: str, *, rolling: bool = False) -> None:
    if actual == expected:
        return
    if rolling and allow_rolling_cores():
        print(
            f"Notice: rolling upstream asset '{name}' updated "
            f"(expected {expected[:12]}, got {actual[:12]})",
            file=sys.stderr,
            flush=True,
        )
        return
    raise AssertionError(f"Checksum changed for {name}: expected {expected}, got {actual}")


def _ensure_layout(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "cores").mkdir(exist_ok=True)
    (out / "system").mkdir(exist_ok=True)
    (out / "compat").mkdir(exist_ok=True)
    compat_bz2 = out / "compat/libbz2.so.1.0"
    if not compat_bz2.exists() and not compat_bz2.is_symlink():
        compat_bz2.symlink_to("/usr/lib64/libbz2.so.1")


def install_item(item: tuple[str, dict], *, out: Path) -> None:
    name, info = item
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        download_path = folder / "download"
        for attempt in range(3):
            try:
                req = Request(info["url"], headers={"User-Agent": "MoonDock/1.1"})
                with urlopen(req, timeout=120) as resp, download_path.open("wb") as handle:
                    shutil.copyfileobj(resp, handle)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(2)

        if name == "eden":
            with download_path.open("rb") as fh:
                actual = hashlib.file_digest(fh, "sha256").hexdigest()
            verify_digest("eden", actual, info["sha256"], rolling=False)
            download_path.chmod(0o755)
            subprocess.run(
                [str(download_path), "--appimage-extract"],
                cwd=folder,
                check=True,
                stdout=subprocess.DEVNULL,
            )
            extracted = (folder / "squashfs-root").resolve(strict=True)
            assert extracted.is_relative_to(folder) and (extracted / "bin/eden-cli").is_file()
            target_eden = out / "eden"
            if target_eden.exists():
                shutil.rmtree(target_eden)
            shutil.move(extracted, target_eden)
        elif name.endswith("_assets"):
            with ZipFile(download_path) as zf:
                tree = hashlib.sha256()
                for member in sorted(zf.namelist()):
                    if member.endswith("/"):
                        continue
                    if not member.startswith(("PPSSPP/", "dolphin-emu/")) or ".." in Path(member).parts:
                        raise ValueError(f"Unexpected asset path: {member}")
                    data = zf.read(member)
                    tree.update(member.encode() + b"\0" + hashlib.sha256(data).digest())
                    target = out / "system" / member
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                verify_digest(name, tree.hexdigest(), info["tree_sha256"], rolling=True)
        else:
            with ZipFile(download_path) as zf:
                lib_name = f"{name}_libretro.so"
                data = zf.read(lib_name)
                actual = hashlib.sha256(data).hexdigest()
                verify_digest(name, actual, info["file_sha256"], rolling=True)
                (out / "cores" / lib_name).write_bytes(data)

        print("Verified", name, flush=True)


def fetch_all(*, manifest_path: Path | None = None, out_dir: Path | None = None) -> None:
    paths = MoonDockPaths()
    manifest_file = manifest_path or (paths.config_dir / "downloads.json")
    out = out_dir or paths.emulators
    _ensure_layout(out)
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    with cf.ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda entry: install_item(entry, out=out), manifest.items()))
