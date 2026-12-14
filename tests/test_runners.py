"""Unit tests for moondock.runners (wine/galgame, retroarch, switch, controls)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moondock.runners import controls, retroarch, switch, wine


class RunnersTests(unittest.TestCase):
    def test_profile_merging_and_executable_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            profiles = root / "profiles"
            profiles.mkdir()
            (profiles / "默认.json").write_text(
                json.dumps({"locale": "ja", "gamescope": "1280x720", "env": {"A": "1", "B": "2"}}),
                encoding="utf-8",
            )
            game = root / "WhiteAlbum2"
            game.mkdir()
            (game / "unins000.exe").write_bytes(b"")
            (game / "config.exe").write_bytes(b"")
            (game / "WA2.exe").write_bytes(b"")
            (game / "gal.json").write_text(
                json.dumps({"locale": "zh_CN", "env": {"B": "9", "C": "3"}}),
                encoding="utf-8",
            )

            prof = wine.load_profile(game, is_galgame=True, profile_dir=profiles)
            self.assertEqual(prof["locale"], "zh_CN")
            self.assertEqual(prof["gamescope"], "1280x720")
            self.assertEqual(prof["env"], {"A": "1", "B": "9", "C": "3"})

            self.assertEqual(wine.find_executable(game, profile=prof, filter_helpers=True), game / "WA2.exe")
            self.assertIsNone(wine.find_executable(game, profile={}, filter_helpers=False))

            outside = root / "evil.exe"
            outside.write_bytes(b"")
            self.assertIsNone(wine.find_executable(game, profile={"exe": "../evil.exe"}, filter_helpers=True))

    def test_dll_override_autodetect_and_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp) / "GameA"
            game.mkdir()
            exe = game / "Game.exe"
            exe.write_bytes(b"")
            (game / "version.dll").write_bytes(b"")
            (game / "WINMM.DLL").write_bytes(b"")
            (game / "kernel32.dll").write_bytes(b"")
            (game / "custom_engine.dll").write_bytes(b"")

            res = wine.build_dll_overrides(
                exe,
                game,
                {"dll_overrides": ["d3d9.dll", "ole32=n"]},
                auto_default=True,
                existing="dsound=b",
            )
            self.assertEqual(res, "d3d9=n,b;dsound=b;ole32=n;version=n,b;winmm=n,b")

            res_off = wine.build_dll_overrides(
                exe,
                game,
                {"auto_dll_overrides": False, "dll_overrides": {"d3d9": "n,b"}},
                auto_default=True,
            )
            self.assertEqual(res_off, "d3d9=n,b")

    def test_locale_normalization_and_fallback(self):
        self.assertEqual(wine.normalize_locale("ja"), "ja_JP.UTF-8")
        self.assertEqual(wine.normalize_locale("zh_CN"), "zh_CN.UTF-8")
        self.assertEqual(wine.normalize_locale("tw"), "zh_TW.UTF-8")
        resolved = wine.resolve_locale("xx_XX.UTF-8", fallback="C")
        self.assertIn(resolved, ("C", "C.UTF-8"))

    def test_font_registry_generation(self):
        reg = wine.build_font_reg(
            "ja_JP.UTF-8",
            Path("/usr/share/fonts/NotoSansCJK-VF.ttc"),
            Path("/usr/share/fonts/NotoSerifCJK-VF.ttc"),
        )
        self.assertTrue(reg.startswith("Windows Registry Editor Version 5.00\r\n"))
        self.assertIn('"ＭＳ ゴシック"="Noto Sans CJK JP"', reg)
        self.assertIn('"MS Mincho"="Noto Serif CJK JP"', reg)
        self.assertIn('"Tahoma"=hex(7):', reg)
        self.assertGreater(len(reg.encode("utf-16")), 100)

    def test_build_command_variants(self):
        exe = Path("/library/Galgame/Test/game.exe")
        bat = Path("/library/Galgame/Test/start.bat")

        self.assertEqual(
            wine.build_command(exe, {}, {}),
            ["wine", "start", "/wait", "/unix", str(exe)],
        )
        self.assertEqual(
            wine.build_command(exe, {"virtual_desktop": "800x600", "args": ["-fs"]}, {}),
            ["wine", "explorer", "/desktop=Galgame,800x600", str(exe), "-fs"],
        )
        self.assertEqual(
            wine.build_command(
                exe,
                {
                    "gamescope": {
                        "width": 1280,
                        "height": 720,
                        "output_width": 1920,
                        "output_height": 1080,
                        "scaler": "fit",
                    }
                },
                {},
                which_fn=lambda x: "/usr/bin/gamescope" if x == "gamescope" else None,
            ),
            [
                "gamescope", "-f", "-w", "1280", "-h", "720", "-W", "1920", "-H", "1080", "-S", "fit",
                "--", "wine", "start", "/wait", "/unix", str(exe),
            ],
        )
        self.assertEqual(
            wine.build_command(bat, {}, {}, dos_alias_fn=lambda p, e: "START~1.BAT"),
            ["wine", "cmd.exe", "/d", "/c", "START~1.BAT"],
        )

    def test_controls_on_exit_hook(self):
        called = []
        fake_proc = mock.MagicMock()
        fake_proc.wait.return_value = 0
        rc = controls.request_exit(fake_proc, False, on_exit=lambda p: called.append(p))
        self.assertEqual(rc, 0)
        self.assertEqual(called, [fake_proc])
        fake_proc.send_signal.assert_not_called()

    def test_retroarch_core_resolution_and_ps2_bios_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / "bundle"
            sys_cores = root / "sys"
            bios = root / "bios"
            bundle.mkdir()
            sys_cores.mkdir()
            bios.mkdir()
            (sys_cores / "desmume2015_libretro.so").write_bytes(b"")
            (sys_cores / "pcsx_rearmed_libretro.so").write_bytes(b"")
            (bundle / "play_libretro.so").write_bytes(b"")
            (bundle / "pcsx2_libretro.so").write_bytes(b"")

            self.assertEqual(
                retroarch.resolve_core("NDS", core_dirs=(bundle, sys_cores)),
                ("desmume2015", sys_cores / "desmume2015_libretro.so"),
            )
            self.assertEqual(
                retroarch.resolve_core("PS1", core_dirs=(bundle, sys_cores)),
                ("pcsx_rearmed", sys_cores / "pcsx_rearmed_libretro.so"),
            )
            self.assertEqual(
                retroarch.resolve_core("PS2", bios_dir=bios, core_dirs=(bundle, sys_cores)),
                ("play", bundle / "play_libretro.so"),
            )

            # Adding a valid 4MB PS2 BIOS containing ROMVER switches core to pcsx2
            (bios / "scph39001.bin").write_bytes(b"ROMVER" + b"\0" * (4 * 1024 * 1024 - 6))
            self.assertEqual(
                retroarch.resolve_core("PS2", bios_dir=bios, core_dirs=(bundle, sys_cores)),
                ("pcsx2", bundle / "pcsx2_libretro.so"),
            )

            # Dropping melonds upgrades NDS automatically
            (bundle / "melonds_libretro.so").write_bytes(b"")
            self.assertEqual(
                retroarch.resolve_core("NDS", core_dirs=(bundle, sys_cores)),
                ("melonds", bundle / "melonds_libretro.so"),
            )

    def test_switch_bindings_and_profile_loader(self):
        guid = "030000004c050000e60c000011010000"
        mapping = {"a": "b0", "b": "b1", "dpup": "h0.1", "leftx": "a0", "lefty": "a1"}
        result = dict(switch.build_eden_bindings(guid, mapping))
        self.assertEqual(result["player_0_button_a"], f"engine:sdl,port:0,guid:{guid},button:1")
        self.assertEqual(result["player_0_button_b"], f"engine:sdl,port:0,guid:{guid},button:0")
        self.assertEqual(result["player_0_button_dup"], f"engine:sdl,port:0,guid:{guid},hat:0,direction:up")
        self.assertIn("axis_x:0,axis_y:1", result["player_0_lstick"])

        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp)
            (pdir / "默认.json").write_text(
                json.dumps({"buttons": {"a": "b"}, "graphics": {"resolution": "2x", "aa": "fxaa"}}),
                encoding="utf-8",
            )
            buttons, graphics = switch.load_switch_profile(pdir, "AnyGame")
            self.assertEqual(buttons, {"a": "b"})
            self.assertEqual(graphics, {"resolution_setup": "6", "anti_aliasing": "1"})


if __name__ == "__main__":
    unittest.main()
