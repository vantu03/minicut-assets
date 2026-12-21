#!/usr/bin/env python3
"""Build MiniCut brush directories under assets/brushes/packages/<id>/.

Layout per brush:
  assets/brushes/packages/<id>/
    thumbnail.webp                    (converted from source thumbnail.* when present)
    preview.webp                      (converted from source preview.* when present)
    package.zip                       (brush.json + optional assets/)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import zipfile
from collections.abc import Collection
from pathlib import Path
from typing import NoReturn

from catalogue_metadata import localized_name_fields
from webp_media import (
    PREVIEW_NAMES,
    THUMBNAIL_NAMES,
    UI_ROOT_FILES,
    convert_image_to_webp,
)

STORED_EXTENSIONS = {
    ".mp4",
    ".mov",
    ".webm",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ogg",
    ".mp3",
    ".aac",
    ".m4a",
}

FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)

VALID_CONTROLS = {"pen", "freehand"}
VALID_CAPS = {"butt", "round", "square"}
VALID_JOINS = {"miter", "bevel", "round"}
VALID_STROKE_TYPES = {"solid", "gradient"}
VALID_GRADIENT_KEYS = {"linear": {"start", "end"}, "radial": {"center", "radius"}}
STROKE_KEYS = {
    "enabled",
    "width",
    "opacity",
    "cap",
    "join",
    "miterLimit",
    "dashArray",
    "dashOffset",
    "type",
}
COLOR_PATTERN = re.compile(r"#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_finite_num(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def pack_payload_zip(pkg_dir: Path, out_zip: Path) -> tuple[int, str, int]:
    files: list[Path] = []
    for root, dirs, filenames in os.walk(pkg_dir):
        dirs.sort()
        root_path = Path(root)
        is_pkg_root = root_path == pkg_dir
        for fn in sorted(filenames):
            if fn in {".DS_Store", "Thumbs.db"}:
                continue
            if is_pkg_root and fn in UI_ROOT_FILES:
                continue
            files.append(root_path / fn)

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = out_zip.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", allowZip64=True) as zf:
        for file_path in files:
            arcname = file_path.relative_to(pkg_dir).as_posix()
            ext = file_path.suffix.lower()
            compress = (
                zipfile.ZIP_STORED
                if ext in STORED_EXTENSIONS
                else zipfile.ZIP_DEFLATED
            )
            info = zipfile.ZipInfo(filename=arcname, date_time=FIXED_ZIP_TIME)
            info.compress_type = compress
            info.external_attr = 0o644 << 16
            data = file_path.read_bytes()
            zf.writestr(
                info,
                data,
                compress_type=compress,
                compresslevel=6 if compress == zipfile.ZIP_DEFLATED else None,
            )

    tmp_zip.replace(out_zip)
    size = out_zip.stat().st_size
    digest = sha256_file(out_zip)
    return size, digest, len(files)


def validate_brush_json(brush_json_bytes: bytes, brush_id: str) -> None:
    """Check brush.json against the stroke schema of the MC engine.

    `stroke` is an MC Shape stroke without `keyframes`: a brush has no timeline.
    Gradient points use the brush `sequence` canvas, whose center is (0, 0).
    """

    def fail(message: str) -> NoReturn:
        raise RuntimeError(f"brush.json for {brush_id} {message}")

    def fields(value: object, name: str, required: set[str], optional: set[str] = set()) -> dict:
        if not isinstance(value, dict):
            fail(f"{name} must be a JSON object")
        unknown = set(value) - required - optional
        if unknown:
            fail(f"{name} has unrecognized keys: {sorted(unknown)}")
        missing = required - set(value)
        if missing:
            fail(f"{name} is missing keys: {sorted(missing)}")
        return value

    def choice(value: object, name: str, allowed: Collection[str]) -> str:
        if not isinstance(value, str) or value not in allowed:
            fail(f"has invalid {name}: {value!r}")
        return value

    def number(value: object, name: str, low: float = -math.inf, high: float = math.inf) -> float:
        if not _is_finite_num(value) or not low <= value <= high:
            fail(f"has invalid {name}: {value!r}")
        return value

    def color(value: object, name: str) -> None:
        if not isinstance(value, str) or not COLOR_PATTERN.fullmatch(value):
            fail(f"has invalid {name}: {value!r}; use #RRGGBB or #AARRGGBB")

    def point(value: object, name: str) -> tuple[float, float]:
        row = fields(value, name, {"x", "y"})
        return number(row["x"], f"{name}.x"), number(row["y"], f"{name}.y")

    root = fields(json.loads(brush_json_bytes.decode("utf-8")), "root", {"control", "sequence", "stroke"})
    choice(root["control"], "control", VALID_CONTROLS)
    sequence = fields(root["sequence"], "sequence", {"width", "height"})
    for key, value in sequence.items():
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            fail(f"has invalid sequence.{key}: {value!r}")

    if not isinstance(root["stroke"], dict):
        fail("stroke must be a JSON object")
    stroke_type = choice(root["stroke"].get("type"), "stroke.type", VALID_STROKE_TYPES)
    stroke = fields(root["stroke"], "stroke", STROKE_KEYS | {stroke_type})
    if not isinstance(stroke["enabled"], bool):
        fail("has invalid stroke.enabled")
    if number(stroke["width"], "stroke.width", 0) == 0:
        fail("requires a positive stroke.width")
    number(stroke["opacity"], "stroke.opacity", 0, 1)
    number(stroke["miterLimit"], "stroke.miterLimit", 1)
    number(stroke["dashOffset"], "stroke.dashOffset")
    choice(stroke["cap"], "stroke.cap", VALID_CAPS)
    choice(stroke["join"], "stroke.join", VALID_JOINS)
    dashes = stroke["dashArray"]
    if not isinstance(dashes, list) or len(dashes) > 256:
        fail("has invalid stroke.dashArray")
    for dash in dashes:
        number(dash, "stroke.dashArray entry", 0)

    if stroke_type == "solid":
        color(fields(stroke["solid"], "stroke.solid", {"color"})["color"], "stroke.solid.color")
        return

    if not isinstance(stroke["gradient"], dict):
        fail("stroke.gradient must be a JSON object")
    gradient_type = choice(stroke["gradient"].get("type"), "stroke.gradient.type", VALID_GRADIENT_KEYS)
    gradient = fields(stroke["gradient"], "stroke.gradient", {"type", "stops"} | VALID_GRADIENT_KEYS[gradient_type])
    if gradient_type == "linear":
        if point(gradient["start"], "stroke.gradient.start") == point(gradient["end"], "stroke.gradient.end"):
            fail("requires distinct stroke.gradient start and end points")
    else:
        point(gradient["center"], "stroke.gradient.center")
        if number(gradient["radius"], "stroke.gradient.radius", 0) == 0:
            fail("requires a positive stroke.gradient.radius")
    stops = gradient["stops"]
    if not isinstance(stops, list) or not 2 <= len(stops) <= 256:
        fail("stroke.gradient requires 2..256 stops")
    previous = -1.0
    for stop in stops:
        row = fields(stop, "stroke.gradient stop", {"offset", "color"})
        offset = number(row["offset"], "stroke.gradient stop offset", 0, 1)
        if offset <= previous:
            fail("stroke.gradient stop offsets must increase")
        previous = offset
        color(row["color"], "stroke.gradient stop color")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-brushes-dir",
        type=Path,
        required=True,
        help="Path to source brushes directory (containing manifest.json and packages/)",
    )
    parser.add_argument(
        "--brushes-out-dir",
        type=Path,
        required=True,
        help="Output assets/brushes/ directory inside minicut-assets repo",
    )
    args = parser.parse_args()

    src_manifest_path = args.source_brushes_dir / "manifest.json"
    src_packages_dir = args.source_brushes_dir / "packages"
    raw = json.loads(src_manifest_path.read_text(encoding="utf-8"))

    manifest_out = args.brushes_out_dir / "manifest.json"
    existing_manifest: dict[str, dict] = {}
    if manifest_out.exists():
        try:
            prev = json.loads(manifest_out.read_text(encoding="utf-8"))
            existing_manifest = {
                str(e["id"]): e
                for e in prev.get("brushes", [])
                if isinstance(e, dict)
            }
        except Exception:
            existing_manifest = {}

    args.brushes_out_dir.mkdir(parents=True, exist_ok=True)

    packed_entries = []
    total_zip_bytes = 0
    total_ui_bytes = 0
    max_file = (0, "")

    for entry in raw["brushes"]:
        brush_id = str(entry["id"])
        version = int(entry["version"])
        prev = existing_manifest.get(brush_id, {})
        localized = localized_name_fields(entry, prev)
        pkg_dir = src_packages_dir / brush_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing brush package directory: {pkg_dir}", file=sys.stderr)
            return 1

        out_pkg_dir = args.brushes_out_dir / "packages" / brush_id
        if out_pkg_dir.exists():
            shutil.rmtree(out_pkg_dir)
        out_pkg_dir.mkdir(parents=True, exist_ok=True)

        rel_prefix = f"packages/{brush_id}"
        for name in THUMBNAIL_NAMES:
            src_file = pkg_dir / name
            if src_file.is_file():
                dst_name = "thumbnail.webp"
                dst_file = out_pkg_dir / dst_name
                sz = convert_image_to_webp(src_file, dst_file)
                total_ui_bytes += sz
                if sz > max_file[0]:
                    max_file = (sz, f"{rel_prefix}/{dst_name}")
                break

        for name in PREVIEW_NAMES:
            src_file = pkg_dir / name
            if src_file.is_file():
                dst_name = "preview.webp"
                dst_file = out_pkg_dir / dst_name
                sz = convert_image_to_webp(src_file, dst_file)
                total_ui_bytes += sz
                if sz > max_file[0]:
                    max_file = (sz, f"{rel_prefix}/{dst_name}")
                break

        zip_path = out_pkg_dir / "package.zip"
        zip_size, zip_sha, inner_count = pack_payload_zip(pkg_dir, zip_path)
        total_zip_bytes += zip_size
        if zip_size > max_file[0]:
            max_file = (zip_size, f"{rel_prefix}/package.zip")

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            if "brush.json" not in names:
                raise RuntimeError(f"Missing brush.json in {zip_path}")
            validate_brush_json(zf.read("brush.json"), brush_id)
            for ui_name in UI_ROOT_FILES:
                if ui_name in names:
                    raise RuntimeError(f"UI file {ui_name} leaked into {zip_path}")
            if len(names) != inner_count:
                raise RuntimeError(f"Unexpected entry count in {zip_path}")

        item: dict[str, object] = {
            "id": entry["id"],
            "name": entry["name"],
            **localized,
            "version": version,
            "score": entry.get("score", prev.get("score", 0)),
            "status": prev.get("status", "active"),
            "listed": prev.get("listed", True),
            "package": {
                "size": zip_size,
                "sha256": zip_sha,
            },
        }
        packed_entries.append(item)

    out_manifest = {
        "version": raw.get("version", "1.0"),
        "brushes": packed_entries,
    }
    manifest_out.write_text(
        json.dumps(out_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_kb = (total_zip_bytes + total_ui_bytes) / 1024
    print(
        f"Built {len(packed_entries)} brushes -> "
        f"UI={total_ui_bytes / 1024:.1f} KB, "
        f"package.zip={total_zip_bytes / 1024:.1f} KB, "
        f"total={total_kb:.1f} KB; "
        f"largest file: {max_file[1]} ({max_file[0] / 1024:.1f} KB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
