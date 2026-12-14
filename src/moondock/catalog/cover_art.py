"""Uniform 2:3 (420x630) Pegasus cover art generator and disk cache."""
from __future__ import annotations

from functools import lru_cache
import json
import os
from pathlib import Path
import sys

from moondock.config import atomic_write_text

COVER_SIZE = (420, 630)


@lru_cache(maxsize=1)
def _cjk_font_path() -> Path | None:
    font_root = Path("/usr/share/fonts")
    if not font_root.is_dir():
        return None
    for path in font_root.rglob("*"):
        if path.is_file() and "SansCJK" in path.name and path.suffix.lower() in (".ttc", ".otf", ".ttf"):
            return path
    return None


def _load_font(size: int):
    from PIL import ImageFont

    font_path = _cjk_font_path()
    try:
        return ImageFont.truetype(str(font_path or "DejaVuSans.ttf"), size)
    except OSError:
        return ImageFont.load_default()


def make_cover(src: Path | None, title: str, system: str):
    """Compose a 420x630 vertical poster from an arbitrary image or a system placeholder."""
    from PIL import Image, ImageDraw, ImageFilter, ImageOps

    if src is None:
        rgba = Image.new("RGBA", (420, 230), "#23435a")
        draw = ImageDraw.Draw(rgba)
        draw.text((210, 115), system, font=_load_font(46), fill="white", anchor="mm")
    else:
        with Image.open(src) as im:
            rgba = ImageOps.exif_transpose(im).convert("RGBA")

    cover = Image.new("RGB", rgba.size, (32, 35, 42))
    cover.paste(rgba, mask=rgba.getchannel("A"))

    bg = ImageOps.fit(cover, COVER_SIZE).filter(ImageFilter.GaussianBlur(24))
    bg = Image.blend(bg, Image.new("RGB", COVER_SIZE, (15, 21, 31)), 0.61)

    aspect = cover.width / cover.height
    show_label = aspect > 0.89
    limit = (394, 380) if show_label else COVER_SIZE
    fg = ImageOps.contain(cover, limit, Image.Resampling.LANCZOS)

    x = (COVER_SIZE[0] - fg.width) // 2
    y = (578 - fg.height) // 2 if show_label else (COVER_SIZE[1] - fg.height) // 2

    shadow = Image.new("RGBA", COVER_SIZE)
    ImageDraw.Draw(shadow).rectangle(
        (x - 2, y + 4, x + fg.width + 2, y + fg.height + 6), fill=(0, 0, 0, 155)
    )
    bg = Image.alpha_composite(
        bg.convert("RGBA"), shadow.filter(ImageFilter.GaussianBlur(7))
    ).convert("RGB")
    bg.paste(fg, (x, y))

    if show_label:
        draw = ImageDraw.Draw(bg)
        draw.text(
            (22, 26), system, font=_load_font(21), fill="#dfebf0", stroke_width=1, stroke_fill="#29333b"
        )
        short_title = title.split("（", 1)[0].split(" - ", 1)[0]
        face = _load_font(28)
        lines: list[str] = []
        current = ""
        for ch in short_title:
            if current and draw.textlength(current + ch, font=face) > 378:
                lines.append(current)
                current = ""
            current += ch
        if current:
            lines.append(current)
        for idx, line in enumerate(lines[:2]):
            draw.text(
                (210, 550 + idx * 35),
                line,
                font=face,
                anchor="mt",
                fill="white",
                stroke_width=1,
                stroke_fill="#26313a",
            )
    return bg


def ensure_cached_cover(
    cache_dir: Path,
    key: str,
    source: Path | None,
    title: str,
    system: str,
    *,
    quality: int = 90,
) -> Path:
    """Render and cache a cover JPEG, regenerating only when title or source file changes."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    stat = source.stat() if source and source.is_file() else None
    stamp = json.dumps(
        [title, str(source) if stat else None, stat.st_size if stat else 0, stat.st_mtime_ns if stat else 0]
    )
    cover_path = cache_dir / f"{key}.jpg"
    stamp_path = cache_dir / f"{key}.json"
    if cover_path.is_file() and stamp_path.is_file():
        try:
            if stamp_path.read_text(encoding="utf-8") == stamp:
                return cover_path
        except OSError:
            pass

    try:
        image = make_cover(source if stat else None, title, system)
    except (OSError, ValueError) as exc:
        print(f"Cannot load cover {source}: {exc}", file=sys.stderr)
        image = make_cover(None, title, system)

    tmp = cover_path.with_suffix(".tmp")
    image.save(tmp, format="JPEG", quality=quality)
    os.replace(tmp, cover_path)
    atomic_write_text(stamp_path, stamp)
    return cover_path
