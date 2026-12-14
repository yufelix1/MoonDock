"""Unit tests for moondock.setup (defaults seeding & emulator fetch policy)."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from moondock.config import MoonDockPaths
from moondock.setup.defaults import initialize_user_defaults, merge_ini_file
from moondock.setup.fetch import verify_digest


class SetupTests(unittest.TestCase):
    def test_merge_ini_preserves_existing_keys_and_updates_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            ini = Path(tmp) / "test.ini"
            ini.write_text("[System]\nkeep=1\nlanguage_index=0\n", encoding="utf-8")
            merge_ini_file(ini, {"System": {"language_index": "15"}, "UI": {"theme": "dark"}}, "=")
            text = ini.read_text(encoding="utf-8")
            self.assertIn("keep=1", text)
            self.assertIn("language_index=15", text)
            self.assertIn("[UI]\ntheme=dark", text)

    def test_initialize_user_defaults_creates_configs_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = MoonDockPaths(
                library=root / "library",
                emulators=root / "emulators",
                home=root / "home",
            )
            initialize_user_defaults(paths)

            retroarch_cfg = (paths.home / ".config/retroarch/retroarch.cfg").read_text()
            self.assertIn('user_language = "12"', retroarch_cfg)
            self.assertIn(
                'desmume_screens_layout = "left/right"',
                (paths.home / ".config/retroarch/config/DeSmuME 2015/DeSmuME 2015.opt").read_text(),
            )
            self.assertTrue((paths.home / ".local/share/eden/keys").is_symlink())
            self.assertTrue(paths.galgame.is_dir())
            self.assertTrue(paths.galgame_profiles.is_dir())

    def test_fetch_checksum_policy(self):
        with mock.patch.dict(os.environ, {"ALLOW_ROLLING_CORES": "1"}):
            with self.assertRaises(AssertionError):
                verify_digest("eden", "aaa", "bbb", rolling=False)
            verify_digest("snes9x", "aaa", "bbb", rolling=True)

        with mock.patch.dict(os.environ, {"ALLOW_ROLLING_CORES": "0"}):
            with self.assertRaises(AssertionError):
                verify_digest("snes9x", "aaa", "bbb", rolling=True)


if __name__ == "__main__":
    unittest.main()
