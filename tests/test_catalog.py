"""Unit tests for moondock.catalog (discovery, PC/Galgame/Steam, and ROM scanning)."""
from __future__ import annotations

import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock

from moondock.catalog.discovery import display_title, is_switch_addon
from moondock.catalog.pc import scan_pc_catalog
from moondock.catalog.roms import playlist_members, refresh_rom_library
from moondock.config import MoonDockPaths


def _fake_cover(cache_dir: Path, key: str, source, title: str, system: str, *, quality: int = 90) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = cache_dir / f"{key}.jpg"
    out.write_bytes(b"JPEG")
    return out


def _make_nsp(path: Path, cnmt_type: str) -> None:
    xml = f"<ContentMeta><Type>{cnmt_type}</Type></ContentMeta>".encode()
    name = b"main.cnmt.xml\0"
    header = struct.pack("<4sIII", b"PFS0", 1, len(name), 0)
    entry = struct.pack("<QQI", 0, len(xml), 0) + b"\0\0\0\0"
    path.write_bytes(header + entry + name + xml)


class CatalogTests(unittest.TestCase):
    def test_display_title_cleanup(self):
        self.assertEqual(display_title("改-A 魂斗罗[简中](修改版)"), "魂斗罗")
        self.assertEqual(display_title("B 火焰纹章 汉化版 v1.2"), "火焰纹章")
        self.assertEqual(display_title("Chrono Trigger"), "Chrono Trigger")

    def test_switch_addon_nsp_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_game = root / "game.nsp"
            patch_pkg = root / "update.nsp"
            dlc_pkg = root / "dlc.nsp"
            _make_nsp(base_game, "Application")
            _make_nsp(patch_pkg, "Patch")
            _make_nsp(dlc_pkg, "AddOnContent")

            self.assertFalse(is_switch_addon(base_game))
            self.assertTrue(is_switch_addon(patch_pkg))
            self.assertTrue(is_switch_addon(dlc_pkg))

    def test_pc_and_galgame_catalog_generation_and_pruning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = MoonDockPaths(
                library=root / "library",
                roms=root / "roms",
                covers=root / "covers",
                cover_cache=root / "cover-cache",
                saves=root / "saves",
                cheats=root / "cheats",
                home=root / "home",
            )
            # Galgame entry with helper exe + gal.json
            gal = paths.galgame / "WA2"
            gal.mkdir(parents=True)
            (gal / "unins000.exe").write_bytes(b"")
            (gal / "WA2.exe").write_bytes(b"")
            (gal / "gal.json").write_text(
                json.dumps({"title": "白色相簿2", "description": "经典视觉小说"}),
                encoding="utf-8",
            )

            # Stale marker that should be pruned
            stale_dir = paths.pc_generated / "galgame"
            stale_dir.mkdir(parents=True)
            stale = stale_dir / "gal-obsolete.gal"
            stale.write_text("/library/Galgame/Old/old.exe\n", encoding="utf-8")

            # Steam installed game + Proton tool (should be filtered)
            steamapps = paths.steam / "steamapps"
            steamapps.mkdir(parents=True)
            (steamapps / "appmanifest_12345.acf").write_text(
                '"AppState"\n{\n  "appid" "12345"\n  "name" "Steins;Gate"\n  "StateFlags" "4"\n}\n',
                encoding="utf-8",
            )
            (steamapps / "appmanifest_99999.acf").write_text(
                '"AppState"\n{\n  "appid" "99999"\n  "name" "Proton Experimental"\n  "StateFlags" "4"\n}\n',
                encoding="utf-8",
            )

            with mock.patch("moondock.catalog.pc.ensure_cached_cover", side_effect=_fake_cover):
                scan_pc_catalog(paths)

            self.assertFalse(stale.exists())
            gal_meta = (paths.pc_generated / "galgame/metadata.pegasus.txt").read_text(encoding="utf-8")
            self.assertIn("collection: Galgame", gal_meta)
            self.assertIn("launch: moondock play-galgame", gal_meta)
            self.assertIn("game: 白色相簿2", gal_meta)
            self.assertIn("description: 经典视觉小说", gal_meta)

            steam_meta = (paths.pc_generated / "steam/metadata.pegasus.txt").read_text(encoding="utf-8")
            self.assertIn("game: Steins;Gate", steam_meta)
            self.assertNotIn("Proton Experimental", steam_meta)

    def test_rom_library_m3u_dedup_nds_ps1_and_stale_pruning(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = MoonDockPaths(
                library=root / "library",
                roms=root / "roms",
                covers=root / "covers",
                cover_cache=root / "cover-cache",
                saves=root / "saves",
                cheats=root / "cheats",
                home=root / "home",
            )
            ps1 = paths.roms / "PS1"
            ps1.mkdir(parents=True)
            (ps1 / "Kanon (Disc 1).chd").write_bytes(b"")
            (ps1 / "Kanon (Disc 2).chd").write_bytes(b"")
            (ps1 / "Kanon.m3u").write_text("Kanon (Disc 1).chd\nKanon (Disc 2).chd\n", encoding="utf-8")

            nds = paths.roms / "NDS"
            nds.mkdir(parents=True)
            (nds / "Ghost Trick [汉化].nds").write_bytes(b"")

            sw = paths.roms / "Switch"
            sw.mkdir(parents=True)
            _make_nsp(sw / "Clannad.nsp", "Application")
            _make_nsp(sw / "Clannad_patch.nsp", "Patch")

            stale_rom = paths.library / "ROMs/NDS/entry/stale.rom"
            stale_rom.parent.mkdir(parents=True)
            stale_rom.write_text("/rom-source/NDS/removed.nds\n", encoding="utf-8")

            self.assertEqual(len(playlist_members(ps1)), 2)
            with mock.patch("moondock.catalog.roms.ensure_cached_cover", side_effect=_fake_cover):
                game_dirs = refresh_rom_library(paths)

            self.assertFalse(stale_rom.exists())
            ps1_meta = (paths.library / "ROMs/PS1/metadata.pegasus.txt").read_text(encoding="utf-8")
            self.assertEqual(ps1_meta.count("game: "), 1)
            self.assertIn("game: Kanon", ps1_meta)

            nds_meta = (paths.library / "ROMs/NDS/metadata.pegasus.txt").read_text(encoding="utf-8")
            self.assertIn("game: Ghost Trick", nds_meta)

            sw_meta = (paths.library / "ROMs/Switch/metadata.pegasus.txt").read_text(encoding="utf-8")
            self.assertEqual(sw_meta.count("game: "), 1)
            self.assertIn("game: Clannad", sw_meta)

            dirs_text = game_dirs.read_text(encoding="utf-8")
            self.assertIn("PC/generated/galgame", dirs_text)
            self.assertIn("ROMs/NDS", dirs_text)
            self.assertIn("ROMs/PS1", dirs_text)


if __name__ == "__main__":
    unittest.main()
