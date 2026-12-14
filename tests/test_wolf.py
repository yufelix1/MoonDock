"""Unit tests for moondock.wolf.server and moondock.cli."""
from __future__ import annotations

from pathlib import Path
import tempfile
import tomllib
import unittest

from moondock.cli import build_parser
from moondock.config import SYSTEM_NAMES
from moondock.wolf.server import configure_wolf, prepare_bindings

REPO_ROOT = Path(__file__).resolve().parent.parent
WOLF_TEMPLATES = REPO_ROOT / "config/wolf"


class WolfAndCliTests(unittest.TestCase):
    def test_cli_parser_subcommands(self):
        parser = build_parser()
        args = parser.parse_args(["play-rom", "NDS", "/tmp/game.rom"])
        self.assertEqual((args.command, args.platform, args.marker), ("play-rom", "NDS", Path("/tmp/game.rom")))
        args2 = parser.parse_args(["scan", "--pc-only"])
        self.assertTrue(args2.pc_only)
        self.assertFalse(args2.roms_only)

    def test_prepare_bindings_creates_galgame_nds_ps1_trees(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "moondock"
            sources = {
                name: str(Path(tmp) / "host" / name)
                for name in ("library", "roms", "saves", "cheats", "covers")
            }
            for name in sources:
                (base / name).mkdir(parents=True)

            mounts = prepare_bindings(sources, base=base, uid=1000, gid=1001)
            self.assertIn("NDS", SYSTEM_NAMES)
            self.assertIn("PS1", SYSTEM_NAMES)
            self.assertTrue((base / "library/Galgame").is_dir())
            self.assertTrue((base / "library/Emulators/Profiles/Galgame").is_dir())
            self.assertTrue((base / "saves/RetroArch/NDS").is_dir())
            self.assertTrue((base / "saves/RetroArch/PS1").is_dir())
            self.assertTrue((base / "covers/Galgame").is_dir())
            self.assertTrue(any(m.endswith(":/rom-source:ro") for m in mounts))
            self.assertTrue(any(m.endswith(":/cover-cache:rw") for m in mounts))

    def test_configure_wolf_create_and_update_image_and_mounts(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "cfg/config.toml"
            mounts_v1 = ["/vol/lib:/library:rw"]
            configure_wolf(
                mounts_v1,
                cfg_path=cfg_path,
                template_dir=WOLF_TEMPLATES,
                image="yufelix1/moondock-runtime:latest",
            )
            data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
            runner = data["profiles"][0]["apps"][0]["runner"]
            self.assertEqual(runner["image"], "yufelix1/moondock-runtime:latest")
            self.assertEqual(runner["mounts"], mounts_v1)

            mounts_v2 = ["/vol/lib:/library:rw", "/vol/roms:/rom-source:ro"]
            configure_wolf(
                mounts_v2,
                cfg_path=cfg_path,
                template_dir=WOLF_TEMPLATES,
                image="yufelix1/moondock-runtime:1.2.0",
            )
            data2 = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
            runner2 = data2["profiles"][0]["apps"][0]["runner"]
            self.assertEqual(runner2["image"], "yufelix1/moondock-runtime:1.2.0")
            self.assertEqual(runner2["mounts"], mounts_v2)

            # Reject legacy 1.0 profile
            cfg_path.write_text(
                cfg_path.read_text(encoding="utf-8").replace("yufelix1/moondock-runtime:1.2.0", "fnos-fans/runtime:1.0"),
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                configure_wolf(mounts_v2, cfg_path=cfg_path, template_dir=WOLF_TEMPLATES)


if __name__ == "__main__":
    unittest.main()
