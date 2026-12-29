#!/usr/bin/env python3
"""Render @2x transparent RGBA alpha-mask thumbnails (352x44) for catalogue fonts.

Each font thumbnail renders the font's display name in its own canonical regular
upright face (setting wght=400 explicitly on variable fonts) using pure white
(#FFFFFF) glyphs over a transparent background:
  - Fixed 352x44 (@2x of 176x22) canvas so Flutter's BoxFit.contain +
    Alignment.centerLeft scales every row uniformly by height without width-based
    zooming differences between short names ('Lora') and long names ('Plus Jakarta Sans').
  - Optical cap-height normalization ('H' reference) + shared optical midline
    with automatic bounds clamping so script swashes, tall display faces, and
    compact sans faces align cleanly in MiniCut's EditorFontPicker.
  - 4x supersampled (1408x176 -> 352x44 Lanczos) lossless WebP encoding.
"""

from __future__ import annotations

import argparse
import io
import json
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SCRIPT_DIR = Path(__file__).resolve().parent

OUT_W = 352
OUT_H = 44
SS = 4
WORK_W = OUT_W * SS  # 1408
WORK_H = OUT_H * SS  # 176

# Target cap-height ('H') on the 4x (176px-high) canvas -> ~22.5px on 44px (@2x)
# -> ~10.2px cap-height (~14pt optical body size) inside a 20px picker row.
TARGET_CAP_H = 88.0
LEFT_PAD = 8       # 2px at 352x44
RIGHT_PAD = 24     # 6px at 352x44
VERT_PAD = 6       # 1.5px top/bottom safety margin at 352x44


def _pick_canonical_face(faces: list[dict]) -> dict:
    """Select the upright face closest to Regular (weight 400)."""
    upright = [f for f in faces if not f.get("italic", False)]
    pool = upright if upright else faces
    return min(
        pool,
        key=lambda f: (
            abs(int(f.get("weight", 400)) - 400),
            0 if int(f.get("weight", 400)) >= 400 else 1,
        ),
    )


def _load_pil_font(font_bytes: bytes, size: int, face: dict) -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(
        io.BytesIO(font_bytes),
        size=size,
        index=int(face.get("faceIndex", 0)),
    )
    # Explicitly pin variable fonts to wght=400 (clamped to axis bounds) so
    # variable fonts with a 100-Thin default instance never render as hairlines.
    try:
        axes = font.get_variation_axes()
    except Exception:
        axes = []
    if axes:
        values = []
        target_w = float(face.get("weight", 400))
        for ax in axes:
            name = ax.get("name", b"")
            if isinstance(name, bytes):
                name = name.decode("latin1", "replace")
            lo = float(ax["minimum"])
            hi = float(ax["maximum"])
            default = float(ax["default"])
            ax_key = name.strip().lower()
            if ax_key in ("weight", "wght"):
                values.append(max(lo, min(hi, target_w)))
            elif ax_key in ("width", "wdth") and lo <= 100.0 <= hi:
                values.append(100.0)
            elif ax_key in ("slant", "slnt") and lo <= 0.0 <= hi and not face.get("italic", False):
                values.append(0.0)
            else:
                values.append(max(lo, min(hi, default)))
        try:
            font.set_variation_by_axes(values)
        except Exception:
            pass
    return font


def render_font_thumbnail(font_bytes: bytes, face: dict, label: str) -> Image.Image:
    """Render label onto a 352x44 pure-white transparent RGBA Image."""
    ref_size = 120
    ref_font = _load_pil_font(font_bytes, ref_size, face)

    cap_bbox = ref_font.getbbox("H", anchor="ls")
    cap_h = max(1.0, float(cap_bbox[3] - cap_bbox[1]))
    x_bbox = ref_font.getbbox("x", anchor="ls")
    x_h = max(1.0, float(x_bbox[3] - x_bbox[1]))
    # Prevent tall calligraphic swashes on capital H from shrinking lowercase letters.
    optical_h = min(cap_h, x_h / 0.56)

    scale = TARGET_CAP_H / optical_h
    scaled_size = max(24, int(round(ref_size * scale)))

    # Refine size so full ink bounds fit comfortably inside [LEFT_PAD..WORK_W-RIGHT_PAD, VERT_PAD..WORK_H-VERT_PAD].
    max_w = WORK_W - LEFT_PAD - RIGHT_PAD
    max_h = WORK_H - 2 * VERT_PAD

    font = _load_pil_font(font_bytes, scaled_size, face)
    bbox = font.getbbox(label, anchor="ls")
    ink_w = max(1, bbox[2] - bbox[0])
    ink_h = max(1, bbox[3] - bbox[1])

    clamp = min(1.0, max_w / float(ink_w), max_h / float(ink_h))
    if clamp < 0.995:
        scaled_size = max(20, int(round(scaled_size * clamp)))
        font = _load_pil_font(font_bytes, scaled_size, face)
        bbox = font.getbbox(label, anchor="ls")

    # Align the optical midline of capital 'H' to WORK_H / 2, then clamp vertical ink bounds.
    h_bbox = font.getbbox("H", anchor="ls")
    h_mid = 0.5 * (h_bbox[1] + h_bbox[3])  # negative offset above baseline
    baseline_y = (WORK_H * 0.5) - h_mid

    top_y = baseline_y + bbox[1]
    bot_y = baseline_y + bbox[3]
    if top_y < VERT_PAD and bot_y > WORK_H - VERT_PAD:
        baseline_y += (WORK_H * 0.5) - 0.5 * (top_y + bot_y)
    elif top_y < VERT_PAD:
        baseline_y += VERT_PAD - top_y
    elif bot_y > WORK_H - VERT_PAD:
        baseline_y -= bot_y - (WORK_H - VERT_PAD)

    # Shift x so the leftmost ink pixel starts cleanly at LEFT_PAD (never clipping italic/script swashes).
    origin_x = LEFT_PAD - bbox[0]

    mask_hi = Image.new("L", (WORK_W, WORK_H), 0)
    draw = ImageDraw.Draw(mask_hi)
    draw.text((origin_x, baseline_y), label, fill=255, font=font, anchor="ls")

    mask_lo = mask_hi.resize((OUT_W, OUT_H), Image.Resampling.LANCZOS)
    peak = mask_lo.getextrema()[1]
    if 0 < peak < 230:
        gain = 240.0 / float(peak)
        mask_lo = mask_lo.point(lambda v: min(255, int(round(v * gain))))
    white = Image.new("L", (OUT_W, OUT_H), 255)
    return Image.merge("RGBA", (white, white, white, mask_lo))


def build_contact_sheet(
    rendered: list[tuple[str, str, int, Image.Image, int]],
    out_path: Path,
) -> None:
    """Build a side-by-side Dark Mode & Light Mode MiniCut EditorFontPicker preview sheet."""
    cols = 2  # Left = Dark Mode picker simulation, Right = Light Mode picker simulation
    per_col = (len(rendered) + 1) // 2

    # Simulate realistic @2x MiniCut EditorFontPicker rows (width 448px = 224*2, row 56px = 28*2).
    picker_w = 460
    row_h = 56
    pad = 28
    col_gap = 28
    header_h = 52

    panel_h = header_h + len(rendered) * row_h + 20
    sheet_w = pad * 2 + picker_w * 2 + col_gap
    sheet_h = pad * 2 + panel_h

    sheet = Image.new("RGBA", (sheet_w, sheet_h), (18, 20, 26, 255))
    draw = ImageDraw.Draw(sheet)

    themes = [
        ("MiniCut Dark Theme (BlendMode.srcIn)", (30, 33, 41, 255), (45, 50, 62, 255), (236, 240, 248), (138, 146, 164, 255)),
        ("MiniCut Light Theme (BlendMode.srcIn)", (248, 249, 252, 255), (226, 231, 240, 255), (24, 28, 36), (110, 118, 134, 255)),
    ]

    for t_idx, (title, bg, row_alt, fg_rgb, sub_rgba) in enumerate(themes):
        px = pad + t_idx * (picker_w + col_gap)
        py = pad
        draw.rounded_rectangle([px, py, px + picker_w, py + panel_h], radius=14, fill=bg, outline=row_alt, width=2)
        draw.text((px + 18, py + 16), title, fill=(*fg_rgb, 255))

        for idx, (fid, name, score, thumb, byte_sz) in enumerate(rendered):
            ry = py + header_h + idx * row_h
            if idx % 2 == 1:
                draw.rounded_rectangle([px + 8, ry + 2, px + picker_w - 8, ry + row_h - 2], radius=8, fill=row_alt)
            # Tint alpha mask with theme text color just like Flutter BlendMode.srcIn
            _, _, _, a = thumb.split()
            r_ch = Image.new("L", thumb.size, fg_rgb[0])
            g_ch = Image.new("L", thumb.size, fg_rgb[1])
            b_ch = Image.new("L", thumb.size, fg_rgb[2])
            tinted = Image.merge("RGBA", (r_ch, g_ch, b_ch, a))
            # Display at 40px height (20 logical px * 2x) -> 320x40
            disp = tinted.resize((320, 40), Image.Resampling.LANCZOS)
            sheet.alpha_composite(disp, (px + 24, ry + (row_h - 40) // 2))
            kb = f"{byte_sz / 1024:.1f}KB"
            draw.text((px + picker_w - 68, ry + 20), kb, fill=sub_rgba)

    sheet.convert("RGB").save(out_path, "PNG")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fonts-dir",
        type=Path,
        default=SCRIPT_DIR.parent / "assets" / "fonts",
        help="Path to assets/fonts directory",
    )
    parser.add_argument(
        "--contact-sheet",
        type=Path,
        default=None,
        help="Optional path to save Dark/Light Mode visual verification PNG",
    )
    parser.add_argument(
        "--bump-version",
        action="store_true",
        help="Increment each font entry's numeric version in manifest.json",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Render thumbnails without writing into assets/fonts/packages/",
    )
    args = parser.parse_args()

    manifest_path = args.fonts_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    rendered: list[tuple[str, str, int, Image.Image, int]] = []
    ordered_entries = sorted(
        manifest["fonts"],
        key=lambda e: (-int(e.get("score", 0)), str(e.get("name", "")).lower(), str(e["id"])),
    )

    for entry in ordered_entries:
        fid = str(entry["id"])
        name = str(entry["name"])
        score = int(entry.get("score", 0))
        pkg_dir = args.fonts_dir / "packages" / fid
        with zipfile.ZipFile(pkg_dir / "package.zip", "r") as zf:
            font_json = json.loads(zf.read("font.json").decode("utf-8"))
            face = _pick_canonical_face(font_json["faces"])
            font_bytes = zf.read(face["file"])

        thumb = render_font_thumbnail(font_bytes, face, name)
        buf = io.BytesIO()
        thumb.save(buf, format="WEBP", lossless=True, method=6)
        webp_bytes = buf.getvalue()

        if not args.dry_run:
            out_webp = pkg_dir / "thumbnail.webp"
            out_webp.write_bytes(webp_bytes)
            if args.bump_version:
                entry["version"] = int(entry["version"]) + 1
            print(f"Rendered {fid:20s} ({face['file']:34s}) -> {len(webp_bytes):5d} bytes")
        else:
            print(f"[dry-run] Rendered {fid:20s} ({face['file']:34s}) -> {len(webp_bytes):5d} bytes")

        rendered.append((fid, name, score, thumb, len(webp_bytes)))

    if not args.dry_run and args.bump_version:
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(f"Bumped versions in {manifest_path}")

    if args.contact_sheet is not None:
        args.contact_sheet.parent.mkdir(parents=True, exist_ok=True)
        build_contact_sheet(rendered, args.contact_sheet)
        print(f"Saved contact sheet -> {args.contact_sheet}")

    total_kb = sum(x[4] for x in rendered) / 1024.0
    print(f"Total: {len(rendered)} font thumbnails, {total_kb:.1f} KB ({total_kb / max(1, len(rendered)):.2f} KB avg)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
