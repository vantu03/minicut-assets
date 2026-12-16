#!/usr/bin/env python3
"""Build versioned MiniCut effect directories under assets/effects/packages/<id>/<version>/.

Layout per effect:
  assets/effects/packages/<id>/<version>/
    thumbnail.png | thumbnail.jpeg    (when present in source)
    preview.gif   | preview.png       (when present in source)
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

THUMBNAIL_NAMES = ("thumbnail.png", "thumbnail.jpeg", "thumbnail.jpg")
PREVIEW_NAMES = ("preview.gif", "preview.png", "preview.webp")
UI_ROOT_FILES = set(THUMBNAIL_NAMES) | set(PREVIEW_NAMES)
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
        pkg_dir = src_packages_dir / effect_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing package directory: {pkg_dir}", file=sys.stderr)
            return 1

        ver_dir = args.effects_out_dir / "packages" / effect_id / str(version)
        if ver_dir.exists():
            shutil.rmtree(ver_dir)
        ver_dir.mkdir(parents=True, exist_ok=True)

        rel_prefix = f"packages/{effect_id}/{version}"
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

        prev = existing_manifest.get(effect_id, {})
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
            "type": effect_type,
            "scope": raw_scope,
        }
        item["version"] = version
        item["status"] = prev.get("status", "active")
        item["listed"] = prev.get("listed", True)
        if thumbnail_rel is not None:
            item["thumbnail"] = thumbnail_rel
        if preview_rel is not None:
            item["preview"] = preview_rel
        item["package"] = {
            "path": f"{rel_prefix}/package.zip",
            "size": zip_size,
            "sha256": zip_sha,
        }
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
        f"Built {len(packed_entries)} versioned effects -> "
        f"UI={total_ui_bytes / (1024 * 1024):.2f} MB, "
        f"package.zip={total_zip_bytes / (1024 * 1024):.2f} MB, "
        f"total={total_mb:.2f} MB; "
        f"largest file: {max_file[1]} ({max_file[0] / (1024 * 1024):.2f} MB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
