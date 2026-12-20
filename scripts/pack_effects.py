#!/usr/bin/env python3
"""Build MiniCut effect directories under assets/effects/packages/<id>/.

Layout per effect:
  assets/effects/packages/<id>/
    thumbnail.webp                    (converted from source thumbnail.* when present)
    preview.webp                      (converted from source preview.* when present)
    package.zip                       (effects.json + assets/ + runtime files)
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

from catalogue_metadata import localized_name_fields
from webp_media import (
    PREVIEW_NAMES,
    THUMBNAIL_NAMES,
    UI_ROOT_FILES,
    convert_image_to_webp,
)

VALID_SCOPES = ("video", "text", "shape")
TEXT_DEFAULT_TYPES = {"motion-text", "caption"}
VALID_TYPES = {
    "effect",
    "filter",
    "motion-in",
    "motion-out",
    "motion-combo",
    "transition",
    "motion-text",
    "stroke",
    "blend",
    "background",
    "voice-changer",
    "caption",
}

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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-effects-dir",
        type=Path,
        required=True,
        help="Path to MiniCut assets/effects directory (containing manifest.json and packages/)",
    )
    parser.add_argument(
        "--effects-out-dir",
        type=Path,
        required=True,
        help="Output assets/effects/ directory inside minicut-assets repo",
    )
    args = parser.parse_args()

    src_manifest_path = args.source_effects_dir / "manifest.json"
    src_packages_dir = args.source_effects_dir / "packages"
    raw = json.loads(src_manifest_path.read_text(encoding="utf-8"))

    manifest_out = args.effects_out_dir / "manifest.json"
    existing_manifest: dict[str, dict] = {}
    if manifest_out.exists():
        try:
            prev = json.loads(manifest_out.read_text(encoding="utf-8"))
            existing_manifest = {
                str(e["id"]): e
                for e in prev.get("effects", [])
                if isinstance(e, dict)
            }
        except Exception:
            existing_manifest = {}

    args.effects_out_dir.mkdir(parents=True, exist_ok=True)

    packed_entries = []
    total_zip_bytes = 0
    total_ui_bytes = 0
    max_file = (0, "")

    for entry in raw["effects"]:
        effect_id = str(entry["id"])
        version = int(entry["version"])
        prev = existing_manifest.get(effect_id, {})
        localized = localized_name_fields(entry, prev)
        pkg_dir = src_packages_dir / effect_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing package directory: {pkg_dir}", file=sys.stderr)
            return 1

        out_pkg_dir = args.effects_out_dir / "packages" / effect_id
        if out_pkg_dir.exists():
            shutil.rmtree(out_pkg_dir)
        out_pkg_dir.mkdir(parents=True, exist_ok=True)

        rel_prefix = f"packages/{effect_id}"
        thumb_info: dict[str, object] | None = None
        for name in THUMBNAIL_NAMES:
            src_file = pkg_dir / name
            if src_file.is_file():
                dst_name = "thumbnail.webp"
                dst_file = out_pkg_dir / dst_name
                sz = convert_image_to_webp(src_file, dst_file)
                thumb_info = {"size": sz, "sha256": sha256_file(dst_file)}
                total_ui_bytes += sz
                if sz > max_file[0]:
                    max_file = (sz, f"{rel_prefix}/{dst_name}")
                break

        preview_info: dict[str, object] | None = None
        for name in PREVIEW_NAMES:
            src_file = pkg_dir / name
            if src_file.is_file():
                dst_name = "preview.webp"
                dst_file = out_pkg_dir / dst_name
                sz = convert_image_to_webp(src_file, dst_file)
                preview_info = {"size": sz, "sha256": sha256_file(dst_file)}
                total_ui_bytes += sz
                if sz > max_file[0]:
                    max_file = (sz, f"{rel_prefix}/{dst_name}")
                break

        zip_path = out_pkg_dir / "package.zip"
        zip_size, zip_sha, inner_count = pack_payload_zip(pkg_dir, zip_path)
        total_zip_bytes += zip_size
        if zip_size > max_file[0]:
            max_file = (zip_size, f"{rel_prefix}/package.zip")

        # Verify generated zip opens cleanly, has effects.json, and excludes UI preview files
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            if "effects.json" not in names:
                raise RuntimeError(f"Missing effects.json in {zip_path}")
            for ui_name in UI_ROOT_FILES:
                if ui_name in names:
                    raise RuntimeError(f"UI file {ui_name} leaked into {zip_path}")
            if len(names) != inner_count:
                raise RuntimeError(f"Unexpected entry count in {zip_path}")

        effect_type = str(entry["type"])
        if effect_type not in VALID_TYPES:
            raise RuntimeError(
                f"Invalid type {effect_type!r} for effect {effect_id}; "
                f"expected one of {', '.join(sorted(VALID_TYPES))}"
            )
        if "scope" in entry:
            raw_scope = entry["scope"]
            if not isinstance(raw_scope, str) or raw_scope not in VALID_SCOPES:
                raise RuntimeError(
                    f"Invalid scope {raw_scope!r} for effect {effect_id}; "
                    f"expected one of {', '.join(VALID_SCOPES)}"
                )
        else:
            prev_scope = prev.get("scope")
            if isinstance(prev_scope, str) and prev_scope in VALID_SCOPES:
                raw_scope = prev_scope
            else:
                raw_scope = "text" if effect_type in TEXT_DEFAULT_TYPES else "video"
        item: dict[str, object] = {
            "id": entry["id"],
            "name": entry["name"],
            **localized,
            "type": effect_type,
            "scope": raw_scope,
        }
        item["version"] = version
        item["score"] = entry.get("score", prev.get("score", 0))
        item["status"] = prev.get("status", "active")
        item["listed"] = prev.get("listed", True)
        item["package"] = {
            "size": zip_size,
            "sha256": zip_sha,
        }
        if thumb_info is not None:
            item["thumbnail"] = thumb_info
        if preview_info is not None:
            item["preview"] = preview_info
        if "transition" in entry:
            item["transition"] = entry["transition"]
        packed_entries.append(item)

    out_manifest = {
        "version": raw.get("version", "1.0"),
        "effects": packed_entries,
    }
    manifest_out.write_text(
        json.dumps(out_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_mb = (total_zip_bytes + total_ui_bytes) / (1024 * 1024)
    print(
        f"Built {len(packed_entries)} effects -> "
        f"UI={total_ui_bytes / (1024 * 1024):.2f} MB, "
        f"package.zip={total_zip_bytes / (1024 * 1024):.2f} MB, "
        f"total={total_mb:.2f} MB; "
        f"largest file: {max_file[1]} ({max_file[0] / (1024 * 1024):.2f} MB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
