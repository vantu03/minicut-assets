#!/usr/bin/env python3
"""Build MiniCut matte directories under assets/mattes/packages/<id>/.

Layout per matte:
  assets/mattes/packages/<id>/
    thumbnail.webp                    (converted from source thumbnail.* when present)
    preview.webp                      (converted from source preview.* when present)
    package.zip                       (matte.json + optional assets/)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import zipfile
from pathlib import Path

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

VALID_CONTROLS = {"rect", "ellipse", "uniform", "line", "strip", "contour"}
VALID_FILL_RULES = {"non-zero", "even-odd"}
VALID_PATH_KEYS = {
    "id",
    "name",
    "visible",
    "fillRule",
    "contours",
    "transform",
    "keyframes",
}
VALID_TRANSFORM_NUM_KEYS = {
    "positionX",
    "positionY",
    "scaleX",
    "scaleY",
    "rotation",
    "pivotX",
    "pivotY",
    "opacity",
}
VALID_TRANSFORM_BOOL_KEYS = {"flipHorizontal", "flipVertical"}
VALID_CONTOUR_KEYS = {"id", "closed", "points"}
VALID_POINT_KEYS = {"id", "x", "y", "handleIn", "handleOut", "keyframes"}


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


def validate_matte_json(matte_json_bytes: bytes, matte_id: str) -> None:
    payload = json.loads(matte_json_bytes.decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"matte.json for {matte_id} must be a JSON object")
    unknown_root = set(payload.keys()) - {"control", "paths"}
    if unknown_root:
        raise RuntimeError(
            f"matte.json for {matte_id} has unrecognized root keys: {sorted(unknown_root)}"
        )
    if "control" in payload and payload["control"] not in VALID_CONTROLS:
        raise RuntimeError(
            f"matte.json for {matte_id} has invalid control: {payload['control']!r}"
        )
    paths = payload.get("paths")
    if not isinstance(paths, list) or not (1 <= len(paths) <= 2048):
        raise RuntimeError(
            f"matte.json for {matte_id} must contain 1..2048 paths"
        )

    ids: set[str] = set()

    def unique_id(value: object, kind: str) -> None:
        if not isinstance(value, str) or not value or value in ids:
            raise RuntimeError(
                f"matte.json for {matte_id} has invalid or duplicate {kind} id: {value!r}"
            )
        ids.add(value)

    for path in paths:
        if not isinstance(path, dict):
            raise RuntimeError(f"matte.json for {matte_id} path must be an object")
        unknown_path = set(path.keys()) - VALID_PATH_KEYS
        if unknown_path:
            raise RuntimeError(
                f"matte.json for {matte_id} path has unrecognized keys: {sorted(unknown_path)}"
            )
        unique_id(path.get("id"), "path")
        if "name" in path and not isinstance(path["name"], str):
            raise RuntimeError(f"matte.json for {matte_id} invalid path name")
        if "visible" in path and not isinstance(path["visible"], bool):
            raise RuntimeError(f"matte.json for {matte_id} invalid path visible")
        if "fillRule" in path and path["fillRule"] not in VALID_FILL_RULES:
            raise RuntimeError(f"matte.json for {matte_id} invalid fillRule")
        if "transform" in path:
            tr = path["transform"]
            if not isinstance(tr, dict):
                raise RuntimeError(f"matte.json for {matte_id} invalid transform")
            unknown_tr = set(tr.keys()) - VALID_TRANSFORM_NUM_KEYS - VALID_TRANSFORM_BOOL_KEYS
            if unknown_tr:
                raise RuntimeError(
                    f"matte.json for {matte_id} transform unrecognized keys: {sorted(unknown_tr)}"
                )
            for k in VALID_TRANSFORM_NUM_KEYS:
                if k in tr and not _is_finite_num(tr[k]):
                    raise RuntimeError(f"matte.json for {matte_id} invalid transform.{k}")
            for k in VALID_TRANSFORM_BOOL_KEYS:
                if k in tr and not isinstance(tr[k], bool):
                    raise RuntimeError(f"matte.json for {matte_id} invalid transform.{k}")

        contours = path.get("contours")
        if not isinstance(contours, list) or not (1 <= len(contours) <= 4096):
            raise RuntimeError(f"matte.json for {matte_id} invalid contours list")
        for contour in contours:
            if not isinstance(contour, dict):
                raise RuntimeError(f"matte.json for {matte_id} contour must be object")
            unknown_c = set(contour.keys()) - VALID_CONTOUR_KEYS
            if unknown_c:
                raise RuntimeError(
                    f"matte.json for {matte_id} contour unrecognized keys: {sorted(unknown_c)}"
                )
            unique_id(contour.get("id"), "contour")
            if "closed" in contour and not isinstance(contour["closed"], bool):
                raise RuntimeError(f"matte.json for {matte_id} invalid contour.closed")
            points = contour.get("points")
            if not isinstance(points, list) or len(points) < 2:
                raise RuntimeError(
                    f"matte.json for {matte_id} contour requires at least 2 points"
                )
            for pt in points:
                if not isinstance(pt, dict):
                    raise RuntimeError(f"matte.json for {matte_id} point must be object")
                unknown_p = set(pt.keys()) - VALID_POINT_KEYS
                if unknown_p:
                    raise RuntimeError(
                        f"matte.json for {matte_id} point unrecognized keys: {sorted(unknown_p)}"
                    )
                unique_id(pt.get("id"), "point")
                if not _is_finite_num(pt.get("x")) or not _is_finite_num(pt.get("y")):
                    raise RuntimeError(f"matte.json for {matte_id} invalid point coordinates")
                for hk in ("handleIn", "handleOut"):
                    if hk in pt:
                        h = pt[hk]
                        if (
                            not isinstance(h, dict)
                            or set(h.keys()) != {"x", "y"}
                            or not _is_finite_num(h.get("x"))
                            or not _is_finite_num(h.get("y"))
                        ):
                            raise RuntimeError(
                                f"matte.json for {matte_id} invalid {hk}"
                            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-mattes-dir",
        type=Path,
        required=True,
        help="Path to source mattes directory (containing manifest.json and packages/)",
    )
    parser.add_argument(
        "--mattes-out-dir",
        type=Path,
        required=True,
        help="Output assets/mattes/ directory inside minicut-assets repo",
    )
    args = parser.parse_args()

    src_manifest_path = args.source_mattes_dir / "manifest.json"
    src_packages_dir = args.source_mattes_dir / "packages"
    raw = json.loads(src_manifest_path.read_text(encoding="utf-8"))

    manifest_out = args.mattes_out_dir / "manifest.json"
    existing_manifest: dict[str, dict] = {}
    if manifest_out.exists():
        try:
            prev = json.loads(manifest_out.read_text(encoding="utf-8"))
            existing_manifest = {
                str(e["id"]): e
                for e in prev.get("mattes", [])
                if isinstance(e, dict)
            }
        except Exception:
            existing_manifest = {}

    args.mattes_out_dir.mkdir(parents=True, exist_ok=True)

    packed_entries = []
    total_zip_bytes = 0
    total_ui_bytes = 0
    max_file = (0, "")

    for entry in raw["mattes"]:
        matte_id = str(entry["id"])
        version = int(entry["version"])
        prev = existing_manifest.get(matte_id, {})
        localized = localized_name_fields(entry, prev)
        pkg_dir = src_packages_dir / matte_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing matte package directory: {pkg_dir}", file=sys.stderr)
            return 1

        out_pkg_dir = args.mattes_out_dir / "packages" / matte_id
        if out_pkg_dir.exists():
            shutil.rmtree(out_pkg_dir)
        out_pkg_dir.mkdir(parents=True, exist_ok=True)

        rel_prefix = f"packages/{matte_id}"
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
            if "matte.json" not in names:
                raise RuntimeError(f"Missing matte.json in {zip_path}")
            validate_matte_json(zf.read("matte.json"), matte_id)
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
        "mattes": packed_entries,
    }
    manifest_out.write_text(
        json.dumps(out_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_kb = (total_zip_bytes + total_ui_bytes) / 1024
    print(
        f"Built {len(packed_entries)} mattes -> "
        f"UI={total_ui_bytes / 1024:.1f} KB, "
        f"package.zip={total_zip_bytes / 1024:.1f} KB, "
        f"total={total_kb:.1f} KB; "
        f"largest file: {max_file[1]} ({max_file[0] / 1024:.1f} KB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
