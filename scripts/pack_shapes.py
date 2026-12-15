#!/usr/bin/env python3
"""Build versioned MiniCut shape directories under assets/shapes/packages/<id>/<version>/.

Layout per shape:
  assets/shapes/packages/<id>/<version>/
    thumbnail.png | thumbnail.jpeg    (when present in source)
    preview.gif   | preview.png       (when present in source)
    package.zip                       (shape.json + optional assets/ + runtime files)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import zipfile
from pathlib import Path

THUMBNAIL_NAMES = ("thumbnail.png", "thumbnail.jpeg", "thumbnail.jpg")
PREVIEW_NAMES = ("preview.gif", "preview.png", "preview.webp")
UI_ROOT_FILES = set(THUMBNAIL_NAMES) | set(PREVIEW_NAMES)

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


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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


def validate_shape_json(shape_json_bytes: bytes, shape_id: str) -> None:
    payload = json.loads(shape_json_bytes.decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"shape.json for {shape_id} must be a JSON object")
    unknown_root = set(payload.keys()) - {"sequence", "paths"}
    if unknown_root:
        raise RuntimeError(
            f"shape.json for {shape_id} has unrecognized root keys: {sorted(unknown_root)}"
        )
    seq = payload.get("sequence")
    if (
        not isinstance(seq, dict)
        or set(seq.keys()) != {"width", "height"}
        or not isinstance(seq["width"], int)
        or not isinstance(seq["height"], int)
        or seq["width"] <= 0
        or seq["height"] <= 0
    ):
        raise RuntimeError(f"shape.json for {shape_id} has invalid sequence")
    paths = payload.get("paths")
    if not isinstance(paths, list) or len(paths) == 0:
        raise RuntimeError(f"shape.json for {shape_id} must contain at least one path")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-shapes-dir",
        type=Path,
        required=True,
        help="Path to source shapes directory (containing manifest.json and packages/)",
    )
    parser.add_argument(
        "--shapes-out-dir",
        type=Path,
        required=True,
        help="Output assets/shapes/ directory inside minicut-assets repo",
    )
    args = parser.parse_args()

    src_manifest_path = args.source_shapes_dir / "manifest.json"
    src_packages_dir = args.source_shapes_dir / "packages"
    raw = json.loads(src_manifest_path.read_text(encoding="utf-8"))

    manifest_out = args.shapes_out_dir / "manifest.json"
    existing_manifest: dict[str, dict] = {}
    if manifest_out.exists():
        try:
            prev = json.loads(manifest_out.read_text(encoding="utf-8"))
            existing_manifest = {
                str(e["id"]): e
                for e in prev.get("shapes", [])
                if isinstance(e, dict)
            }
        except Exception:
            existing_manifest = {}

    args.shapes_out_dir.mkdir(parents=True, exist_ok=True)

    packed_entries = []
    total_zip_bytes = 0
    total_ui_bytes = 0
    max_file = (0, "")

    for entry in raw["shapes"]:
        shape_id = str(entry["id"])
        version = int(entry["version"])
        pkg_dir = src_packages_dir / shape_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing shape package directory: {pkg_dir}", file=sys.stderr)
            return 1

        ver_dir = args.shapes_out_dir / "packages" / shape_id / str(version)
        if ver_dir.exists():
            shutil.rmtree(ver_dir)
        ver_dir.mkdir(parents=True, exist_ok=True)

        rel_prefix = f"packages/{shape_id}/{version}"
        thumbnail_rel: str | None = None
        for name in THUMBNAIL_NAMES:
            src_file = pkg_dir / name
            if src_file.is_file():
                dst_file = ver_dir / name
                shutil.copy2(src_file, dst_file)
                sz = dst_file.stat().st_size
                total_ui_bytes += sz
                if sz > max_file[0]:
                    max_file = (sz, f"{rel_prefix}/{name}")
                thumbnail_rel = f"{rel_prefix}/{name}"
                break

        preview_rel: str | None = None
        for name in PREVIEW_NAMES:
            src_file = pkg_dir / name
            if src_file.is_file():
                dst_file = ver_dir / name
                shutil.copy2(src_file, dst_file)
                sz = dst_file.stat().st_size
                total_ui_bytes += sz
                if sz > max_file[0]:
                    max_file = (sz, f"{rel_prefix}/{name}")
                preview_rel = f"{rel_prefix}/{name}"
                break

        zip_path = ver_dir / "package.zip"
        zip_size, zip_sha, inner_count = pack_payload_zip(pkg_dir, zip_path)
        total_zip_bytes += zip_size
        if zip_size > max_file[0]:
            max_file = (zip_size, f"{rel_prefix}/package.zip")

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            if "shape.json" not in names:
                raise RuntimeError(f"Missing shape.json in {zip_path}")
            validate_shape_json(zf.read("shape.json"), shape_id)
            for ui_name in UI_ROOT_FILES:
                if ui_name in names:
                    raise RuntimeError(f"UI file {ui_name} leaked into {zip_path}")
            if len(names) != inner_count:
                raise RuntimeError(f"Unexpected entry count in {zip_path}")

        prev = existing_manifest.get(shape_id, {})
        item: dict[str, object] = {
            "id": entry["id"],
            "name": entry["name"],
            "version": version,
            "status": prev.get("status", "active"),
            "listed": prev.get("listed", True),
        }
        if thumbnail_rel is not None:
            item["thumbnail"] = thumbnail_rel
        if preview_rel is not None:
            item["preview"] = preview_rel
        item["package"] = {
            "path": f"{rel_prefix}/package.zip",
            "size": zip_size,
            "sha256": zip_sha,
        }
        packed_entries.append(item)

    out_manifest = {
        "version": raw.get("version", "1.0"),
        "shapes": packed_entries,
    }
    manifest_out.write_text(
        json.dumps(out_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_kb = (total_zip_bytes + total_ui_bytes) / 1024
    print(
        f"Built {len(packed_entries)} versioned shapes -> "
        f"UI={total_ui_bytes / 1024:.1f} KB, "
        f"package.zip={total_zip_bytes / 1024:.1f} KB, "
        f"total={total_kb:.1f} KB; "
        f"largest file: {max_file[1]} ({max_file[0] / 1024:.1f} KB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
