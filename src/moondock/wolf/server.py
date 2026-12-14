"""Prepare persistent NAS directories and generate Wolf's config.toml before starting Wolf."""
from __future__ import annotations

import fcntl
import http.client
import json
import os
from pathlib import Path
import socket
import tempfile
import tomllib
import uuid

from moondock.config import PLATFORMS, SYSTEM_NAMES

BASE_DIR = Path("/moondock")
CONFIG_PATH = Path("/etc/wolf/cfg/config.toml")
TEMPLATE_DIR = Path("/opt/moondock/config")
ENTRYPOINT_SCRIPT = Path("/opt/moondock/wolf-entrypoint.sh")


def _default_uid() -> int:
    return int(os.environ.get("WOLF_DEFAULT_RUN_UID", "1000"))


def _default_gid() -> int:
    return int(os.environ.get("WOLF_DEFAULT_RUN_GID", "1001"))


def _default_runtime_image() -> str:
    return (
        os.environ.get("MOONDOCK_RUNTIME_IMAGE")
        or os.environ.get("FAN_RUNTIME_IMAGE")
        or "yufelix1/moondock-runtime:latest"
    ).strip() or "yufelix1/moondock-runtime:latest"


def resolve_mount_sources(base: Path = BASE_DIR) -> dict[str, str]:
    """Query the local Docker daemon to resolve host bind paths for this Wolf container."""
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(8)
    sock.connect("/var/run/docker.sock")
    conn = http.client.HTTPConnection("localhost")
    conn.sock = sock
    try:
        conn.request("GET", "/containers/" + socket.gethostname() + "/json")
        res = conn.getresponse()
        if res.status != 200:
            raise RuntimeError("Cannot resolve this Wolf container's Docker mounts")
        mounts = {m["Destination"]: m for m in json.load(res)["Mounts"]}
    finally:
        conn.close()

    result: dict[str, str] = {}
    for name in ("library", "roms", "saves", "cheats", "covers"):
        mount = mounts[str(base / name)]
        source = mount["Source"]
        if mount["Type"] != "bind" or not source.startswith("/") or any(c in source for c in ":\r\n"):
            raise ValueError(f"Expected a NAS bind directory for {name}")
        result[name] = source.rstrip("/") or "/"

    nested = any(
        a == b or Path(a) in Path(b).parents
        for k, a in result.items()
        for j, b in result.items()
        if k != j
    )
    if nested or "/" in result.values():
        raise ValueError("Choose separate data directories, not a filesystem root")
    return result


def _ensure_directory(path: Path, uid: int, gid: int) -> None:
    if path.is_symlink():
        raise ValueError(f"Expected a directory, got a symbolic link: {path}")
    if not path.exists():
        path.mkdir(mode=0o755)
        if os.geteuid() == 0:
            os.chown(path, uid, gid)
    elif os.geteuid() == 0 and path.stat().st_uid == 0 and not any(path.iterdir()):
        os.chown(path, uid, gid)


def _prepare_tree(names, root: Path, uid: int, gid: int) -> None:
    for name in names:
        current = root
        for part in Path(name).parts:
            current = current / part
            _ensure_directory(current, uid, gid)


def prepare_bindings(
    sources: dict[str, str],
    *,
    base: Path = BASE_DIR,
    uid: int | None = None,
    gid: int | None = None,
) -> list[str]:
    """Create persistent NAS subdirectories and build runtime container bind specs."""
    uid = _default_uid() if uid is None else uid
    gid = _default_gid() if gid is None else gid
    roots = {k: base / k for k in sources}

    for name in ("library", "saves", "cheats", "covers"):
        _ensure_directory(roots[name], uid, gid)

    _prepare_tree(
        (
            "Home/config",
            "Home/data/eden/nand/user/save",
            "Home/data/eden/nand/system/save",
            "Home/data/eden/load",
            "Home/Documents",
            "Home/steam-user",
            "Steam/steamapps/compatdata",
            "Steam/userdata",
            "PC",
            "Windows",
            "Galgame",
            "Wine",
            "Saves",
            "BIOS/pcsx2/bios",
            "BIOS/Switch/keys",
            "Emulators/Profiles/Switch",
            "Emulators/Profiles/Galgame",
        ),
        roots["library"],
        uid,
        gid,
    )
    _prepare_tree(
        (
            "RetroArch",
            "States",
            "Switch/user/save",
            "Switch/system/save",
            "Steam/userdata",
            "Steam/compatdata",
            "Wine",
            "Documents",
        ),
        roots["saves"],
        uid,
        gid,
    )
    for group in ("RetroArch", "States"):
        _prepare_tree(
            (f"{group}/{spec.name}" for spec in PLATFORMS if spec.retroarch_saves),
            roots["saves"],
            uid,
            gid,
        )
    _prepare_tree(("RetroArch", "Switch"), roots["cheats"], uid, gid)
    _prepare_tree((*SYSTEM_NAMES, "Steam", "Windows", "Galgame", "大厅生成"), roots["covers"], uid, gid)

    pairs: list[tuple[str, str, str, str]] = [
        ("library", "", "/library", "rw"),
        ("roms", "", "/rom-source", "ro"),
        ("covers", "", "/covers", "ro"),
        ("covers", "大厅生成", "/cover-cache", "rw"),
        ("cheats", "", "/cheats", "rw"),
        ("saves", "", "/player-saves", "rw"),
        ("library", "Home/config", "/home/retro/.config", "rw"),
        ("library", "Home/data", "/home/retro/.local/share", "rw"),
        ("library", "Home/steam-user", "/home/retro/.steam", "rw"),
        ("library", "Steam", "/home/retro/.local/share/Steam", "rw"),
        ("saves", "Documents", "/home/retro/Documents", "rw"),
        ("saves", "Wine", "/library/Wine", "rw"),
        ("saves", "Switch/user/save", "/home/retro/.local/share/eden/nand/user/save", "rw"),
        ("saves", "Switch/system/save", "/home/retro/.local/share/eden/nand/system/save", "rw"),
        ("cheats", "Switch", "/home/retro/.local/share/eden/load", "rw"),
    ]
    for field in ("userdata", "compatdata"):
        sub = field if field == "userdata" else "steamapps/compatdata"
        for target in ("/library/Steam", "/home/retro/.local/share/Steam"):
            pairs.append(("saves", f"Steam/{field}", f"{target}/{sub}", "rw"))

    return [f"{Path(sources[k]) / rel}:{target}:{mode}" for k, rel, target, mode in pairs]


def configure_wolf(
    mounts: list[str],
    *,
    cfg_path: Path = CONFIG_PATH,
    template_dir: Path = TEMPLATE_DIR,
    image: str | None = None,
) -> None:
    """Create or surgically update Wolf's config.toml without clobbering paired clients."""
    target_image = image or _default_runtime_image()
    template = (template_dir / "profile.toml").read_text(encoding="utf-8")
    if Path("/dev/udmabuf").is_char_device():
        template = template.replace(
            'devices = ["/dev/uinput:/dev/uinput:mrw"]',
            'devices = ["/dev/uinput:/dev/uinput:mrw", "/dev/udmabuf:/dev/udmabuf:rw"]',
        ).replace('/dev/dri/*"', '/dev/dri/* /dev/udmabuf"')

    if not cfg_path.exists():
        gstreamer = (template_dir / "gstreamer.toml").read_text(encoding="utf-8")
        raw = f'uuid = "{uuid.uuid4()}"\n{template}\n{gstreamer}'
        raw = raw.replace("@RUNTIME_IMAGE@", target_image)
        raw = raw.replace("@MOUNTS@", json.dumps(mounts, ensure_ascii=False))
    else:
        raw = cfg_path.read_text(encoding="utf-8")

        def find_runner(text: str) -> dict:
            parsed = tomllib.loads(text)
            return next(
                app["runner"]
                for profile in parsed["profiles"]
                for app in profile["apps"]
                if app.get("runner", {}).get("name") in ("MoonDock", "FansGameHall")
            )

        runner = find_runner(raw)
        if runner.get("image") == "fnos-fans/runtime:1.0":
            raise RuntimeError("Use a new 1.1 project or migrate the 1.0 profile first.")

        need_mounts = runner["mounts"] != mounts
        need_image = runner.get("image") != target_image
        if not need_mounts and not need_image:
            return

        lines = raw.splitlines(keepends=True)
        if need_mounts:
            replaced = False
            for i, line in enumerate(lines):
                if line.lstrip().split("=", 1)[0].strip() != "mounts":
                    continue
                for j in range(i + 1, len(lines) + 1):
                    try:
                        old = tomllib.loads("".join(lines[i:j]))["mounts"]
                    except tomllib.TOMLDecodeError:
                        continue
                    if old == runner["mounts"]:
                        lines[i:j] = ["mounts = " + json.dumps(mounts, ensure_ascii=False) + "\n"]
                        replaced = True
                    break
                if replaced:
                    break

        if need_image:
            old_img = runner.get("image")
            for i, line in enumerate(lines):
                if line.lstrip().split("=", 1)[0].strip() != "image":
                    continue
                try:
                    if tomllib.loads(line).get("image") == old_img:
                        lines[i] = f"image = {json.dumps(target_image, ensure_ascii=False)}\n"
                        break
                except tomllib.TOMLDecodeError:
                    continue

        raw = "".join(lines)
        updated = find_runner(raw)
        if updated["mounts"] != mounts or updated.get("image") != target_image:
            raise RuntimeError("Could not update the fan runner config without changing the rest of the profile")

    tomllib.loads(raw)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cfg_path.parent, mode="w", encoding="utf-8", delete=False) as tmp:
        tmp.write(raw)
        tmp_name = tmp.name
    os.replace(tmp_name, cfg_path)


def run_wolf_server(extra_args: list[str] | None = None) -> None:
    """Acquire init lock, prepare mounts/config, and exec Wolf's entrypoint."""
    with open("/etc/wolf/.moondock-init.lock", "a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if CONFIG_PATH.parent.is_symlink():
            raise RuntimeError("Expected a private Wolf config folder")
        CONFIG_PATH.parent.chmod(0o700)
        configure_wolf(prepare_bindings(resolve_mount_sources()))
    if os.environ.get("MOONDOCK_INIT_ONLY") != "1" and os.environ.get("FAN_INIT_ONLY") != "1":
        os.execv("/bin/sh", ["/bin/sh", str(ENTRYPOINT_SCRIPT), *(extra_args or [])])
