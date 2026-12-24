#!/usr/bin/env python3
"""Render 16:9 (384x216) RGBA brush thumbnails via MC Engine 1.2.0 (ABI 5).

Each brush thumbnail displays:
  - The brush's actual MC-rendered stroke (width, opacity, cap, join, dashes,
    solid/gradient paint) framed cleanly on a 16:9 transparent RGBA canvas.
  - A crisp top-left tool badge distinguishing Pen (`control == "pen"`, cool
    blue pill + vector pen nib icon) from Freehand (`control == "freehand"`,
    warm amber pill + freehand pencil/brush icon) so users can tell drawing
    tools apart at a glance in the Draw gallery.
"""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from PIL import Image

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from render_transparent_previews import (  # noqa: E402
    encode_mc_wire,
    load_mc,
    render_thumbnail_frame,
)

OUT_W = 384
OUT_H = 216
RENDER_SCALE = 2
RENDER_W = OUT_W * RENDER_SCALE  # 768
RENDER_H = OUT_H * RENDER_SCALE  # 432

# MC Shape sequence in 16:9 matching horizontal brush coordinate scale.
SEQ_W = 800.0
SEQ_H = 450.0


def _adapt_stroke(stroke: dict, src_seq_w: float) -> dict:
    """Adapt a brush.json stroke into MC 1.2.0 canonical ShapeStroke JSON."""
    out = copy.deepcopy(stroke)
    # Keep gradient endpoints aligned with the rendered stroke span so
    # rainbow/sunset/ocean/aurora gradients show all stops vividly.
    if out.get("type") == "gradient":
        grad = out["gradient"]
        if grad.get("type") == "linear":
            grad["start"] = {"x": -220.0, "y": 0.0}
            grad["end"] = {"x": 270.0, "y": 0.0}
        elif grad.get("type") == "radial":
            scale = SEQ_W / max(1.0, src_seq_w)
            c = grad["center"]
            grad["center"] = {"x": c["x"] * scale, "y": c["y"] * scale}
            grad["radius"] = grad["radius"] * scale
    return out


def _pen_contour() -> dict:
    """Pen tool sample path: smooth Bezier arch + crisp corner peak + straight leg.

    Balanced across x in [-205, 255] so it feels optically centered inside the
    16:9 card while staying clear of both the top-left badge and bottom-right
    hover controls.
    """
    return {
        "id": "c0",
        "closed": False,
        "points": [
            {
                "id": "p0",
                "x": -205.0,
                "y": 122.0,
                "handleOut": {"x": 48.0, "y": -272.0},
            },
            {
                "id": "p1",
                "x": 72.0,
                "y": 114.0,
                "handleIn": {"x": -38.0, "y": -266.0},
            },
            {
                "id": "p2",
                "x": 252.0,
                "y": -104.0,
            },
        ],
    }


def _freehand_contour() -> dict:
    """Freehand tool sample path: organic hand-drawn S-wave."""
    return {
        "id": "c0",
        "closed": False,
        "points": [
            {
                "id": "p0",
                "x": -215.0,
                "y": 96.0,
                "handleOut": {"x": 42.0, "y": -218.0},
            },
            {
                "id": "p1",
                "x": 5.0,
                "y": 22.0,
                "handleIn": {"x": -52.0, "y": -186.0},
                "handleOut": {"x": 52.0, "y": 186.0},
            },
            {
                "id": "p2",
                "x": 262.0,
                "y": -78.0,
                "handleIn": {"x": -112.0, "y": 16.0},
            },
        ],
    }


def _build_mc_project(brush_json: dict) -> dict:
    control = brush_json["control"]
    src_w = float(brush_json["sequence"]["width"])
    stroke = _adapt_stroke(brush_json["stroke"], src_w)
    contour = _pen_contour() if control == "pen" else _freehand_contour()

    return {
        "sequence": {
            "width": RENDER_W,
            "height": RENDER_H,
            "fps": {"num": 30, "den": 1},
            "audioSampleRate": 48000,
        },
        "tracks": [
            {
                "id": "t-shape",
                "type": "shape",
                "clips": [
                    {
                        "id": "clip-brush",
                        "type": "shape",
                        "timeline": {
                            "start": {"value": 0, "timescale": 1000},
                            "duration": {"value": 1000, "timescale": 1000},
                        },
                        "shape": {
                            "sequence": {"width": SEQ_W, "height": SEQ_H},
                            "paths": [
                                {
                                    "id": "path-stroke",
                                    "type": "path",
                                    "visible": True,
                                    "contours": [contour],
                                    "fill": {
                                        "enabled": False,
                                        "type": "solid",
                                        "solid": {"color": "#000000"},
                                    },
                                    "stroke": stroke,
                                }
                            ],
                        },
                    }
                ],
            }
        ],
    }


def _badge_svg(control: str) -> str:
    """Crisp top-left tool badge SVG in 384x216 coordinates (rendered at 2x).

    - `pen`: Cool slate-blue pill + unmistakable vector Pen Nib icon.
    - `freehand`: Warm dark-amber pill + unmistakable Freehand Pencil/Brush
      icon drawing a small flowing curve.
    """
    if control == "pen":
        return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{OUT_W}" height="{OUT_H}" viewBox="0 0 {OUT_W} {OUT_H}">
  <g>
    <rect x="12" y="12" width="66" height="66" rx="16" fill="#132238" fill-opacity="0.92" stroke="#60A5FA" stroke-opacity="0.78" stroke-width="2.4"/>
    <g transform="translate(45, 45)">
      <path d="M 5 17 L 17 5 L 21 9 L 9 21 Z" fill="#93C5FD"/>
      <path d="M -18 -18 L 10 -8 L 15 4 L 4 15 L -8 10 Z" fill="#FFFFFF" stroke="#FFFFFF" stroke-width="1.2" stroke-linejoin="round"/>
      <line x1="-18" y1="-18" x2="-2" y2="-2" stroke="#132238" stroke-width="3.2" stroke-linecap="round"/>
      <circle cx="-1" cy="-1" r="4.6" fill="#132238"/>
    </g>
  </g>
</svg>"""
    else:
        return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{OUT_W}" height="{OUT_H}" viewBox="0 0 {OUT_W} {OUT_H}">
  <g>
    <rect x="12" y="12" width="66" height="66" rx="16" fill="#2A1E10" fill-opacity="0.92" stroke="#FBBF24" stroke-opacity="0.78" stroke-width="2.4"/>
    <g transform="translate(45, 45)">
      <path d="M -19 16 C -11 7, -3 22, 5 14 C 11 9, 15 13, 19 11" fill="none" stroke="#FBBF24" stroke-width="3.6" stroke-linecap="round"/>
      <g transform="translate(2, -4) rotate(-45)">
        <rect x="-12" y="-6.2" width="24" height="12.4" rx="2.8" fill="#FFFFFF"/>
        <rect x="6.5" y="-6.2" width="6.5" height="12.4" rx="2.2" fill="#FDE68A"/>
        <polygon points="-12,-6.2 -22,0 -12,6.2" fill="#FFFFFF"/>
        <polygon points="-18,-2.3 -22,0 -18,2.3" fill="#2A1E10"/>
      </g>
    </g>
  </g>
</svg>"""


def _render_svg_overlay(svg_text: str) -> Image.Image:
    with tempfile.NamedTemporaryFile(suffix=".svg", mode="w", encoding="utf-8", delete=False) as tf:
        tf.write(svg_text)
        svg_path = Path(tf.name)
    png_path = svg_path.with_suffix(".png")
    try:
        subprocess.run(
            ["rsvg-convert", "-w", str(RENDER_W), "-h", str(RENDER_H), str(svg_path), "-o", str(png_path)],
            check=True,
        )
        return Image.open(png_path).convert("RGBA")
    finally:
        svg_path.unlink(missing_ok=True)
        png_path.unlink(missing_ok=True)


def render_brush_thumbnail(lib, brush_json: dict) -> Image.Image:
    project = _build_mc_project(brush_json)
    wire = encode_mc_wire(project)
    stroke_img = render_thumbnail_frame(lib, wire, time_ms=0, extent=RENDER_W)
    if stroke_img.size != (RENDER_W, RENDER_H):
        stroke_img = stroke_img.resize((RENDER_W, RENDER_H), Image.Resampling.LANCZOS)
    badge_img = _render_svg_overlay(_badge_svg(brush_json["control"]))
    composed = Image.alpha_composite(stroke_img.convert("RGBA"), badge_img)
    return composed.resize((OUT_W, OUT_H), Image.Resampling.LANCZOS)


def build_contact_sheet(rendered: list[tuple[str, str, str, Image.Image]], out_path: Path) -> None:
    """Build a realistic 4x4 dark-mode MiniCut gallery preview sheet."""
    from PIL import ImageDraw

    cols = 4
    rows = (len(rendered) + cols - 1) // cols
    card_w, card_h = 192, 108  # 16:9 at 2x gallery card size
    label_h = 30
    gap = 16
    pad = 24
    sheet_w = pad * 2 + cols * card_w + (cols - 1) * gap
    sheet_h = pad * 2 + rows * (card_h + label_h) + (rows - 1) * gap

    sheet = Image.new("RGBA", (sheet_w, sheet_h), (24, 27, 34, 255))
    draw = ImageDraw.Draw(sheet)

    for idx, (bid, control, label, thumb) in enumerate(rendered):
        r, c = divmod(idx, cols)
        x = pad + c * (card_w + gap)
        y = pad + r * (card_h + label_h + gap)
        # Black preview card background matching MiniCut theme.palette.previewBackground
        draw.rounded_rectangle([x, y, x + card_w, y + card_h], radius=8, fill=(0, 0, 0, 255))
        scaled = thumb.resize((card_w, card_h), Image.Resampling.LANCZOS)
        sheet.alpha_composite(scaled, (x, y))
        tag = f"{label} [{control}]"
        draw.text((x + 4, y + card_h + 7), tag, fill=(210, 216, 226, 255))

    sheet.convert("RGB").save(out_path, "PNG")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--libmc",
        default="/home/vantu/Desktop/projects/cpp/mc/build/stage/linux-x64/lib/libmc.so",
        help="Path to MC 1.2.0 ABI 5 libmc.so",
    )
    parser.add_argument(
        "--brushes-dir",
        type=Path,
        default=SCRIPT_DIR.parent / "assets" / "brushes",
        help="Path to assets/brushes directory",
    )
    parser.add_argument(
        "--contact-sheet",
        type=Path,
        default=None,
        help="Optional path to save a 4x4 visual verification contact sheet PNG",
    )
    parser.add_argument(
        "--bump-version",
        action="store_true",
        help="Increment each brush entry's numeric version in manifest.json",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Render thumbnails and contact sheet without modifying assets/brushes/",
    )
    args = parser.parse_args()

    lib = load_mc(args.libmc)
    manifest_path = args.brushes_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    rendered: list[tuple[str, str, str, Image.Image]] = []
    for entry in manifest["brushes"]:
        bid = str(entry["id"])
        pkg_dir = args.brushes_dir / "packages" / bid
        with zipfile.ZipFile(pkg_dir / "package.zip", "r") as zf:
            brush_json = json.loads(zf.read("brush.json").decode("utf-8"))
        thumb = render_brush_thumbnail(lib, brush_json)
        vi_name = (entry.get("names") or {}).get("vi", entry["name"])
        rendered.append((bid, brush_json["control"], vi_name, thumb))

        if not args.dry_run:
            out_webp = pkg_dir / "thumbnail.webp"
            thumb.save(out_webp, "WEBP", lossless=False, quality=92, method=6)
            if args.bump_version:
                entry["version"] = int(entry["version"]) + 1
            print(f"Rendered {bid:16s} ({brush_json['control']:8s}) -> {out_webp.stat().st_size} bytes")
        else:
            print(f"[dry-run] Rendered {bid:16s} ({brush_json['control']:8s})")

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

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
