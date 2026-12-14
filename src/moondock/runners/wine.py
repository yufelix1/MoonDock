"""Unified Windows & Galgame Wine runner with locale, CJK font, DLL hook, and gamescope support."""
from __future__ import annotations

import hashlib
import json
import locale
import ntpath
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from moondock.config import MoonDockPaths
from moondock.runners.controls import watch_game

LOCALE_ALIASES: dict[str, str] = {
    "ja": "ja_JP.UTF-8",
    "jp": "ja_JP.UTF-8",
    "ja_jp": "ja_JP.UTF-8",
    "ja_jp.utf8": "ja_JP.UTF-8",
    "ja_jp.utf-8": "ja_JP.UTF-8",
    "zh": "zh_CN.UTF-8",
    "cn": "zh_CN.UTF-8",
    "chs": "zh_CN.UTF-8",
    "zh_cn": "zh_CN.UTF-8",
    "zh_cn.utf8": "zh_CN.UTF-8",
    "zh_cn.utf-8": "zh_CN.UTF-8",
    "tw": "zh_TW.UTF-8",
    "cht": "zh_TW.UTF-8",
    "zh_tw": "zh_TW.UTF-8",
    "zh_tw.utf8": "zh_TW.UTF-8",
    "zh_tw.utf-8": "zh_TW.UTF-8",
    "en": "en_US.UTF-8",
    "en_us": "en_US.UTF-8",
    "en_us.utf8": "en_US.UTF-8",
    "en_us.utf-8": "en_US.UTF-8",
    "c": "C.UTF-8",
    "c.utf8": "C.UTF-8",
    "c.utf-8": "C.UTF-8",
}

HOOK_DLLS = frozenset({
    "comctl32",
    "crypt32",
    "d3d8",
    "d3d9",
    "ddraw",
    "dinput",
    "dinput8",
    "dsound",
    "dwrite",
    "dxgi",
    "imm32",
    "msimg32",
    "ole32",
    "opengl32",
    "shlwapi",
    "usp10",
    "uxtheme",
    "version",
    "winhttp",
    "winmm",
    "ws2_32",
})

HELPER_EXE_RE = re.compile(
    r"^(?:unins\d*|uninstall|setup|install|config|configure|setting|settings|"
    r"crashreport.*|unitycrashhandler.*|ue4prereq.*|vc_redist.*|dxsetup|"
    r"update|updater|patcher|directx.*)$",
    re.I,
)

SANS_FONT_ALIASES = (
    "MS Gothic",
    "ＭＳ ゴシック",
    "MS PGothic",
    "ＭＳ Ｐゴシック",
    "MS UI Gothic",
    "Meiryo",
    "Meiryo UI",
    "Yu Gothic",
    "Yu Gothic UI",
    "SimHei",
    "黑体",
    "Microsoft YaHei",
    "微软雅黑",
    "Microsoft JhengHei",
    "微軟正黑體",
    "SimSun",
    "宋体",
    "NSimSun",
    "新宋体",
    "PMingLiU",
    "新細明體",
    "MingLiU",
    "細明體",
)

SERIF_FONT_ALIASES = (
    "MS Mincho",
    "ＭＳ 明朝",
    "MS PMincho",
    "ＭＳ Ｐ明朝",
    "Yu Mincho",
)

SYSTEM_LINK_BASES = (
    "Tahoma",
    "Segoe UI",
    "Arial",
    "Lucida Sans Unicode",
    "MS Shell Dlg",
    "MS Shell Dlg 2",
)


def _read_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("expected a JSON object")
        return data
    except (OSError, ValueError) as exc:
        print(f"Galgame profile {path}: {exc}", file=sys.stderr)
        return {}


def load_profile(folder: Path, *, is_galgame: bool = True, profile_dir: Path | None = None) -> dict:
    """Merge default profile, per-game external profile, and in-folder gal.json."""
    profile_dir = profile_dir or MoonDockPaths().galgame_profiles
    merged: dict = {}
    sources: list[Path] = []
    if is_galgame:
        sources.append(profile_dir / "默认.json")
    sources.append(profile_dir / f"{folder.name}.json")
    sources.append(folder / "gal.json")

    for source in sources:
        data = _read_json(source)
        if not data:
            continue
        for key, value in data.items():
            if key == "env" and isinstance(value, dict) and isinstance(merged.get("env"), dict):
                merged["env"] = {**merged["env"], **value}
            else:
                merged[key] = value
    return merged


def _resolve_relative_executable(folder: Path, rel_text: str) -> Path | None:
    cleaned = rel_text.strip().replace("\\", "/")
    if not cleaned:
        return None
    target = (folder / cleaned).resolve()
    if not target.is_relative_to(folder.resolve()) or not target.is_file():
        return None
    if target.suffix.lower() not in (".exe", ".bat", ".cmd"):
        return None
    return target


def find_executable(
    folder: Path,
    *,
    profile: dict | None = None,
    filter_helpers: bool = False,
) -> Path | None:
    """Resolve a game folder's launch executable safely within the folder."""
    if profile and isinstance(profile.get("exe"), str):
        target = _resolve_relative_executable(folder, profile["exe"])
        if target is None:
            print(f"Invalid executable in gal.json for {folder}", file=sys.stderr)
        return target

    selector = folder / "launch.txt"
    if selector.is_file():
        text = selector.read_text(encoding="utf-8-sig", errors="replace")
        target = _resolve_relative_executable(folder, text)
        if target is None:
            print(f"Invalid executable in {selector}", file=sys.stderr)
        return target

    candidates = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".exe")
    if not candidates:
        candidates = sorted(
            p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in (".bat", ".cmd")
        )
    if filter_helpers and len(candidates) > 1:
        narrowed = [p for p in candidates if not HELPER_EXE_RE.match(p.stem)]
        if len(narrowed) == 1:
            return narrowed[0]
    if len(candidates) != 1:
        print(f"Set the game's relative executable path in {selector} or gal.json", file=sys.stderr)
        return None
    return candidates[0]


def normalize_locale(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    return LOCALE_ALIASES.get(raw.lower(), raw)


def resolve_locale(requested: object, fallback: str = "C.UTF-8") -> str:
    """Pick the requested locale if installed in glibc; otherwise fall back safely."""
    candidates: list[str] = []
    norm = normalize_locale(requested)
    if norm:
        candidates.append(norm)
    for item in (fallback, "C.UTF-8"):
        if item not in candidates:
            candidates.append(item)

    previous = locale.setlocale(locale.LC_CTYPE)
    try:
        for idx, cand in enumerate(candidates):
            try:
                locale.setlocale(locale.LC_CTYPE, cand)
                if idx > 0 and norm:
                    print(f"Locale {norm} is not installed; falling back to {cand}", file=sys.stderr)
                return cand
            except locale.Error:
                continue
    finally:
        try:
            locale.setlocale(locale.LC_CTYPE, previous)
        except locale.Error:
            pass
    return fallback


def _parse_override_string(raw: str) -> dict[str, str]:
    items: dict[str, str] = {}
    for entry in raw.split(";"):
        entry = entry.strip()
        if not entry or "=" not in entry:
            continue
        names, mode = entry.split("=", 1)
        for name in names.split(","):
            stem = name.strip().lower().removesuffix(".dll")
            if stem:
                items[stem] = mode.strip()
    return items


def build_dll_overrides(
    exe_path: Path,
    game_folder: Path,
    profile: dict,
    *,
    auto_default: bool = True,
    existing: str = "",
) -> str:
    """Combine existing WINEDLLOVERRIDES, auto-detected hook DLLs, and profile overrides."""
    overrides = _parse_override_string(existing) if existing else {}

    if profile.get("auto_dll_overrides", auto_default):
        scan_dirs = [exe_path.parent]
        if game_folder.resolve() != exe_path.parent.resolve():
            scan_dirs.append(game_folder)
        for directory in scan_dirs:
            if not directory.is_dir():
                continue
            for entry in sorted(directory.iterdir()):
                if entry.is_file() and entry.suffix.lower() == ".dll":
                    stem = entry.stem.lower()
                    if stem in HOOK_DLLS and stem not in overrides:
                        overrides[stem] = "n,b"

    custom = profile.get("dll_overrides")
    if isinstance(custom, str):
        overrides.update(_parse_override_string(custom))
    elif isinstance(custom, list):
        for item in custom:
            if not isinstance(item, str) or not item.strip():
                continue
            if "=" in item:
                overrides.update(_parse_override_string(item))
            else:
                stem = item.strip().lower().removesuffix(".dll")
                if stem:
                    overrides[stem] = "n,b"
    elif isinstance(custom, dict):
        for name, mode in custom.items():
            if isinstance(name, str) and isinstance(mode, str):
                stem = name.strip().lower().removesuffix(".dll")
                if stem:
                    overrides[stem] = mode.strip()

    return ";".join(f"{name}={mode}" for name, mode in sorted(overrides.items()))


def _find_cjk_fonts(
    font_roots: tuple[Path, ...] = (Path("/usr/share/fonts"),),
) -> tuple[Path | None, Path | None]:
    sans: Path | None = None
    serif: Path | None = None
    for root in font_roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in (".ttc", ".otf", ".ttf"):
                continue
            lower = path.name.lower()
            if sans is None and "sanscjk" in lower:
                sans = path
            elif serif is None and "serifcjk" in lower:
                serif = path
    return sans, serif


def _reg_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def build_font_reg(locale_name: str, sans_file: Path | None, serif_file: Path | None = None) -> str:
    """Build a UTF-16 Windows Registry 5.00 file mapping JP/ZH fonts to Noto CJK."""
    lower = (locale_name or "").lower()
    region = "JP" if lower.startswith("ja") else ("TC" if lower.startswith("zh_tw") else "SC")
    sans_family = f"Noto Sans CJK {region}"
    serif_family = f"Noto Serif CJK {region}" if serif_file else sans_family

    lines = ["Windows Registry Editor Version 5.00", ""]
    for header in (
        "[HKEY_CURRENT_USER\\Software\\Wine\\Fonts\\Replacements]",
        "[HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows NT\\CurrentVersion\\FontSubstitutes]",
    ):
        lines.append(header)
        for alias in SANS_FONT_ALIASES:
            lines.append(f'"{_reg_escape(alias)}"="{_reg_escape(sans_family)}"')
        for alias in SERIF_FONT_ALIASES:
            lines.append(f'"{_reg_escape(alias)}"="{_reg_escape(serif_family)}"')
        lines.append("")

    if sans_file:
        lines.append(
            "[HKEY_LOCAL_MACHINE\\Software\\Microsoft\\Windows NT\\CurrentVersion\\FontLink\\SystemLink]"
        )
        entry = f"{sans_file.name},{sans_family}"
        hex_str = ",".join(f"{b:02x}" for b in (entry + "\0\0").encode("utf-16le"))
        for base in SYSTEM_LINK_BASES:
            lines.append(f'"{_reg_escape(base)}"=hex(7):{hex_str}')
        lines.append("")

    return "\r\n".join(lines)


def ensure_cjk_fonts(
    prefix: Path,
    env: dict[str, str],
    locale_name: str,
    *,
    font_roots: tuple[Path, ...] = (Path("/usr/share/fonts"),),
) -> None:
    """Link Noto CJK fonts into the Wine prefix and import registry substitutions once."""
    sans, serif = _find_cjk_fonts(font_roots)
    if not sans and not serif:
        return
    stamp_value = f"{(locale_name or '').split('.', 1)[0]}|{sans}|{serif}"
    stamp = prefix / ".moondock-gal-fonts-v1"
    if stamp.is_file() and (prefix / "user.reg").is_file():
        try:
            if stamp.read_text(encoding="utf-8") == stamp_value:
                return
        except OSError:
            pass

    fonts_dir = prefix / "drive_c/windows/Fonts"
    fonts_dir.mkdir(parents=True, exist_ok=True)
    for font_path in (sans, serif):
        if not font_path:
            continue
        link = fonts_dir / font_path.name
        if not link.exists() and not link.is_symlink():
            try:
                link.symlink_to(font_path)
            except OSError:
                shutil.copy2(font_path, link)

    if not (prefix / "user.reg").is_file():
        subprocess.run(["wineboot", "-u"], env=env, check=False)

    reg_text = build_font_reg(locale_name, sans, serif)
    with tempfile.NamedTemporaryFile(dir=prefix, suffix=".reg", delete=False) as tmp:
        tmp.write(reg_text.encode("utf-16"))
        reg_path = Path(tmp.name)
    try:
        result = subprocess.run(["wine", "regedit", "/S", str(reg_path)], env=env, check=False)
        if result.returncode == 0:
            stamp.write_text(stamp_value, encoding="utf-8")
    finally:
        reg_path.unlink(missing_ok=True)


def parse_resolution(spec: object, default: tuple[int, int] | None = (1280, 720)) -> tuple[int, int] | None:
    if spec is True:
        return default
    if isinstance(spec, str):
        match = re.fullmatch(r"\s*(\d{3,4})\s*[xX×]\s*(\d{3,4})\s*", spec)
        if match:
            return int(match[1]), int(match[2])
    if isinstance(spec, dict):
        w, h = spec.get("width"), spec.get("height")
        if isinstance(w, int) and isinstance(h, int) and w > 0 and h > 0:
            return w, h
    return None


def _wine_dos_alias(target: Path, env: dict[str, str]) -> str:
    win_path = subprocess.check_output(["winepath", "-w", str(target)], env=env, encoding="utf-8").strip()
    short_path = subprocess.check_output(["winepath", "-s", win_path], env=env, encoding="utf-8").strip()
    return ntpath.basename(short_path)


def build_command(
    exe_path: Path,
    profile: dict,
    env: dict[str, str],
    *,
    dos_alias_fn: Callable[[Path, dict[str, str]], str] = _wine_dos_alias,
    which_fn: Callable[[str], str | None] = shutil.which,
) -> list[str]:
    """Build the final command list (Wine + optional virtual desktop / gamescope)."""
    extra_args = [str(a) for a in profile.get("args", [])] if isinstance(profile.get("args"), list) else []

    if exe_path.suffix.lower() in (".bat", ".cmd"):
        alias = dos_alias_fn(exe_path, env)
        cmd = ["wine", "cmd.exe", "/d", "/c", alias, *extra_args]
    else:
        res = parse_resolution(profile.get("virtual_desktop")) if profile.get("virtual_desktop") else None
        if res:
            cmd = ["wine", "explorer", f"/desktop=Galgame,{res[0]}x{res[1]}", str(exe_path), *extra_args]
        else:
            cmd = ["wine", "start", "/wait", "/unix", str(exe_path), *extra_args]

    gs = profile.get("gamescope")
    if gs and which_fn("gamescope"):
        gs_cmd = ["gamescope", "-f"]
        res = parse_resolution(gs, default=None)
        if res:
            gs_cmd.extend(["-w", str(res[0]), "-h", str(res[1])])
        if isinstance(gs, dict):
            ow, oh = gs.get("output_width"), gs.get("output_height")
            if isinstance(ow, int) and isinstance(oh, int) and ow > 0 and oh > 0:
                gs_cmd.extend(["-W", str(ow), "-H", str(oh)])
            scaler = gs.get("scaler")
            if scaler in ("auto", "integer", "fit", "fill", "stretch"):
                gs_cmd.extend(["-S", scaler])
            if gs.get("fsr"):
                gs_cmd.extend(["-F", "fsr"])
        cmd = [*gs_cmd, "--", *cmd]

    return cmd


def resolve_prefix(
    exe_path: Path,
    game_folder: Path,
    profile: dict,
    *,
    is_galgame: bool = True,
    wine_root: Path | None = None,
) -> Path:
    wine_root = wine_root or MoonDockPaths().wine
    custom = profile.get("prefix")
    if isinstance(custom, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,64}", custom):
        return wine_root / custom
    if is_galgame:
        digest = hashlib.sha256(str(game_folder).encode()).hexdigest()[:16]
        return wine_root / f"gal-{digest}"
    digest = hashlib.sha256(str(exe_path.parent).encode()).hexdigest()[:16]
    return wine_root / digest


def launch_wine_game(
    exe_path: Path,
    game_folder: Path,
    *,
    is_galgame: bool = True,
    paths: MoonDockPaths | None = None,
) -> int:
    """Run a Windows or Galgame executable in an isolated Wine prefix with controller exit."""
    paths = paths or MoonDockPaths()
    profile = load_profile(game_folder, is_galgame=is_galgame, profile_dir=paths.galgame_profiles)
    prefix = resolve_prefix(exe_path, game_folder, profile, is_galgame=is_galgame, wine_root=paths.wine)
    prefix.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["WINEPREFIX"] = str(prefix)
    arch = profile.get("arch")
    if arch in ("win32", "win64"):
        env["WINEARCH"] = arch

    default_locale = "ja_JP.UTF-8" if is_galgame else "C.UTF-8"
    selected_locale = resolve_locale(profile.get("locale", default_locale), fallback="C.UTF-8")
    env["LANG"] = selected_locale
    env["LC_ALL"] = selected_locale

    overrides = build_dll_overrides(
        exe_path,
        game_folder,
        profile,
        auto_default=is_galgame,
        existing=env.get("WINEDLLOVERRIDES", ""),
    )
    if overrides:
        env["WINEDLLOVERRIDES"] = overrides

    extra_env = profile.get("env")
    if isinstance(extra_env, dict):
        for k, v in extra_env.items():
            if isinstance(k, str) and isinstance(v, (str, int, float)):
                env[k] = str(v)

    if profile.get("font_substitutes", is_galgame):
        ensure_cjk_fonts(prefix, env, selected_locale)

    cmd = build_command(exe_path, profile, env)

    exited_by_shortcut = False

    def stop_wineserver(proc: subprocess.Popen) -> None:
        nonlocal exited_by_shortcut
        exited_by_shortcut = True
        subprocess.run(["wineserver", "-k"], env=env, check=False, timeout=5)
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            subprocess.run(["wineserver", "-k9"], env=env, check=False, timeout=5)
            proc.terminate()

    with subprocess.Popen(cmd, cwd=exe_path.parent, env=env) as proc:
        rc = watch_game(proc, on_exit=stop_wineserver)

    if not exited_by_shortcut:
        subprocess.run(["wineserver", "-w"], env=env, check=False)
    return rc


def _launch_marker(marker: Path, *, root: Path, is_galgame: bool, paths: MoonDockPaths | None = None) -> int:
    resolved_root = root.resolve()
    try:
        target = Path(marker.read_text(encoding="utf-8").strip()).resolve(strict=True)
    except OSError as exc:
        print(f"Game file is missing; rescan the library: {exc}", file=sys.stderr)
        return 1
    if not target.is_relative_to(resolved_root) or not target.is_file():
        print(f"Target {target} is outside {resolved_root}", file=sys.stderr)
        return 2
    if target.suffix.lower() not in (".exe", ".bat", ".cmd"):
        print(f"Unsupported launch file: {target}", file=sys.stderr)
        return 2
    rel = target.relative_to(resolved_root)
    if is_galgame and len(rel.parts) < 2:
        print("Place each Galgame inside its own subfolder under /library/Galgame", file=sys.stderr)
        return 2
    game_folder = resolved_root / rel.parts[0] if len(rel.parts) >= 2 else target.parent
    return launch_wine_game(target, game_folder, is_galgame=is_galgame, paths=paths)


def launch_galgame_marker(marker: Path, *, paths: MoonDockPaths | None = None) -> int:
    paths = paths or MoonDockPaths()
    return _launch_marker(marker, root=paths.galgame, is_galgame=True, paths=paths)


def launch_windows_marker(marker: Path, *, paths: MoonDockPaths | None = None) -> int:
    paths = paths or MoonDockPaths()
    return _launch_marker(marker, root=paths.windows, is_galgame=False, paths=paths)
