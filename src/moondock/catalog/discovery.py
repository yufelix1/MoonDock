"""ROM display title normalization and Switch NSP update/DLC detection."""
from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path


def display_title(stem: str) -> str:
    """Strip common Chinese/scene ROM tags to produce a clean display title."""
    name = re.sub(r"^改[-－]\s*[A-Za-z]\s*", "", stem)
    name = re.sub(r"^([A-Z])\s+(?=[\u3400-\u9fff])", "", name)
    name = re.sub(r"[\[【][^\]】]+[\]】]", "", name)
    name = re.sub(r"[（(][^()（）]*(?:版|汉化|修改|hack|v\d)[^()（）]*[)）]", "", name, flags=re.I)
    name = re.split(
        r"\s*[-_ ]*(?:HACK|修改版|汉化版|中文版|简体中文|繁体中文|无限(?:血|命|人)|v\d+\.\d+)",
        name,
        maxsplit=1,
        flags=re.I,
    )[0]
    return name.strip(" .-_") or stem


def is_switch_addon(path: Path) -> bool:
    """Inspect a Switch NSP PFS0 container to detect pure Patch/AddOnContent/Delta packages."""
    if path.suffix.lower() != ".nsp":
        return False
    try:
        with path.open("rb") as stream:
            head = stream.read(16)
            if len(head) != 16 or head[:4] != b"PFS0":
                return False
            _, count, string_size, _ = struct.unpack("<4sIII", head)
            if count > 16384 or string_size > 4 * 1024 * 1024:
                return False
            table = stream.read(24 * count)
            names = stream.read(string_size)
            if len(table) != 24 * count or len(names) != string_size:
                return False
            base = stream.tell()
            kinds: list[str | None] = []
            for idx in range(count):
                offset, size, pos = struct.unpack_from("<QQI", table, 24 * idx)
                entry_name = names[pos:].split(b"\0", 1)[0]
                if size <= 1024 * 1024 and entry_name.endswith(b".cnmt.xml"):
                    stream.seek(base + offset)
                    try:
                        kinds.append(ET.fromstring(stream.read(size)).findtext("Type"))
                    except ET.ParseError:
                        return False
            return bool(kinds) and all(kind in {"Patch", "AddOnContent", "Delta"} for kind in kinds)
    except OSError:
        return False
