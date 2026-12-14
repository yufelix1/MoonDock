"""Unit tests for moondock.runners.formats (Wii GCZ & 3DS NCCH validation)."""
from __future__ import annotations

from pathlib import Path
import struct
import tempfile
import unittest
import zlib

from moondock.runners.formats import prepare_3ds, prepare_gcz


def _write_gcz(path: Path, blocks: list[bytes], *, truncate_last: bool = False) -> None:
    block_size = len(blocks[0])
    total_size = block_size * len(blocks)
    compressed: list[bytes] = []
    offsets: list[int] = []
    checksums: list[int] = []
    cursor = 0
    for block in blocks:
        blob = zlib.compress(block)
        offsets.append(cursor)
        checksums.append(zlib.adler32(blob))
        compressed.append(blob)
        cursor += len(blob)

    header = struct.pack("<IIQQII", 0xB10BC001, 0, cursor, total_size, block_size, len(blocks))
    table = struct.pack(f"<{len(blocks)}Q", *offsets) + struct.pack(f"<{len(blocks)}I", *checksums)
    payload = b"".join(compressed[:-1]) if truncate_last else b"".join(compressed)
    path.write_bytes(header + table + payload)


class FormatsTests(unittest.TestCase):
    def test_gcz_decompress_and_tail_padding_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            gcz_path = root / "sample.gcz"
            out_dir = root / "out"
            b0 = b"WII!" + b"\x01" * 508
            b1 = b"\x00" * 512
            b2 = b"\x00" * 512
            _write_gcz(gcz_path, [b0, b1, b2], truncate_last=True)

            iso = prepare_gcz(gcz_path, out_dir, "testgame")
            self.assertIsNotNone(iso)
            assert iso is not None
            self.assertEqual(iso.read_bytes(), b0 + b1 + b2)

            # Second call should hit cache cleanly
            self.assertEqual(prepare_gcz(gcz_path, out_dir, "testgame"), iso)

    def test_3ds_rejects_invalid_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "broken.3ds"
            bad.write_bytes(b"NOT_A_3DS_ROM" * 100)
            with self.assertRaises(ValueError):
                prepare_3ds(bad, Path(tmp) / "out")


if __name__ == "__main__":
    unittest.main()
