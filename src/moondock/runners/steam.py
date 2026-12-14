"""Steam game reaper tracker, Steam client window monitor, and Steam Input udev bridge."""
from __future__ import annotations

import base64
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

from moondock.config import MoonDockPaths


def launch_steam_game(marker: Path, *, paths: MoonDockPaths | None = None) -> int:
    """Launch a Steam AppID and wait until its tracked reaper process exits."""
    paths = paths or MoonDockPaths()
    appid = marker.stem
    if not appid.isascii() or not appid.isdecimal():
        print("Expected a numeric Steam AppID", file=sys.stderr)
        return 2

    app_marker = f"AppId={appid}".encode()
    uid = os.getuid()
    process_log = paths.steam / "logs/gameprocess_log.txt"
    tracked_re = re.compile(rb"\bAppID " + appid.encode() + rb" adding PID (\d+) as a tracked process\b")
    tracked_pids: set[int] = set()

    try:
        initial = process_log.stat()
        log_inode: int | None = initial.st_ino
        log_offset = initial.st_size
    except FileNotFoundError:
        log_inode, log_offset = None, 0

    def read_tracked_processes() -> None:
        nonlocal log_inode, log_offset
        try:
            with process_log.open("rb") as stream:
                st = os.fstat(stream.fileno())
                if st.st_ino != log_inode or st.st_size < log_offset:
                    log_inode, log_offset = st.st_ino, 0
                stream.seek(log_offset)
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    log_offset += len(line)
                    if match := tracked_re.search(line):
                        tracked_pids.add(int(match.group(1)))
        except FileNotFoundError:
            pass

    def game_running() -> bool:
        read_tracked_processes()
        for pid in tuple(tracked_pids):
            proc = Path("/proc") / str(pid)
            try:
                if proc.stat().st_uid != uid or (proc / "comm").read_bytes().strip() != b"reaper":
                    tracked_pids.discard(pid)
                    continue
                argv = (proc / "cmdline").read_bytes().split(b"\0")
                if b"SteamLaunch" in argv and app_marker in argv:
                    return True
            except (FileNotFoundError, PermissionError, ProcessLookupError):
                tracked_pids.discard(pid)
        return False

    subprocess.Popen(["steam", "-silent", "-applaunch", appid], start_new_session=True)
    deadline = time.monotonic() + 600
    while not game_running():
        if time.monotonic() >= deadline:
            print(
                "Steam did not start the game within 10 minutes. Check Steam login and launch dialogs.",
                file=sys.stderr,
            )
            return 1
        time.sleep(0.4)

    last_seen = time.monotonic()
    while time.monotonic() - last_seen < 5:
        if game_running():
            last_seen = time.monotonic()
        time.sleep(0.4)
    return 0


def _steam_window_ids() -> list[int]:
    result = subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, check=True)
    stack = [json.loads(result.stdout)]
    matches: list[int] = []
    while stack:
        node = stack.pop()
        stack.extend(node.get("nodes", []))
        stack.extend(node.get("floating_nodes", []))
        props = node.get("window_properties") or {}
        if props.get("class", "").lower() == "steam" and "steam" in (node.get("name") or "").lower():
            matches.append(node["id"])
    return matches


def launch_steam_client() -> int:
    """Open the Steam management window and wait until all Steam management windows close."""
    subprocess.Popen(["steam", "steam://open/games"], start_new_session=True)
    deadline = time.monotonic() + 180
    while not (windows := _steam_window_ids()):
        if time.monotonic() >= deadline:
            print("Steam has not opened a management window", file=sys.stderr)
            return 1
        time.sleep(0.5)

    subprocess.run(["swaymsg", f"[con_id={windows[0]}] focus"], check=False)
    missing_since: float | None = None
    while True:
        if _steam_window_ids():
            missing_since = None
        elif missing_since is None:
            missing_since = time.monotonic()
        elif time.monotonic() - missing_since > 4:
            return 0
        time.sleep(0.5)


def _iter_steam_virtual_devices():
    for entry in Path("/sys/class/input").iterdir():
        if not re.fullmatch(r"(event|js)[0-9]+", entry.name):
            continue
        try:
            ident = entry / "device/id"
            if (ident / "vendor").read_text().strip() != "28de":
                continue
            if (ident / "product").read_text().strip() != "11ff":
                continue
            location = entry.resolve(strict=True).relative_to("/sys")
            if not location.is_relative_to("devices/virtual/input"):
                continue
            major, minor = map(int, (entry / "dev").read_text().strip().split(":"))
        except (OSError, ValueError):
            continue
        if major == 13:
            yield Path("/dev/input") / entry.name, (major, minor, location)


def _announce_udev(action: str, node: Path, device: tuple[int, int, Path]) -> None:
    major, minor, location = device
    fields = {
        "ACTION": action,
        "DEVNAME": str(node),
        "DEVPATH": "/" + str(location),
        "SUBSYSTEM": "input",
        "MAJOR": str(major),
        "MINOR": str(minor),
        "ID_INPUT": "1",
        "ID_INPUT_JOYSTICK": "1",
        "ID_BUS": "usb",
        "ID_VENDOR_ID": "28de",
        "ID_MODEL_ID": "11ff",
        "SEQNUM": str(time.monotonic_ns()),
    }
    message = "\0".join(f"{k}={v}" for k, v in fields.items()) + "\0"
    subprocess.run(
        ["/usr/bin/fake-udev", "-m", base64.b64encode(message.encode()).decode()],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=2,
        check=False,
    )


def run_steam_input_bridge(gid: int) -> None:
    """Expose Valve Steam Input virtual pads (/dev/input/event*|js*) inside unprivileged containers."""
    created: dict[Path, tuple[tuple[int, int, Path], int]] = {}
    Path("/dev/input").mkdir(exist_ok=True)
    while True:
        devices = dict(_iter_steam_virtual_devices())
        for node, (device, inode) in list(created.items()):
            if devices.get(node) == device:
                continue
            try:
                if node.lstat().st_ino == inode:
                    node.unlink()
                    Path(f"/run/udev/data/c{device[0]}:{device[1]}").unlink(missing_ok=True)
                    _announce_udev("remove", node, device)
            except (OSError, subprocess.TimeoutExpired):
                pass
            del created[node]

        for node, device in devices.items():
            if node in created or node.exists() or node.is_symlink():
                continue
            try:
                os.mknod(node, stat.S_IFCHR | 0o660, os.makedev(device[0], device[1]))
                created[node] = (device, node.stat().st_ino)
                os.chown(node, 0, gid)
                node.chmod(0o660)
                Path(f"/run/udev/data/c{device[0]}:{device[1]}").write_text(
                    "E:ID_INPUT=1\nE:ID_INPUT_JOYSTICK=1\n"
                    "E:ID_BUS=usb\nE:ID_VENDOR_ID=28de\nE:ID_MODEL_ID=11ff\n",
                    encoding="utf-8",
                )
                _announce_udev("add", node, device)
                print(f"Steam Input: available to games at {node}", flush=True)
            except (OSError, subprocess.TimeoutExpired) as exc:
                print(f"Steam Input: {exc}", file=sys.stderr)
        time.sleep(0.15)
