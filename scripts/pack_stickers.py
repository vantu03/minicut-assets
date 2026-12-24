#!/usr/bin/env python3
"""Build MiniCut sticker directories under assets/stickers/packages/<id>/.

Layout per sticker:
  assets/stickers/packages/<id>/
    thumbnail.webp                    (converted from source thumbnail.* when present)
    preview.webp                      (converted from source preview.* when present)
    package.zip                       (sticker.json + assets/ + runtime files)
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
VALID_RESOLUTION_MODES = {
    "auto",
    "design-width",
    "design-height",
    "short-edge",
    "original",
    "contained",
}
VALID_ATLAS_PLAYBACK = {"loop", "hold"}


def validate_sticker_json(
    sticker_json_bytes: bytes,
    sticker_id: str,
    archive_names: set[str] | None = None,
) -> None:
    payload = json.loads(sticker_json_bytes.decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"sticker.json for {sticker_id} must be a JSON object")
    allowed = {
        "id",
        "path",
        "assetId",
        "referenceWidth",
        "referenceHeight",
        "resolutionMode",
        "atlas",
    }
    unknown = set(payload.keys()) - allowed
    if unknown:
        raise RuntimeError(
            f"sticker.json for {sticker_id} has unrecognized keys: {sorted(unknown)}"
        )
    if "id" in payload and payload["id"] != sticker_id:
        raise RuntimeError(
            f"sticker.json for {sticker_id} has mismatched id: {payload['id']!r}"
        )
    rel = payload.get("path", "")
    asset_id = payload.get("assetId", "")
    if bool(rel) == bool(asset_id):
        raise RuntimeError(
            f"sticker.json for {sticker_id} requires either path or assetId"
        )
    if rel:
        if not isinstance(rel, str) or not rel.startswith("/assets/"):
            raise RuntimeError(
                f"sticker.json for {sticker_id} path must start with '/assets/': {rel!r}"
            )
        arc_rel = rel[1:]
        if archive_names is not None and arc_rel not in archive_names:
            raise RuntimeError(
                f"sticker.json for {sticker_id} path {rel!r} ({arc_rel!r}) missing from package.zip"
            )
    for k in ("referenceWidth", "referenceHeight"):
        if k in payload and payload[k] is not None:
            v = payload[k]
            if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
                raise RuntimeError(f"sticker.json for {sticker_id} invalid {k}: {v!r}")
    if "resolutionMode" in payload and payload["resolutionMode"] not in VALID_RESOLUTION_MODES:
        raise RuntimeError(
            f"sticker.json for {sticker_id} invalid resolutionMode: {payload['resolutionMode']!r}"
        )
    if "atlas" in payload and payload["atlas"] is not None:
        atlas = payload["atlas"]
        if not isinstance(atlas, dict):
            raise RuntimeError(f"sticker.json for {sticker_id} atlas must be object")
        unknown_a = set(atlas.keys()) - {"duration", "playback", "frames"}
        if unknown_a:
            raise RuntimeError(
                f"sticker.json for {sticker_id} atlas unrecognized keys: {sorted(unknown_a)}"
            )
        dur = atlas.get("duration")
        if (
            not isinstance(dur, dict)
            or set(dur.keys()) != {"value", "timescale"}
            or not isinstance(dur["value"], int)
            or isinstance(dur["value"], bool)
            or dur["value"] <= 0
            or not isinstance(dur["timescale"], int)
            or isinstance(dur["timescale"], bool)
            or dur["timescale"] <= 0
        ):
            raise RuntimeError(f"sticker.json for {sticker_id} invalid atlas.duration")
        if "playback" in atlas and atlas["playback"] not in VALID_ATLAS_PLAYBACK:
            raise RuntimeError(
                f"sticker.json for {sticker_id} invalid atlas.playback: {atlas['playback']!r}"
            )
        frames = atlas.get("frames")
        if not isinstance(frames, list) or len(frames) == 0:
            raise RuntimeError(
                f"sticker.json for {sticker_id} atlas.frames must be non-empty list"
            )
        for idx, fr in enumerate(frames):
            if not isinstance(fr, dict) or set(fr.keys()) != {"x", "y", "width", "height"}:
                raise RuntimeError(
                    f"sticker.json for {sticker_id} invalid atlas.frames[{idx}]"
                )
            if (
                not isinstance(fr["x"], int)
                or fr["x"] < 0
                or not isinstance(fr["y"], int)
                or fr["y"] < 0
                or not isinstance(fr["width"], int)
                or fr["width"] <= 0
                or not isinstance(fr["height"], int)
                or fr["height"] <= 0
            ):
                raise RuntimeError(
                    f"sticker.json for {sticker_id} out-of-range atlas.frames[{idx}]"
                )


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
        "--source-stickers-dir",
        type=Path,
        required=True,
        help="Path to MiniCut assets/stickers directory (containing manifest.json and packages/)",
    )
    parser.add_argument(
        "--stickers-out-dir",
        type=Path,
        required=True,
        help="Output assets/stickers/ directory inside minicut-assets repo",
    )
    args = parser.parse_args()

    src_manifest_path = args.source_stickers_dir / "manifest.json"
    src_packages_dir = args.source_stickers_dir / "packages"
    raw = json.loads(src_manifest_path.read_text(encoding="utf-8"))

    manifest_out = args.stickers_out_dir / "manifest.json"
    existing_manifest: dict[str, dict] = {}
    if manifest_out.exists():
        try:
            prev = json.loads(manifest_out.read_text(encoding="utf-8"))
            existing_manifest = {
                str(e["id"]): e
                for e in prev.get("stickers", [])
                if isinstance(e, dict)
            }
        except Exception:
            existing_manifest = {}

    args.stickers_out_dir.mkdir(parents=True, exist_ok=True)

    packed_entries = []
    total_zip_bytes = 0
    total_ui_bytes = 0
    max_file = (0, "")

    for entry in raw["stickers"]:
        sticker_id = str(entry["id"])
        version = int(entry["version"])
        prev = existing_manifest.get(sticker_id, {})
        localized = localized_name_fields(entry, prev)
        pkg_dir = src_packages_dir / sticker_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing sticker package directory: {pkg_dir}", file=sys.stderr)
            return 1

        out_pkg_dir = args.stickers_out_dir / "packages" / sticker_id
        if out_pkg_dir.exists():
            shutil.rmtree(out_pkg_dir)
        out_pkg_dir.mkdir(parents=True, exist_ok=True)

        rel_prefix = f"packages/{sticker_id}"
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
            if "sticker.json" not in names:
                raise RuntimeError(f"Missing sticker.json in {zip_path}")
            validate_sticker_json(zf.read("sticker.json"), sticker_id, set(names))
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
        }
        item["package"] = {
            "size": zip_size,
            "sha256": zip_sha,
        }
        packed_entries.append(item)

    out_manifest = {
        "version": raw.get("version", "1.0"),
        "stickers": packed_entries,
    }
    manifest_out.write_text(
        json.dumps(out_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_mb = (total_zip_bytes + total_ui_bytes) / (1024 * 1024)
    print(
        f"Built {len(packed_entries)} stickers -> "
        f"UI={total_ui_bytes / (1024 * 1024):.2f} MB, "
        f"package.zip={total_zip_bytes / (1024 * 1024):.2f} MB, "
        f"total={total_mb:.2f} MB; "
        f"largest file: {max_file[1]} ({max_file[0] / (1024 * 1024):.2f} MB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
