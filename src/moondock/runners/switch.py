"""Eden (Switch) launcher with SDL3 Moonlight gamepad binding and per-game overrides."""
from __future__ import annotations

import configparser
import ctypes as C
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from moondock.config import MoonDockPaths
from moondock.runners.controls import watch_game

BUTTON_NAMES = frozenset(
    "a b x y plus minus l r zl zr lstick rstick dup ddown dleft dright home".split()
)
GRAPHICS_VALUES = {
    "resolution": ("resolution_setup", {"1x": 3, "1.25x": 4, "1.5x": 5, "2x": 6, "3x": 7}),
    "aa": ("anti_aliasing", {"off": 0, "fxaa": 1, "smaa": 2}),
}


def detect_attached_gamepad() -> tuple[str, dict[str, str]] | None:
    """Query libSDL3 for the active Moonlight virtual gamepad GUID and control mapping."""
    try:
        sdl = C.CDLL("libSDL3.so.0")
    except OSError:
        return None

    sdl.SDL_SetHint.argtypes = [C.c_char_p, C.c_char_p]
    sdl.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
    sdl.SDL_Init.argtypes = [C.c_uint32]
    sdl.SDL_Init.restype = C.c_bool
    if not sdl.SDL_Init(0x2000):  # SDL_INIT_GAMEPAD
        return None

    sdl.SDL_GetGamepads.argtypes = [C.POINTER(C.c_int)]
    sdl.SDL_GetGamepads.restype = C.POINTER(C.c_uint32)
    count = C.c_int()
    ids = sdl.SDL_GetGamepads(C.byref(count))
    sdl.SDL_free.argtypes = [C.c_void_p]
    if not count.value:
        sdl.SDL_free(ids)
        sdl.SDL_Quit()
        return None

    first = ids[0]
    sdl.SDL_free(ids)
    sdl.SDL_OpenGamepad.argtypes = [C.c_uint32]
    sdl.SDL_OpenGamepad.restype = C.c_void_p
    pad = sdl.SDL_OpenGamepad(first)

    class Guid(C.Structure):
        _fields_ = [("data", C.c_ubyte * 16)]

    sdl.SDL_GetJoystickGUIDForID.argtypes = [C.c_uint32]
    sdl.SDL_GetJoystickGUIDForID.restype = Guid
    raw_guid = sdl.SDL_GetJoystickGUIDForID(first).data

    sdl.SDL_GetGamepadMapping.argtypes = [C.c_void_p]
    sdl.SDL_GetGamepadMapping.restype = C.c_void_p
    ptr = sdl.SDL_GetGamepadMapping(pad) if pad else None
    if not ptr:
        sdl.SDL_Quit()
        return None
    mapping = C.string_at(ptr).decode(errors="replace").split(",")
    sdl.SDL_free(ptr)

    sdl.SDL_GetJoystickNameForID.argtypes = [C.c_uint32]
    sdl.SDL_GetJoystickNameForID.restype = C.c_char_p
    name = sdl.SDL_GetJoystickNameForID(first)
    controls = dict(pair.split(":", 1) for pair in mapping[2:] if ":" in pair)
    if name == b"Wolf DualSense (virtual) pad":
        controls.update(
            a="b0",
            b="b1",
            x="b3",
            y="b2",
            leftstick="b11",
            rightstick="b12",
            rightx="a3",
            righty="a4",
            lefttrigger="b6",
            righttrigger="b7",
            guide="b10",
        )

    # Eden clears the controller-name CRC bytes before serializing SDL GUIDs.
    raw_guid[2:4] = (0, 0)
    guid = bytes(raw_guid).hex()
    sdl.SDL_Quit()
    return guid, controls


def build_eden_bindings(guid: str, mapping: dict[str, str]):
    """Convert an SDL gamepad mapping to Eden SDL INI key/value pairs."""
    base = f"engine:sdl,port:0,guid:{guid}"
    names = {
        "a": "b",
        "b": "a",
        "x": "y",
        "y": "x",
        "plus": "start",
        "minus": "back",
        "l": "leftshoulder",
        "r": "rightshoulder",
        "zl": "lefttrigger",
        "zr": "righttrigger",
        "lstick": "leftstick",
        "rstick": "rightstick",
        "dup": "dpup",
        "ddown": "dpdown",
        "dleft": "dpleft",
        "dright": "dpright",
        "home": "guide",
    }
    for eden_btn, sdl_name in names.items():
        binding = mapping.get(sdl_name, "")
        if m := re.fullmatch(r"b(\d+)", binding):
            fields = f",button:{m[1]}"
        elif m := re.fullmatch(r"h(\d+)\.([1248])", binding):
            direction = {"1": "up", "2": "right", "4": "down", "8": "left"}[m[2]]
            fields = f",hat:{m[1]},direction:{direction}"
        elif m := re.fullmatch(r"([+-]?)a(\d+)(~?)", binding):
            invert = "-" if m[1] == "-" or m[3] else "+"
            fields = f",axis:{m[2]},threshold:0.5,invert:{invert}"
        else:
            continue
        yield f"player_0_button_{eden_btn}", base + fields

    for key, stick in (("lstick", "left"), ("rstick", "right")):
        axes = [re.fullmatch(r"a(\d+)(~?)", mapping.get(stick + axis, "")) for axis in ("x", "y")]
        if all(axes):
            x_match, y_match = axes[0], axes[1]
            assert x_match and y_match
            inv_x = "-" if x_match[2] else "+"
            inv_y = "-" if y_match[2] else "+"
            yield (
                f"player_0_{key}",
                f"{base},axis_x:{x_match[1]},axis_y:{y_match[1]},"
                f"offset_x:0,offset_y:0,invert_x:{inv_x},invert_y:{inv_y}",
            )


def load_switch_profile(directory: Path, game: str) -> tuple[dict[str, str], dict[str, str]]:
    """Load global default and per-game Switch button/graphics overrides."""
    buttons: dict[str, str] = {}
    graphics: dict[str, str] = {}
    for file in (directory / "默认.json", directory / f"{game}.json"):
        if not file.is_file():
            continue
        try:
            data = json.loads(file.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            remap, video = data.get("buttons", {}), data.get("graphics", {})
            if not isinstance(remap, dict) or not isinstance(video, dict):
                raise ValueError("buttons and graphics must be objects")
            if any(
                k not in BUTTON_NAMES or not isinstance(v, str) or v not in BUTTON_NAMES
                for k, v in remap.items()
            ):
                raise ValueError("unknown button")
            selected = {}
            for key, value in video.items():
                opt_name, choices = GRAPHICS_VALUES[key]
                selected[opt_name] = str(choices[value])
            buttons.update(remap)
            graphics.update(selected)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            print(f"Eden profile {file.name}: {exc}", file=sys.stderr)
    return buttons, graphics


def _apply_graphics(ini: configparser.RawConfigParser, graphics: dict[str, str]) -> None:
    if graphics and not ini.has_section("Renderer"):
        ini.add_section("Renderer")
    for key, value in graphics.items():
        ini["Renderer"][key] = value
        ini["Renderer"][f"{key}\\default"] = "false"


def _zelda_qt_args(
    executable: Path,
    rom: Path,
    env: dict[str, str],
    config: Path,
    scoped: Path,
    controller_config: configparser.RawConfigParser,
    graphics: dict[str, str],
) -> list[str]:
    """Use Eden Qt frontend for Breath of the Wild (1.6.0 update stalls in Eden 0.2.1 SDL)."""
    qt = configparser.RawConfigParser(strict=False, delimiters=("=",))
    qt.optionxform = str  # type: ignore[assignment]
    qt.read(config / "qt-config.ini", encoding="utf-8-sig")
    _apply_graphics(qt, graphics)
    for section in ("Controls", "System", "UI"):
        if not qt.has_section(section):
            qt.add_section(section)
    for key, value in controller_config["Controls"].items():
        if key.startswith("player_0_"):
            qt["Controls"][key] = value
    for key in ("language_index", r"language_index\default"):
        if controller_config.has_option("System", key):
            qt["System"][key] = controller_config["System"][key]
    for key, value in (("confirmStop", "2"), ("calloutFlags", "65535")):
        qt["UI"][key] = value
        qt["UI"][f"{key}\\default"] = "false"
    with (scoped / "qt-config.ini").open("w", encoding="utf-8") as out:
        qt.write(out, space_around_delimiters=False)
    if (config / "custom").is_dir():
        (scoped / "custom").symlink_to(config / "custom", target_is_directory=True)
    env["XDG_CONFIG_HOME"] = str(scoped.parent)
    return [str(executable.with_name("eden")), "-f", "-g", str(rom)]


def launch_switch(
    executable: Path,
    rom: Path,
    env: dict[str, str],
    *,
    game_id: str | None = None,
    paths: MoonDockPaths | None = None,
) -> int:
    """Launch a Switch ROM via Eden with scoped controller/graphics config and exit monitoring."""
    paths = paths or MoonDockPaths()
    for key, value in {
        "SDL_JOYSTICK_HIDAPI": "0",
        "SDL_JOYSTICK_HIDAPI_PS5": "0",
        "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "1",
    }.items():
        os.environ[key] = env[key] = value

    device = detect_attached_gamepad()
    remap, graphics = load_switch_profile(paths.switch_profiles, game_id or rom.stem)
    is_tmnt = (
        any(token in rom.name.lower() for token in ("0100bb8017f24000", "shredder")) or "施莱德" in rom.name
    )

    config = Path(env.get("XDG_CONFIG_HOME", str(paths.home / ".config"))) / "eden"
    config.mkdir(parents=True, exist_ok=True)
    last_pad = config / "moondock-last-gamepad.json"
    if device:
        with tempfile.NamedTemporaryFile(dir=config, mode="w", encoding="utf-8", delete=False) as saved:
            json.dump(device, saved)
            tmp_saved = saved.name
        os.replace(tmp_saved, last_pad)
    elif last_pad.is_file():
        try:
            guid, mapping = json.loads(last_pad.read_text(encoding="utf-8"))
            if isinstance(guid, str) and re.fullmatch(r"[0-9a-f]{32}", guid) and isinstance(mapping, dict):
                device = (guid, mapping)
        except (OSError, ValueError, TypeError):
            pass

    with tempfile.TemporaryDirectory(prefix="moondock-eden-") as session:
        scoped = Path(session) / "eden"
        scoped.mkdir()
        ini = configparser.RawConfigParser(strict=False, delimiters=("=",))
        ini.optionxform = str  # type: ignore[assignment]
        ini.read(config / "sdl2-config.ini", encoding="utf-8-sig")
        _apply_graphics(ini, graphics)
        for section in ("Controls", "Core"):
            if not ini.has_section(section):
                ini.add_section(section)
        if is_tmnt:
            ini["Core"][r"memory_layout_mode\default"] = "false"
            ini["Core"]["memory_layout_mode"] = "0"
        if device:
            guid, mapping = device
            ini["Controls"]["player_0_connected"] = "true"
            ini["Controls"][r"player_0_connected\default"] = "false"
            original = dict(build_eden_bindings(guid, mapping))
            custom = dict(original)
            for dest, src in remap.items():
                source_key = f"player_0_button_{src}"
                if source_key in original:
                    custom[f"player_0_button_{dest}"] = original[source_key]
            for key, value in custom.items():
                ini["Controls"][f"{key}\\default"] = "false"
                ini["Controls"][key] = f'"{value}"'
        with (scoped / "sdl2-config.ini").open("w", encoding="utf-8") as out:
            ini.write(out, space_around_delimiters=False)

        botw_tokens = ("01007ef00011e000", "breath of the wild", "旷野之息", "荒野之息")
        if any(s in rom.name.lower() for s in botw_tokens):
            game_args = _zelda_qt_args(executable, rom, env, config, scoped, ini, graphics)
        else:
            game_args = [str(executable), f"--config={scoped / 'sdl2-config.ini'}", "-f", "-g", str(rom)]

        with subprocess.Popen(game_args, env=env) as proc:
            return watch_game(proc)
