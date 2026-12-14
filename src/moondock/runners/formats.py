"""Console image preprocessors: 3DS CIA/NCSD/NCCH extraction and Wii GCZ decompression."""
from __future__ import annotations

import hashlib
import json
import os
import struct
import tempfile
import zlib
from pathlib import Path


def prepare_3ds(path: Path, dest: Path) -> Path | None:
    """Extract and verify a decrypted 3DS primary CXI partition without modifying the source ROM."""
    with path.open("rb") as stream:
        def read_at(offset: int, size: int) -> bytes:
            stream.seek(offset)
            return stream.read(size)

        def align64(n: int) -> int:
            return (n + 63) & ~63

        head = read_at(0, 0x2020)
        expected: bytes | None = None
        if path.suffix.lower() == ".cia":
            hs, _, _, cert, ticket, tmd_size, _, _ = struct.unpack_from("<IHHIIIIQ", head)
            tmd_start = align64(align64(align64(hs) + cert) + ticket)
            data_start = align64(tmd_start + tmd_size)
            tmd = read_at(tmd_start, tmd_size)
            sig = int.from_bytes(tmd[:4], "big")
            sig_size = {
                0x10000: 0x240,
                0x10003: 0x240,
                0x10001: 0x140,
                0x10004: 0x140,
                0x10002: 0x80,
                0x10005: 0x80,
            }[sig]
            rec = tmd[sig_size + 0x9C4 : sig_size + 0x9C4 + 48]
            _, index, kind, length = struct.unpack_from(">IHHQ", rec)
            if index != 0 or not (head[0x20] & 128):
                raise ValueError(f"Missing primary application in {path}")
            if kind & 1:
                return None
            expected = rec[16:48]
        elif head[256:260] == b"NCSD":
            sector, count = struct.unpack_from("<II", head, 0x120)
            data_start, length = sector * 512, count * 512
        else:
            data_start, length = 0, path.stat().st_size

        ncch = read_at(data_start, 512)
        if ncch[256:260] != b"NCCH" or data_start + length > path.stat().st_size:
            raise ValueError(f"Invalid NCCH partition in {path}")
        if (
            not (ncch[0x18F] & 4)
            or hashlib.sha256(read_at(data_start + 512, 1024)).digest() != ncch[0x160:0x180]
        ):
            return None

        title_id = int.from_bytes(ncch[0x118:0x120], "little")
        dest.mkdir(parents=True, exist_ok=True)
        out = dest / f"{title_id:016x}.cxi"

        if expected and out.is_file() and out.stat().st_size == length:
            with out.open("rb") as cached:
                if hashlib.file_digest(cached, "sha256").digest() == expected:
                    return out

        stream.seek(data_start)
        with tempfile.NamedTemporaryFile(dir=dest, delete=False) as tmp:
            tmp_path = Path(tmp.name)
            try:
                digest = hashlib.sha256()
                remaining = length
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ValueError(f"Truncated partition in {path}")
                    tmp.write(chunk)
                    digest.update(chunk)
                    remaining -= len(chunk)
                if expected and digest.digest() != expected:
                    raise ValueError(f"CIA content hash mismatch in {path}")
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise

        tmp_path.chmod(0o644)
        os.replace(tmp_path, out)
        return out


def prepare_gcz(path: Path, directory: Path, game_id: str) -> Path | None:
    """Decompress a Wii/GC .gcz archive to a cached sparse ISO with Adler-32 verification."""
    with path.open("rb") as source:
        if source.read(4) != b"\x01\xc0\x0b\xb1":
            return None
        source.seek(0)
        _, _, packed, size, block_size, count = struct.unpack("<IIQQII", source.read(32))
        if not (
            512 <= block_size <= 2**22
            and 0 < count <= 4_000_000
            and (size + block_size - 1) // block_size == count
        ):
            raise ValueError(f"Invalid GCZ geometry: {path.name}")

        info = path.stat()
        signature = [info.st_size, info.st_mtime_ns, size]
        directory.mkdir(parents=True, exist_ok=True)
        iso = directory / f"{game_id}.iso"
        stamp = iso.with_suffix(".json")
        if iso.exists() and iso.stat().st_size == size and stamp.is_file():
            try:
                if json.loads(stamp.read_text(encoding="utf-8")).get("source") == signature:
                    return iso
            except (OSError, ValueError):
                pass

        offsets = struct.unpack(f"<{count}Q", source.read(8 * count))
        checksums = struct.unpack(f"<{count}I", source.read(4 * count))
        base = source.tell()
        mask = (1 << 63) - 1
        if (offsets[0] & mask) != 0:
            raise ValueError("Invalid first GCZ offset")

        previous: tuple[tuple[int, int, int], bytes, bool] | None = None
        repaired = 0
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
            tmp_path = Path(temp.name)
            try:
                for idx, point in enumerate(offsets):
                    start = point & mask
                    end = offsets[idx + 1] & mask if idx + 1 < count else packed
                    length = end - start
                    expected_pos = min(base + start, info.st_size)
                    if not (0 < length <= block_size + 128) or source.tell() != expected_pos:
                        raise ValueError(f"Invalid GCZ offset at block {idx}")

                    key = (length, checksums[idx], point >> 63)
                    data = source.read(length)
                    if len(data) != length:
                        if (
                            not previous
                            or previous[0] != key
                            or not previous[1].startswith(data)
                            or not previous[2]
                        ):
                            raise ValueError(f"Could not verify missing GCZ block {idx}")
                        data = previous[1]
                        repaired += 1

                    if zlib.adler32(data) != checksums[idx]:
                        raise ValueError(f"GCZ block {idx} failed checksum")

                    raw = data if (point >> 63) else zlib.decompress(data)
                    if len(raw) != block_size:
                        raise ValueError(f"GCZ block {idx} has wrong decompressed size")

                    constant = raw.count(raw[:1]) == len(raw)
                    previous = (key, data, constant and raw[0] in (0, 255))
                    take = min(block_size, size - idx * block_size)
                    if constant and raw[0] == 0:
                        temp.seek(take, 1)
                    else:
                        temp.write(raw[:take])
                temp.truncate(size)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise

        tmp_path.chmod(0o644)
        os.replace(tmp_path, iso)
        stamp.write_text(
            json.dumps({"source": signature, "verified_padding_blocks_restored": repaired}) + "\n",
            encoding="utf-8",
        )
        print(f"{game_id}: verified {count} GCZ blocks, restored {repaired} tail padding blocks")
        return iso
