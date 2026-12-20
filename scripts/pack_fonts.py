#!/usr/bin/env python3
"""Build MiniCut font packages under assets/fonts/packages/<id>/.

Layout per font:
  assets/fonts/packages/<id>/
    thumbnail.webp                    (optional, converted from source thumbnail.*)
    preview.webp                      (optional, converted from source preview.*)
    package.zip                       (font.json + .ttf/.otf font face files + optional LICENSE)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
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
PATH_SEGMENT_RE = re.compile(r"^[a-zA-Z0-9_-][a-zA-Z0-9_.-]*$")
FONT_EXTENSIONS = {".ttf", ".otf", ".ttc"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_valid_relative_path(rel: str) -> bool:
    if not rel or rel.startswith("/") or rel.endswith("/") or "\\" in rel:
        return False
    return all(PATH_SEGMENT_RE.match(seg) for seg in rel.split("/"))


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
            file_path = root_path / fn
            arcname = file_path.relative_to(pkg_dir).as_posix()
            if not is_valid_relative_path(arcname):
                raise RuntimeError(
                    f"Unsafe or unsupported font archive filename: {arcname} in {pkg_dir}"
                )
            files.append(file_path)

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


def validate_font_json(
    font_json_bytes: bytes, font_id: str, archive_names: set[str]
) -> dict[str, object]:
    payload = json.loads(font_json_bytes.decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"font.json for {font_id} must be a JSON object")
    unknown_root = set(payload.keys()) - {
        "id",
        "name",
        "family",
        "license",
        "faces",
    }
    if unknown_root:
        raise RuntimeError(
            f"font.json for {font_id} has unrecognized root keys: {sorted(unknown_root)}"
        )
    if payload.get("id") != font_id:
        raise RuntimeError(
            f"font.json for {font_id} has mismatched id: {payload.get('id')!r}"
        )
    name = payload.get("name")
    family = payload.get("family")
    if not isinstance(name, str) or not name.strip():
        raise RuntimeError(f"font.json for {font_id} requires non-empty name")
    if not isinstance(family, str) or not family.strip():
        raise RuntimeError(f"font.json for {font_id} requires non-empty family")

    faces = payload.get("faces")
    if not isinstance(faces, list) or len(faces) == 0:
        raise RuntimeError(f"font.json for {font_id} must contain at least one face")

    for index, face in enumerate(faces):
        if not isinstance(face, dict):
            raise RuntimeError(f"font.json for {font_id} face[{index}] must be an object")
        unknown_face = set(face.keys()) - {
            "file",
            "weight",
            "italic",
            "faceIndex",
            "variable",
        }
        if unknown_face:
            raise RuntimeError(
                f"font.json for {font_id} face[{index}] has unrecognized keys: {sorted(unknown_face)}"
            )
        rel = face.get("file")
        if (
            not isinstance(rel, str)
            or not is_valid_relative_path(rel)
            or Path(rel).suffix.lower() not in FONT_EXTENSIONS
        ):
            raise RuntimeError(f"font.json for {font_id} face[{index}] has invalid file: {rel!r}")
        if rel not in archive_names:
            raise RuntimeError(
                f"font.json for {font_id} references missing file in zip: {rel}"
            )
        weight = face.get("weight", 400)
        if not isinstance(weight, int) or isinstance(weight, bool) or not (1 <= weight <= 1000):
            raise RuntimeError(f"font.json for {font_id} face[{index}] has invalid weight: {weight!r}")
        italic = face.get("italic", False)
        if not isinstance(italic, bool):
            raise RuntimeError(f"font.json for {font_id} face[{index}] has invalid italic: {italic!r}")
        face_index = face.get("faceIndex", 0)
        if not isinstance(face_index, int) or isinstance(face_index, bool) or face_index < 0:
            raise RuntimeError(
                f"font.json for {font_id} face[{index}] has invalid faceIndex: {face_index!r}"
            )

    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-fonts-dir",
        type=Path,
        required=True,
        help="Path to source fonts directory (containing manifest.json and packages/)",
    )
    parser.add_argument(
        "--fonts-out-dir",
        type=Path,
        required=True,
        help="Output assets/fonts/ directory inside minicut-assets repo",
    )
    args = parser.parse_args()

    src_manifest_path = args.source_fonts_dir / "manifest.json"
    src_packages_dir = args.source_fonts_dir / "packages"
    raw = json.loads(src_manifest_path.read_text(encoding="utf-8"))

    manifest_out = args.fonts_out_dir / "manifest.json"
    existing_manifest: dict[str, dict] = {}
    if manifest_out.exists():
        try:
            prev = json.loads(manifest_out.read_text(encoding="utf-8"))
            existing_manifest = {
                str(e["id"]): e
                for e in prev.get("fonts", [])
                if isinstance(e, dict)
            }
        except Exception:
            existing_manifest = {}

    args.fonts_out_dir.mkdir(parents=True, exist_ok=True)

    packed_entries = []
    total_zip_bytes = 0
    total_ui_bytes = 0
    max_file = (0, "")

    for entry in raw["fonts"]:
        font_id = str(entry["id"])
        if not PATH_SEGMENT_RE.match(font_id):
            print(f"ERROR: invalid font id: {font_id}", file=sys.stderr)
            return 1
        version = int(entry.get("version", 1))
        prev = existing_manifest.get(font_id, {})
        localized = localized_name_fields(entry, prev)
        pkg_dir = src_packages_dir / font_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing font package directory: {pkg_dir}", file=sys.stderr)
            return 1

        out_pkg_dir = args.fonts_out_dir / "packages" / font_id
        if out_pkg_dir.exists():
            shutil.rmtree(out_pkg_dir)
        out_pkg_dir.mkdir(parents=True, exist_ok=True)

        rel_prefix = f"packages/{font_id}"
        thumb_meta = None
        for name in THUMBNAIL_NAMES:
            src_file = pkg_dir / name
            if src_file.is_file():
                dst_name = "thumbnail.webp"
                dst_file = out_pkg_dir / dst_name
                sz = convert_image_to_webp(src_file, dst_file)
                total_ui_bytes += sz
                if sz > max_file[0]:
                    max_file = (sz, f"{rel_prefix}/{dst_name}")
                thumb_meta = {"size": sz, "sha256": sha256_file(dst_file)}
                break

        preview_meta = None
        for name in PREVIEW_NAMES:
            src_file = pkg_dir / name
            if src_file.is_file():
                dst_name = "preview.webp"
                dst_file = out_pkg_dir / dst_name
                sz = convert_image_to_webp(src_file, dst_file)
                total_ui_bytes += sz
                if sz > max_file[0]:
                    max_file = (sz, f"{rel_prefix}/{dst_name}")
                preview_meta = {"size": sz, "sha256": sha256_file(dst_file)}
                break

        zip_path = out_pkg_dir / "package.zip"
        zip_size, zip_sha, inner_count = pack_payload_zip(pkg_dir, zip_path)
        total_zip_bytes += zip_size
        if zip_size > max_file[0]:
            max_file = (zip_size, f"{rel_prefix}/package.zip")

        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            if "font.json" not in names:
                raise RuntimeError(f"Missing font.json in {zip_path}")
            font_meta = validate_font_json(zf.read("font.json"), font_id, set(names))
            for ui_name in UI_ROOT_FILES:
                if ui_name in names:
                    raise RuntimeError(f"UI file {ui_name} leaked into {zip_path}")
            if len(names) != inner_count:
                raise RuntimeError(f"Unexpected entry count in {zip_path}")

        item: dict[str, object] = {
            "id": font_id,
            "name": entry.get("name", font_meta["name"]),
            **localized,
            "family": entry.get("family", font_meta["family"]),
            "version": version,
            "score": entry.get("score", prev.get("score", 0)),
            "status": prev.get("status", "active"),
            "listed": prev.get("listed", True),
            "package": {
                "size": zip_size,
                "sha256": zip_sha,
            },
        }
        if thumb_meta is not None:
            item["thumbnail"] = thumb_meta
        if preview_meta is not None:
            item["preview"] = preview_meta
        packed_entries.append(item)

    out_manifest = {
        "version": raw.get("version", "1.0"),
        "fonts": packed_entries,
    }
    manifest_out.write_text(
        json.dumps(out_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_kb = (total_zip_bytes + total_ui_bytes) / 1024
    print(
        f"Built {len(packed_entries)} fonts -> "
        f"UI={total_ui_bytes / 1024:.1f} KB, "
        f"package.zip={total_zip_bytes / 1024:.1f} KB, "
        f"total={total_kb:.1f} KB; "
        f"largest file: {max_file[1]} ({max_file[0] / 1024:.1f} KB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
