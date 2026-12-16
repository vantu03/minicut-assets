#!/usr/bin/env python3
"""Shared WebP conversion helpers for MiniCut UI thumbnails and hover previews."""

from __future__ import annotations

import shutil
import struct
from io import BytesIO
from pathlib import Path

from PIL import Image

THUMBNAIL_NAMES = ("thumbnail.webp", "thumbnail.png", "thumbnail.jpeg", "thumbnail.jpg")
PREVIEW_NAMES = ("preview.webp", "preview.gif", "preview.png")
UI_ROOT_FILES = set(THUMBNAIL_NAMES) | set(PREVIEW_NAMES)

# Keep crisp graphics/text/stickers 100% lossless when compact; otherwise use
# high-quality lossy WebP so hover previews stay both sharp and fast over HTTP.
STATIC_LOSSLESS_MAX_BYTES = 64 * 1024
ANIMATED_LOSSLESS_MAX_BYTES = 150 * 1024
STATIC_LOSSY_QUALITY = 92
ANIMATED_LOSSY_QUALITY = 90


def _encode_static_webp(image: Image.Image) -> bytes:
    rgba = image.convert("RGBA") if image.mode in ("P", "LA", "RGBA", "PA") else image.convert("RGB")
    lossless_buf = BytesIO()
    rgba.save(lossless_buf, format="WEBP", lossless=True, method=4)
    lossless_bytes = lossless_buf.getvalue()
    if len(lossless_bytes) <= STATIC_LOSSLESS_MAX_BYTES:
        return lossless_bytes

    lossy_buf = BytesIO()
    rgba.save(lossy_buf, format="WEBP", quality=STATIC_LOSSY_QUALITY, method=6)
    lossy_bytes = lossy_buf.getvalue()
    return lossless_bytes if len(lossless_bytes) <= len(lossy_bytes) else lossy_bytes


def _encode_animated_webp(image: Image.Image) -> bytes:
    frames: list[Image.Image] = []
    durations: list[int] = []
    n_frames = getattr(image, "n_frames", 1)
    for idx in range(n_frames):
        image.seek(idx)
        frames.append(image.convert("RGBA"))
        dur = image.info.get("duration")
        durations.append(max(10, int(dur)) if dur else 40)

    loop = int(image.info.get("loop", 0) or 0)
    lossless_buf = BytesIO()
    frames[0].save(
        lossless_buf,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=loop,
        lossless=True,
        method=4,
    )
    lossless_bytes = lossless_buf.getvalue()
    if len(lossless_bytes) <= ANIMATED_LOSSLESS_MAX_BYTES:
        return lossless_bytes

    lossy_buf = BytesIO()
    frames[0].save(
        lossy_buf,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=durations,
        loop=loop,
        quality=ANIMATED_LOSSY_QUALITY,
        method=6,
    )
    lossy_bytes = lossy_buf.getvalue()
    return lossless_bytes if len(lossless_bytes) <= len(lossy_bytes) else lossy_bytes


def convert_image_to_webp(src: Path, dst: Path) -> int:
    """Convert any static or animated image file to WebP and write to `dst`.

    Returns the output byte size. If `src` is already `.webp`, copies it verbatim.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.suffix.lower() == ".webp":
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        return dst.stat().st_size

    with Image.open(src) as im:
        n_frames = getattr(im, "n_frames", 1)
        data = _encode_animated_webp(im) if n_frames > 1 else _encode_static_webp(im)

    tmp = dst.with_suffix(".webp.tmp")
    tmp.write_bytes(data)
    tmp.replace(dst)
    return len(data)


def parse_webp_animation_info(data: bytes) -> tuple[bool, int | None, list[int]]:
    """Inspect a WebP buffer and return `(is_animated, loop_count, frame_durations_ms)`."""
    if len(data) < 12 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("Not a valid WebP RIFF file")
    pos = 12
    loop: int | None = None
    durations: list[int] = []
    while pos + 8 <= len(data):
        fourcc = data[pos : pos + 4]
        size = struct.unpack_from("<I", data, pos + 4)[0]
        payload = data[pos + 8 : pos + 8 + size]
        if fourcc == b"ANIM" and len(payload) >= 6:
            loop = struct.unpack_from("<H", payload, 4)[0]
        elif fourcc == b"ANMF" and len(payload) >= 16:
            dur = payload[12] | (payload[13] << 8) | (payload[14] << 16)
            durations.append(dur)
        pos += 8 + size + (size & 1)
    return bool(durations), loop, durations
