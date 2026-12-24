#!/usr/bin/env python3
"""Convert all UI thumbnail.* and preview.* files in minicut-assets to WebP
under assets/{effects,stickers,shapes,mattes,brushes}/packages/<id>/ and strip
explicit thumbnail/preview/package.path fields from manifest.json.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path

from PIL import Image

from webp_media import (
    PREVIEW_NAMES,
    THUMBNAIL_NAMES,
    convert_image_to_webp,
    parse_webp_animation_info,
)


def _convert_one(task: tuple[Path, Path]) -> tuple[str, int, int, bool]:
    src, dst = task
    orig_size = src.stat().st_size
    with Image.open(src) as orig:
        orig_size_xy = orig.size
        orig_frames = getattr(orig, "n_frames", 1)
        orig_total_ms = 0
        if orig_frames > 1:
            for idx in range(orig_frames):
                orig.seek(idx)
                dur = orig.info.get("duration")
                orig_total_ms += max(10, int(dur)) if dur else 40

    out_size = convert_image_to_webp(src, dst)

    # Verify the generated WebP opens cleanly and preserves dimensions & animation.
    data = dst.read_bytes()
    is_anim, _loop, durs = parse_webp_animation_info(data)
    with Image.open(dst) as conv:
        if conv.size != orig_size_xy:
            raise RuntimeError(
                f"Size mismatch for {src}: {orig_size_xy} != {conv.size}"
            )
    if orig_frames > 1:
        if not is_anim:
            # All frames might have been identical (collapsed to 1 static frame); verify.
            with Image.open(src) as orig:
                orig.seek(0)
                first = orig.convert("RGBA").tobytes()
                identical = True
                for idx in range(1, orig_frames):
                    orig.seek(idx)
                    if orig.convert("RGBA").tobytes() != first:
                        identical = False
                        break
                if not identical:
                    raise RuntimeError(
                        f"Animated source lost animation in {dst}"
                    )
        else:
            conv_total_ms = sum(durs)
            if abs(conv_total_ms - orig_total_ms) > max(50, orig_frames * 5):
                raise RuntimeError(
                    f"Duration mismatch for {dst}: orig={orig_total_ms}ms conv={conv_total_ms}ms"
                )

    if src.resolve() != dst.resolve():
        src.unlink()

    return (str(dst), orig_size, out_size, is_anim)


def main() -> int:
    repo_root = Path(__file__).resolve().parent.parent
    assets_root = repo_root / "assets"

    tasks: list[tuple[Path, Path]] = []
    manifest_updates: list[tuple[Path, dict]] = []

    for cat in ("effects", "stickers", "shapes", "mattes", "brushes"):
        cat_dir = assets_root / cat
        manifest_path = cat_dir / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for entry in manifest[cat]:
            pkg_dir = cat_dir / "packages" / str(entry["id"])
            if not pkg_dir.is_dir():
                raise RuntimeError(f"Missing package directory: {pkg_dir}")
            for names, target_name in (
                (THUMBNAIL_NAMES, "thumbnail.webp"),
                (PREVIEW_NAMES, "preview.webp"),
            ):
                for candidate in names:
                    src_path = pkg_dir / candidate
                    if not src_path.is_file():
                        continue
                    dst_path = pkg_dir / target_name
                    if src_path != dst_path:
                        tasks.append((src_path, dst_path))
                    break
            entry.pop("thumbnail", None)
            entry.pop("preview", None)
            if isinstance(entry.get("package"), dict):
                entry["package"].pop("path", None)
                entry["package"].pop("url", None)
        manifest_updates.append((manifest_path, manifest))

    total_orig = 0
    total_webp = 0
    anim_count = 0
    workers = max(1, min(os.cpu_count() or 4, 16))
    print(f"Converting {len(tasks)} UI image files to WebP using {workers} workers...")
    with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
        for i, (_dst, orig_sz, webp_sz, is_anim) in enumerate(
            pool.map(_convert_one, tasks, chunksize=8), start=1
        ):
            total_orig += orig_sz
            total_webp += webp_sz
            if is_anim:
                anim_count += 1
            if i % 200 == 0 or i == len(tasks):
                print(f"  progress: {i}/{len(tasks)}")

    for manifest_path, manifest in manifest_updates:
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    # Final verification: every package has WebP UI files and manifests omit path fields.
    non_webp_names = {
        name for name in (*THUMBNAIL_NAMES, *PREVIEW_NAMES) if not name.endswith(".webp")
    }
    for cat in ("effects", "stickers", "shapes", "mattes", "brushes"):
        cat_dir = assets_root / cat
        manifest = json.loads((cat_dir / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest[cat]:
            if "thumbnail" in entry or "preview" in entry:
                raise RuntimeError(f"Unexpected thumbnail/preview in {cat}/{entry['id']}")
            pkg = entry.get("package")
            if isinstance(pkg, dict) and ("path" in pkg or "url" in pkg):
                raise RuntimeError(f"Unexpected package.path in {cat}/{entry['id']}")
            pkg_dir = cat_dir / "packages" / str(entry["id"])
            if not (pkg_dir / "package.zip").is_file():
                raise RuntimeError(f"Missing package.zip in {pkg_dir}")
            for bad in non_webp_names:
                if (pkg_dir / bad).exists():
                    raise RuntimeError(f"Non-WebP UI file remains: {pkg_dir / bad}")

    saved_pct = (1.0 - total_webp / max(1, total_orig)) * 100.0 if total_orig else 0.0
    print(
        f"Done: {len(tasks)} files converted ({anim_count} animated WebP) | "
        f"{total_orig / (1024 * 1024):.2f} MB -> {total_webp / (1024 * 1024):.2f} MB "
        f"(-{saved_pct:.1f}%)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
