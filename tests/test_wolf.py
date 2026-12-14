"""Unit tests for moondock.wolf.server and moondock.cli."""
from __future__ import annotations

import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from moondock.cli import build_parser
from moondock.config import SYSTEM_NAMES
from moondock.wolf.server import configure_wolf, container_lookup_candidates, prepare_bindings

REPO_ROOT = Path(__file__).resolve().parent.parent
WOLF_TEMPLATES = REPO_ROOT / "config/wolf"


class WolfAndCliTests(unittest.TestCase):
    def test_cli_parser_subcommands(self):
        parser = build_parser()
        args = parser.parse_args(["play-rom", "NDS", "/tmp/game.rom"])
        self.assertEqual(
            (args.command, args.platform, args.marker), ("play-rom", "NDS", Path("/tmp/game.rom"))
        )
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
                cfg_path.read_text(encoding="utf-8").replace(
                    "yufelix1/moondock-runtime:1.2.0", "fnos-fans/runtime:1.0"
                ),
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                configure_wolf(mounts_v2, cfg_path=cfg_path, template_dir=WOLF_TEMPLATES)

    def test_configure_wolf_syncs_template_but_keeps_paired_clients(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "cfg/config.toml"
            mounts = ["/vol/lib:/library:rw"]
            configure_wolf(mounts, cfg_path=cfg_path, template_dir=WOLF_TEMPLATES, image="img:1")
            raw = cfg_path.read_text(encoding="utf-8")
            raw = raw.replace(
                "paired_clients = []",
                'paired_clients = [{client_cert = """-----BEGIN CERTIFICATE-----\nMIIabc\n'
                '-----END CERTIFICATE-----\n""", app_state_folder = "42", settings = {run_uid = 1000}}]',
            )
            raw = raw.replace("ports = []", 'ports = []\nstale_option = "old"')
            raw = raw.replace(
                'id = "moonlight-profile-id"',
                'id = "moonlight-profile-id"\n'
                '[[profiles.apps]]\ntitle = "Desktop"\n[profiles.apps.runner]\ntype = "process"',
            )
            cfg_path.write_text(raw, encoding="utf-8")
            before = tomllib.loads(raw)

            configure_wolf(mounts, cfg_path=cfg_path, template_dir=WOLF_TEMPLATES, image="img:1")
            after = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(after["paired_clients"], before["paired_clients"])
            self.assertEqual(after["uuid"], before["uuid"])
            apps = after["profiles"][0]["apps"]
            self.assertEqual([app["title"] for app in apps], ["Desktop", "MoonDock"])
            self.assertNotIn("stale_option", apps[1]["runner"])
            self.assertTrue(cfg_path.with_name("config.toml.bak").is_file())

            mtime = cfg_path.stat().st_mtime_ns
            configure_wolf(mounts, cfg_path=cfg_path, template_dir=WOLF_TEMPLATES, image="img:1")
            self.assertEqual(cfg_path.stat().st_mtime_ns, mtime)

    def test_container_lookup_prefers_mountinfo_id_over_host_hostname(self):
        cid = "a" * 64
        with tempfile.TemporaryDirectory() as tmp:
            mountinfo = Path(tmp) / "mountinfo"
            mountinfo.write_text(
                "1 0 0:1 / / rw - overlay overlay rw\n"
                f"2 1 8:1 /var/lib/docker/containers/{cid}/hostname /etc/hostname rw - ext4 /dev/sda1 rw\n",
                encoding="utf-8",
            )
            with mock.patch("socket.gethostname", return_value="my-nas"), mock.patch.dict(
                "os.environ", {"MOONDOCK_CONTAINER_NAME": ""}
            ):
                self.assertEqual(container_lookup_candidates(mountinfo), [cid, "my-nas", "moondock-wolf"])
            self.assertEqual(container_lookup_candidates(Path(tmp) / "missing")[-1], "moondock-wolf")


if __name__ == "__main__":
    unittest.main()
