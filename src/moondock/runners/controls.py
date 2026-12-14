"""Unified gamepad return-to-hall shortcut monitor and Sway focus helper."""
from __future__ import annotations

import os
import signal
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

HOLD_SECONDS = 2.0
RELEASE_GRACE_SECONDS = 0.45
MAX_HOLD_SECONDS = 3.3


def sway(*args: str) -> bool:
    """Send a command to the active Sway IPC socket."""
    socket_path = os.environ.get("SWAYSOCK", "/tmp/sockets/sway.socket")
    try:
        result = subprocess.run(
            ["swaymsg", "-s", socket_path, *args],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def request_exit(
    proc: subprocess.Popen,
    retroarch: bool,
    on_exit: Callable[[subprocess.Popen], None] | None = None,
) -> int:
    """Gracefully terminate a running emulator or Wine session, escalating if stuck."""
    if on_exit is not None:
        try:
            on_exit(proc)
        except Exception:
            pass
    elif retroarch:
        proc.send_signal(signal.SIGINT)
    elif not sway(f"[pid={proc.pid}] kill"):
        proc.terminate()

    try:
        return proc.wait(timeout=12)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            return proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            return proc.wait()


def watch_game(
    proc: subprocess.Popen,
    *,
    retroarch: bool = False,
    on_exit: Callable[[subprocess.Popen], None] | None = None,
) -> int:
    """Wait for a game process while monitoring evdev gamepads for the return-to-hall chord."""
    try:
        from evdev import InputDevice, ecodes, list_devices
    except ImportError:
        try:
            return proc.wait()
        finally:
            sway('[class="^pegasus-frontend$"] focus')

    exit_chords = (
        {ecodes.BTN_START, ecodes.BTN_SELECT},
        {ecodes.BTN_THUMBR, ecodes.BTN_SELECT},
    )
    bumpers = {ecodes.BTN_TL, ecodes.BTN_TR}

    pads: dict[str, InputDevice] = {}
    holds: dict[str, tuple[set[int], float, float | None]] = {}
    next_scan = 0.0

    try:
        while proc.poll() is None:
            now = time.monotonic()
            if now >= next_scan:
                next_scan = now + 0.8
                for path in set(list_devices()) - pads.keys():
                    try:
                        pad = InputDevice(path)
                        keys = set(pad.capabilities().get(ecodes.EV_KEY, []))
                        if any(chord <= keys for chord in exit_chords):
                            pads[path] = pad
                        else:
                            pad.close()
                    except OSError:
                        continue

            for path, pad in list(pads.items()):
                try:
                    keys = set(pad.active_keys())
                except OSError:
                    pad.close()
                    del pads[path]
                    holds.pop(path, None)
                    continue

                if keys & bumpers:
                    holds.pop(path, None)
                    continue

                if path in holds:
                    chord, start, first_release = holds[path]
                    elapsed = now - start
                    if first_release is None and not chord <= keys:
                        if elapsed >= HOLD_SECONDS:
                            first_release = now
                            holds[path] = (chord, start, first_release)
                        else:
                            del holds[path]
                            continue
                    released = first_release is not None and (
                        not (chord & keys) or now - first_release >= RELEASE_GRACE_SECONDS
                    )
                    if released or elapsed >= MAX_HOLD_SECONDS:
                        print("MoonDock: return shortcut accepted, exiting game", flush=True)
                        return request_exit(proc, retroarch, on_exit=on_exit)
                else:
                    matched = next((chord for chord in exit_chords if chord <= keys), None)
                    if matched:
                        holds[path] = (matched, now, None)

            time.sleep(0.04)
        return proc.returncode if proc.returncode is not None else 0
    finally:
        for pad in pads.values():
            pad.close()
        sway('[class="^pegasus-frontend$"] focus')


def launch_retroarch(
    core: Path,
    rom: Path,
    configs: list[Path | str],
    env: dict[str, str],
    *,
    hotkeys_cfg: Path | None = None,
) -> int:
    """Spawn RetroArch fullscreen with appended configs and return-to-hall monitoring."""
    cfg_list = [str(c) for c in configs]
    if hotkeys_cfg and hotkeys_cfg.is_file():
        cfg_list.append(str(hotkeys_cfg))
    args = ["retroarch", "--fullscreen", "--appendconfig", "|".join(cfg_list), "-L", str(core), str(rom)]
    with subprocess.Popen(args, env=env) as proc:
        return watch_game(proc, retroarch=True)
