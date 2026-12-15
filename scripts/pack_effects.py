#!/usr/bin/env python3
"""Pack MiniCut effect packages into deterministic <id>.zip archives.

Each archive <id>.zip contains the package directory rooted at <id>/
preserving its exact internal structure (effects.json, thumbnail, preview,
assets/, weights, etc.).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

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


def pack_effect_directory(pkg_dir: Path, out_zip: Path) -> tuple[int, str, int]:
    effect_id = pkg_dir.name
    files: list[Path] = []
    for root, dirs, filenames in os.walk(pkg_dir):
        dirs.sort()
        for fn in sorted(filenames):
            if fn in {".DS_Store", "Thumbs.db"}:
                continue
            files.append(Path(root) / fn)

    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = out_zip.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", allowZip64=True) as zf:
        for file_path in files:
            rel = file_path.relative_to(pkg_dir).as_posix()
            arcname = f"{effect_id}/{rel}"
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
            zf.writestr(info, data, compress_type=compress, compresslevel=6 if compress == zipfile.ZIP_DEFLATED else None)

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
        "--out-dir",
        type=Path,
        required=True,
        help="Output directory for <id>.zip archives and SHA256SUMS.txt",
    )
    parser.add_argument(
        "--manifest-out",
        type=Path,
        required=True,
        help="Output path for updated effects/manifest.json",
    )
    parser.add_argument(
        "--release-tag",
        required=True,
        help="GitHub release tag used to construct package download URLs",
    )
    parser.add_argument(
        "--repo",
        default="vantu03/minicut-assets",
        help="GitHub owner/repo slug",
    )
    args = parser.parse_args()

    src_manifest_path = args.source_effects_dir / "manifest.json"
    src_packages_dir = args.source_effects_dir / "packages"
    raw = json.loads(src_manifest_path.read_text(encoding="utf-8"))

    existing_manifest = {}
    if args.manifest_out.exists():
        try:
            prev = json.loads(args.manifest_out.read_text(encoding="utf-8"))
            existing_manifest = {
                str(e["id"]): e for e in prev.get("effects", []) if isinstance(e, dict)
            }
        except Exception:
            existing_manifest = {}

    base_url = f"https://github.com/{args.repo}/releases/download/{args.release_tag}"
    args.out_dir.mkdir(parents=True, exist_ok=True)

    packed_entries = []
    checksum_lines = []
    total_bytes = 0
    total_files = 0
    max_zip = (0, "")

    for entry in raw["effects"]:
        effect_id = str(entry["id"])
        pkg_dir = src_packages_dir / effect_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing package directory: {pkg_dir}", file=sys.stderr)
            return 1

        zip_name = f"{effect_id}.zip"
        zip_path = args.out_dir / zip_name
        size, digest, file_count = pack_effect_directory(pkg_dir, zip_path)
        total_bytes += size
        total_files += file_count
        if size > max_zip[0]:
            max_zip = (size, zip_name)

        prev = existing_manifest.get(effect_id, {})
        item = {
            "id": entry["id"],
            "name": entry["name"],
            "type": entry["type"],
            "version": entry["version"],
            "status": prev.get("status", "active"),
            "listed": prev.get("listed", True),
            "package": {
                "file": zip_name,
                "url": f"{base_url}/{zip_name}",
                "size": size,
                "sha256": digest,
            },
        }
        if "transition" in entry:
            item["transition"] = entry["transition"]
        packed_entries.append(item)
        checksum_lines.append(f"{digest}  {zip_name}")

    # Verify all generated zips open cleanly and root entries start with <id>/
    for item in packed_entries:
        effect_id = str(item["id"])
        zip_path = args.out_dir / f"{effect_id}.zip"
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            if not names:
                raise RuntimeError(f"Empty zip: {zip_path}")
            prefix = f"{effect_id}/"
            if not all(n.startswith(prefix) for n in names):
                raise RuntimeError(f"Invalid root prefix in {zip_path}: {names[:3]}")
            if f"{prefix}effects.json" not in names:
                raise RuntimeError(f"Missing effects.json in {zip_path}")

    checksum_lines.sort(key=lambda line: line.split("  ", 1)[1])
    (args.out_dir / "SHA256SUMS.txt").write_text(
        "\n".join(checksum_lines) + "\n", encoding="utf-8"
    )

    out_manifest = {
        "version": raw.get("version", "1.0"),
        "release": args.release_tag,
        "effects": packed_entries,
    }
    args.manifest_out.parent.mkdir(parents=True, exist_ok=True)
    args.manifest_out.write_text(
        json.dumps(out_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    print(
        f"Packed {len(packed_entries)} effects ({total_files} inner files) -> "
        f"{total_bytes / (1024 * 1024):.2f} MB total; largest: {max_zip[1]} "
        f"({max_zip[0] / (1024 * 1024):.2f} MB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
