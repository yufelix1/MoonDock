"""Prepare persistent NAS directories and generate Wolf's config.toml before starting Wolf."""
from __future__ import annotations

import copy
import fcntl
import http.client
import json
import os
import re
import shutil
import socket
import tempfile
import tomllib
import urllib.parse
import uuid
from pathlib import Path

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


DEFAULT_CONTAINER_NAME = "moondock-wolf"
_CONTAINER_ID_RE = re.compile(r"/containers/([0-9a-f]{64})/(?:hostname|hosts|resolv\.conf)\b")


def container_lookup_candidates(mountinfo: Path = Path("/proc/self/mountinfo")) -> list[str]:
    """Names or ids that may identify this Wolf container in the Docker API, most reliable first.

    With `network_mode: host` the container's hostname is the host's, so the hostname alone
    cannot be trusted. Docker bind-mounts /etc/hostname from /var/lib/docker/containers/<id>/,
    which reveals the real container id in mountinfo.
    """
    candidates: list[str] = []
    try:
        match = _CONTAINER_ID_RE.search(mountinfo.read_text(encoding="utf-8", errors="replace"))
        if match:
            candidates.append(match[1])
    except OSError:
        pass
    candidates.append(socket.gethostname())
    candidates.append(os.environ.get("MOONDOCK_CONTAINER_NAME", "").strip() or DEFAULT_CONTAINER_NAME)
    return list(dict.fromkeys(c for c in candidates if c))


def _inspect_container(ref: str) -> dict | None:
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(8)
    sock.connect("/var/run/docker.sock")
    conn = http.client.HTTPConnection("localhost")
    conn.sock = sock
    try:
        conn.request("GET", "/containers/" + urllib.parse.quote(ref, safe="") + "/json")
        res = conn.getresponse()
        body = res.read()
        return json.loads(body) if res.status == 200 else None
    finally:
        conn.close()


def resolve_mount_sources(base: Path = BASE_DIR) -> dict[str, str]:
    """Query the local Docker daemon to resolve host bind paths for this Wolf container."""
    info = None
    tried = container_lookup_candidates()
    for ref in tried:
        info = _inspect_container(ref)
        if info and any(m.get("Destination") == str(base / "library") for m in info.get("Mounts", [])):
            break
        info = None
    if info is None:
        raise RuntimeError(f"Cannot resolve this Wolf container's Docker mounts (tried: {', '.join(tried)})")
    mounts = {m["Destination"]: m for m in info["Mounts"]}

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


_BARE_KEY_RE = re.compile(r"[A-Za-z0-9_-]+")
LEGACY_RUNNER_NAMES = ("MoonDock", "FansGameHall")


def _toml_key(key: str) -> str:
    return key if _BARE_KEY_RE.fullmatch(key) else _toml_value(key)


def _toml_value(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{_toml_key(k)} = {_toml_value(v)}" for k, v in value.items()) + "}"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(f"Cannot write {type(value).__name__} to TOML")


def _is_table_array(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)


def toml_dumps(table: dict, prefix: tuple[str, ...] = ()) -> str:
    """Serialize parsed TOML data back to TOML text (round-trips through tomllib)."""
    lines: list[str] = []
    for key, value in table.items():
        if not isinstance(value, dict) and not _is_table_array(value):
            lines.append(f"{_toml_key(key)} = {_toml_value(value)}")
    for key, value in table.items():
        path = (*prefix, key)
        header = ".".join(_toml_key(part) for part in path)
        if isinstance(value, dict):
            lines.extend(["", f"[{header}]", toml_dumps(value, path).strip("\n")])
        elif _is_table_array(value):
            for item in value:
                lines.extend(["", f"[[{header}]]", toml_dumps(item, path).strip("\n")])
    return "\n".join(line for line in lines) + "\n"


def _find_moondock_app(doc: dict) -> tuple[int, int]:
    for p_idx, profile in enumerate(doc.get("profiles", [])):
        for a_idx, app in enumerate(profile.get("apps", [])):
            if app.get("runner", {}).get("name") in LEGACY_RUNNER_NAMES:
                return p_idx, a_idx
    raise RuntimeError("Wolf config.toml has no MoonDock app; move it aside to regenerate it")


def configure_wolf(
    mounts: list[str],
    *,
    cfg_path: Path = CONFIG_PATH,
    template_dir: Path = TEMPLATE_DIR,
    image: str | None = None,
) -> None:
    """Create Wolf's config.toml, or bring the MoonDock app and encoder settings in an existing
    one up to date with the shipped templates while keeping paired clients and other apps.

    Set MOONDOCK_SYNC_GSTREAMER=0 to keep a hand-edited [gstreamer] section.
    """
    target_image = image or _default_runtime_image()
    template = (template_dir / "profile.toml").read_text(encoding="utf-8")
    if Path("/dev/udmabuf").is_char_device():
        template = template.replace(
            'devices = ["/dev/uinput:/dev/uinput:mrw"]',
            'devices = ["/dev/uinput:/dev/uinput:mrw", "/dev/udmabuf:/dev/udmabuf:rw"]',
        ).replace('/dev/dri/*"', '/dev/dri/* /dev/udmabuf"')
    template = template.replace("@RUNTIME_IMAGE@", target_image)
    template = template.replace("@MOUNTS@", json.dumps(mounts, ensure_ascii=False))
    gstreamer = (template_dir / "gstreamer.toml").read_text(encoding="utf-8")

    if not cfg_path.exists():
        raw = f'uuid = "{uuid.uuid4()}"\n{template}\n{gstreamer}'
    else:
        current = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        p_idx, a_idx = _find_moondock_app(current)
        if current["profiles"][p_idx]["apps"][a_idx]["runner"].get("image") == "fnos-fans/runtime:1.0":
            raise RuntimeError("Use a new 1.1 project or migrate the 1.0 profile first.")

        template_doc = tomllib.loads(template)
        desired = copy.deepcopy(current)
        desired["profiles"][p_idx]["apps"][a_idx] = template_doc["profiles"][0]["apps"][0]
        sync_gstreamer = os.environ.get("MOONDOCK_SYNC_GSTREAMER", "1") != "0"
        if sync_gstreamer:
            desired["gstreamer"] = tomllib.loads(gstreamer)["gstreamer"]
        if desired == current:
            return

        if sync_gstreamer:
            body = {k: v for k, v in desired.items() if k != "gstreamer"}
            raw = toml_dumps(body) + "\n" + gstreamer
        else:
            raw = toml_dumps(desired)
        if tomllib.loads(raw) != desired:
            raise RuntimeError("Could not rewrite Wolf config.toml safely; leaving it unchanged")
        shutil.copy2(cfg_path, cfg_path.with_name(cfg_path.name + ".bak"))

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
