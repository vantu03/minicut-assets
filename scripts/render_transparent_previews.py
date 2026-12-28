#!/usr/bin/env python3
"""Render crisp, CapCut-style transparent RGBA WebP thumbnails and animated
hover previews for MiniCut text motions, captions, and shape motions using the
real MC native engine (libmc.so).

Output per effect under assets/effects/packages/<id>/:
  - thumbnail.webp  (384x216, transparent RGBA, lossless/high-quality static WebP)
  - preview.webp    (384x216, transparent RGBA, 24 fps animated WebP via MC WebP exporter)

Requires MC C ABI 5. The manifest is left untouched: clients resolve both files
by convention under packages/<id>/ and invalidate caches by the entry version.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import re
import math
import os
import struct
import sys
import tempfile
import threading
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from webp_media import _encode_static_webp, parse_webp_animation_info

DEFAULT_LIBMC = "/home/vantu/Desktop/projects/cpp/mc/build/linux-x64-release/bindings/c/libmc.so"
WIDTH = 384
HEIGHT = 216
FPS = 24

# Per-effect thumbnail hero timestamp overrides (exact milliseconds) so every
# thumbnail displays a crisp, large, unmistakable mid-action signature frame.
THUMBNAIL_TIME_OVERRIDES_MS: dict[str, int] = {
    # Captions (2000ms clips)
    "caption-highlight-box": 1450,
    "caption-word-highlight": 1450,
    "caption-word-pop": 1440,
    "caption-karaoke-sweep": 1220,
    "caption-karaoke-underline": 1220,
    "caption-word-reveal": 1080,
    "caption-one-word-punch": 1420,
    "caption-line-focus": 1600,
    "caption-hormozi-keyword": 1460,
    "caption-spring-bounce": 1415,
    "caption-comic-tilt": 1450,
    "caption-stack-pop": 1150,
    "caption-one-word-slam": 1400,
    "caption-marker-swipe": 1470,
    "caption-pill-wipe": 1450,
    "caption-outline-trace": 1450,
    "caption-gradient-pill": 1460,
    "caption-double-bar": 1460,
    "caption-3d-flip-up": 1565,
    "caption-3d-swing-y": 1365,
    "caption-elastic-track": 1060,
    "caption-wave-ripple": 1100,
    "caption-slide-curtain": 1535,
    "caption-focus-blur": 1480,
    "caption-rgb-glitch": 1420,
    "caption-neon-sweep": 1250,
    "caption-gold-shimmer": 1480,
    "caption-strike-read": 1620,
    "caption-3d-cube-roll": 1380,
    "caption-3d-extrude-pop": 1460,
    "caption-3d-tilt-card": 1450,
    "caption-3d-drop-bounce": 1545,
    "caption-3d-carousel-word": 1365,
    "caption-chrome-bevel": 1500,
    "caption-vhs-retro": 1500,
    "caption-neon-pink-box": 1500,
    "caption-ribbon-banner": 1440,
    "caption-underline-glow": 1660,
    "caption-dashed-frame": 1500,
    "caption-keyword-pill": 1460,
    "caption-two-line-karaoke": 1620,
    "caption-rainbow-active": 1500,
    "caption-fire-word": 1500,
    "caption-ice-frost": 1500,
    "caption-comic-halftone": 1440,
    "caption-type-jump": 1600,
    "caption-ghost-trail": 1500,
    "caption-shadow-lift": 1520,
    "text-3d-cube-roll-in": 120,
    "text-3d-windmill-in": 460,
    "text-3d-z-fly-in": 440,
    "text-3d-book-open-in": 440,
    "text-3d-skew-slam-in": 210,
    "text-3d-orbit-in": 110,
    "text-vertical-split-in": 320,
    "text-diagonal-wipe-in": 300,
    "text-iris-circle-in": 240,
    "text-pixel-assemble-in": 440,
    "text-slice-merge-in": 140,
    "text-blinds-in": 250,
    "text-elastic-stretch-in": 110,
    "text-whip-up-in": 480,
    "text-type-bounce-in": 460,
    "text-ink-bleed-in": 440,
    "text-flash-white-in": 220,
    "text-shake-slam-in": 340,
    "text-wave-unroll-in": 440,
    "text-crt-turnon-in": 460,
    "text-3d-cube-roll-out": 980,
    "text-3d-windmill-out": 1020,
    "text-3d-z-recede-out": 1040,
    "text-3d-book-close-out": 1040,
    "text-3d-tumble-out": 1040,
    "text-3d-orbit-out": 1020,
    "text-vertical-split-out": 1040,
    "text-diagonal-wipe-out": 840,
    "text-iris-close-out": 900,
    "text-blinds-out": 1020,
    "text-elastic-snap-out": 1220,
    "text-whip-down-out": 1080,
    "text-whip-left-out": 1080,
    "text-ink-evaporate-out": 1020,
    "text-flash-burn-out": 1000,
    "text-crt-turnoff-out": 840,
    "text-domino-fall-out": 1020,
    "text-scatter-up-out": 1020,
    "text-reverse-type-out": 1020,
    "text-ripple-vanish-out": 1040,
    "text-loop-3d-spin-y": 300,
    "text-loop-3d-flip-x": 420,
    "text-loop-3d-extrude-pulse": 400,
    "text-loop-3d-seesaw": 120,
    "text-loop-3d-domino-wave": 420,
    "text-loop-chrome-shine": 620,
    "text-loop-vhs-tape": 420,
    "text-loop-aurora-glow": 560,
    "text-loop-cyber-strobe": 340,
    "text-loop-comic-bounce": 300,
    "text-loop-matrix-green": 420,
    "text-loop-lava-heat": 480,
    "text-loop-ice-crystal": 520,
    "text-loop-prism-chromatic": 700,
    "text-loop-rubber-band": 168,
    "text-loop-type-wave-color": 420,
    "text-loop-orbit-halo": 500,
    "text-loop-jitter-glitch": 260,
    "text-loop-breathing-blur": 720,
    "text-loop-double-vision": 325,
    "caption-liquid-glass": 1480,
    "caption-paper-cutout": 1480,
    "caption-redacted-reveal": 820,
    "caption-outline-fill": 820,
    "caption-brutalist-invert": 1480,
    "caption-hud-brackets": 1480,
    "caption-y2k-iridescent": 1480,
    "caption-submagic-pop": 1620,
    "caption-bento-pill": 1480,
    "caption-thermal-word": 1480,
    "caption-led-matrix": 1620,
    "caption-stopmotion-12fps": 1420,
    "caption-vintage-8mm": 1480,
    "caption-anime-slash": 1460,
    "caption-split-stack": 1480,
    "caption-blueprint-cad": 1480,
    "caption-pastel-sticker": 1620,
    "caption-quote-bar": 1620,
    "caption-glass-blur-word": 820,
    "caption-news-ticker": 1480,
    "text-apple-blur-in": 340,
    "text-outline-fill-in": 560,
    "text-redacted-in": 480,
    "text-letterbox-in": 320,
    "text-3d-hinge-top-in": 120,
    "text-3d-helix-in": 440,
    "text-3d-card-deck-in": 440,
    "text-12fps-stopmotion-in": 300,
    "text-beat-punch-in": 260,
    "text-anime-slash-in": 240,
    "text-liquid-glass-in": 300,
    "text-film-burn-in": 320,
    "text-thermal-scan-in": 540,
    "text-hud-lock-in": 340,
    "text-brutalist-cut-in": 340,
    "text-y2k-chrome-in": 280,
    "text-staircase-in": 440,
    "text-squeeze-open-in": 120,
    "text-echo-converge-in": 260,
    "text-led-boot-in": 460,
    "text-apple-blur-out": 1100,
    "text-fill-outline-out": 920,
    "text-redacted-out": 720,
    "text-letterbox-out": 960,
    "text-3d-hinge-top-out": 1040,
    "text-3d-helix-out": 980,
    "text-3d-card-deck-out": 860,
    "text-12fps-stopmotion-out": 960,
    "text-beat-drop-out": 960,
    "text-anime-slash-out": 960,
    "text-liquid-glass-out": 960,
    "text-film-burn-out": 960,
    "text-thermal-cool-out": 870,
    "text-hud-shutdown-out": 870,
    "text-brutalist-cut-out": 760,
    "text-y2k-chrome-out": 940,
    "text-staircase-out": 980,
    "text-squeeze-shut-out": 1240,
    "text-echo-split-out": 960,
    "text-led-poweroff-out": 960,
    "text-loop-liquid-glass": 560,
    "text-loop-y2k-oil": 460,
    "text-loop-thermal": 480,
    "text-loop-led-board": 440,
    "text-loop-hollow-neon": 600,
    "text-loop-3-layer-echo": 320,
    "text-loop-12fps-paper": 260,
    "text-loop-8mm-projector": 420,
    "text-loop-brutalist-strobe": 260,
    "text-loop-blueprint": 520,
    "text-loop-kinetic-width": 780,
    "text-loop-3d-carousel-chars": 420,
    "text-loop-3d-wave-tilt": 624,
    "text-loop-3d-card-float": 936,
    "text-loop-anime-aura": 400,
    "text-loop-pastel-dream": 360,
    "text-loop-sunset-vapor": 500,
    "text-loop-rgb-scan": 700,
    "text-loop-type-bounce-loop": 456,
    "text-loop-ink-shimmer": 420,
    # Text motions — tailored mid-action hero timestamps
    "text-typewriter-in": 380,
    "text-flip-verbatim": 440,
    "text-drop-letter": 102,
    "text-spring-twist": 440,
    "text-elastic-unfold": 500,
    "text-stellar-curve": 229,
    "text-neon-fade": 272,
    "text-neon-arrow": 374,
    "text-fade-out": 850,
    "text-typewriter-out": 1100,
    "text-circle-implode-out": 1220,
    "text-snake-2": 720,
    "text-script-loop": 300,
    "text-led-pixel": 500,
    "text-ode-to-joy": 323,
    "text-surprise-jump": 323,
    "text-neon-spasm": 102,
    "text-smooth-tempo": 229,
    "text-fast-landing": 229,
    "text-letter-fade-in": 400,
    "text-letter-pop-in": 527,
    "text-circle-text": 460,
    "text-popup-queue": 374,
    "text-pink-beep-in": 380,
    "text-lime-bling": 425,
    "text-fiery-lotus": 102,
    "text-focus-fade-in": 187,
    "text-gradual-approach": 272,
    "text-windy-spark": 820,
    "text-fluid-scatter": 797,
    "text-square-eraser": 820,
    "text-flame-swirl-out": 910,
    "text-gold-burst-exit": 797,
    "text-slide-up-reveal": 240,
    "text-slide-down-reveal": 200,
    "text-wipe-left-in": 170,
    "text-center-split-in": 120,
    "text-slam-zoom-in": 150,
    "text-elastic-bounce-in": 420,
    "text-3d-flip-x-in": 480,
    "text-3d-door-open": 160,
    "text-letter-rain-in": 320,
    "text-center-bloom-in": 320,
    "text-tracking-compress-in": 170,
    "text-whip-left-in": 525,
    "text-rgb-glitch-in": 120,
    "text-blur-zoom-in": 170,
    "text-wave-cascade-in": 320,
    "text-spiral-gather-in": 500,
    "text-pendulum-in": 380,
    "text-neon-ignite-in": 120,
    "text-prism-shine-in": 440,
    "text-reverse-domino-in": 500,
    "text-slide-down-out": 1135,
    "text-slide-up-out": 1175,
    "text-wipe-right-out": 1280,
    "text-center-close-out": 1280,
    "text-pop-shrink-out": 1060,
    "text-zoom-fly-out": 1100,
    "text-3d-flip-out": 1040,
    "text-3d-door-close-out": 1280,
    "text-gravity-drop-out": 1220,
    "text-radial-explode-out": 1100,
    "text-tracking-disperse-out": 1120,
    "text-whip-right-out": 1040,
    "text-rgb-glitch-out": 1280,
    "text-blur-dissolve-out": 1160,
    "text-vapor-rise-out": 960,
    "text-spiral-vortex-out": 960,
    "text-neon-poweroff-out": 780,
    "text-pixel-dissolve-out": 960,
    "text-squash-flat-out": 1220,
    "text-slice-split-out": 1300,
    "text-loop-bounce-wave": 440,
    "text-loop-heartbeat": 168,
    "text-loop-float": 832,
    "text-loop-hand-jitter": 240,
    "text-loop-pendulum": 728,
    "text-loop-wobble": 800,
    "text-loop-3d-flip-wave": 312,
    "text-loop-3d-tilt-rock": 700,
    "text-loop-tracking-breathe": 640,
    "text-loop-rainbow-wave": 280,
    "text-loop-neon-flicker": 456,
    "text-loop-rgb-glitch": 624,
    "text-loop-gold-glint": 1176,
    "text-loop-spotlight-scan": 680,
    "text-loop-hologram": 112,
    "text-loop-liquid-ripple": 1064,
    "text-loop-fire-glow": 168,
    "text-loop-type-cursor": 456,
    "text-loop-shake-alert": 168,
    "text-loop-echo-ghost": 912,
    # Shape motions — tuned mid-action hero timestamps (no awkward edge clipping)
    "shape-slide-up-in": 525,
    "shape-bouncy-entrance": 545,
    "shape-spiral": 650,
    "shape-vrille": 560,
    "shape-slide-up-out": 635,
    "shape-slide-down-out": 645,
    "shape-pulse": 240,
    "shape-wipe-up-in": 280,
    "shape-wipe-down-in": 280,
    "shape-wipe-left-in": 280,
    "shape-wipe-right-in": 280,
    "shape-dissolve-in": 280,
    "shape-spin-out-1": 550,
    "shape-spin-out-2": 550,
    "shape-circle-close": 650,
    "shape-clockwise-washer-out": 650,
    "shape-anticlockwise-washer-out": 650,
    "shape-dissolve-out": 680,
    "shape-wipe-up-out": 680,
    "shape-wipe-down-out": 680,
    "shape-wipe-left-out": 680,
    "shape-wipe-right-out": 680,
    "shape-flip-2": 768,
    "shape-glow-disruption": 624,
    "shape-glitch": 504,
}


def encode_mc_wire(value) -> bytes:
    out = bytearray(b"MCW\x01")

    def write(v):
        if v is None:
            out.append(0)
        elif isinstance(v, bool):
            out.append(2 if v else 1)
        elif isinstance(v, int):
            out.append(3)
            out.extend(struct.pack("<q", v))
        elif isinstance(v, float):
            out.append(4)
            out.extend(struct.pack("<d", v))
        elif isinstance(v, str):
            b = v.encode("utf-8")
            out.append(5)
            out.extend(struct.pack("<I", len(b)))
            out.extend(b)
        elif isinstance(v, (bytes, bytearray)):
            out.append(6)
            out.extend(struct.pack("<I", len(v)))
            out.extend(v)
        elif isinstance(v, list):
            out.append(7)
            out.extend(struct.pack("<I", len(v)))
            for item in v:
                write(item)
        elif isinstance(v, dict):
            out.append(8)
            out.extend(struct.pack("<I", len(v)))
            for k, val in v.items():
                kb = str(k).encode("utf-8")
                out.extend(struct.pack("<I", len(kb)))
                out.extend(kb)
                write(val)
        else:
            raise TypeError(f"Unsupported MC wire type: {type(v)}")

    write(value)
    return bytes(out)


MC_C_ABI_VERSION = 5
MC_VIDEO_PRESET_BALANCED = 1


class McTime(ctypes.Structure):
    _fields_ = [("value", ctypes.c_int64), ("timescale", ctypes.c_int64)]


class McExportOutput(ctypes.Structure):
    _fields_ = [
        ("format", ctypes.c_int32),
        ("video_codec", ctypes.c_int32),
        ("audio_codec", ctypes.c_int32),
        ("utf8_path", ctypes.c_char_p),
        ("width", ctypes.c_int32),
        ("height", ctypes.c_int32),
        ("fps_num", ctypes.c_int32),
        ("fps_den", ctypes.c_int32),
        ("sample_rate", ctypes.c_int32),
        ("channels", ctypes.c_int32),
        ("video_bitrate", ctypes.c_int64),
        ("audio_bitrate", ctypes.c_int64),
        ("gif_loop", ctypes.c_int32),
        ("gif_palette_colors", ctypes.c_int32),
        ("video_preset", ctypes.c_int32),
        ("hardware_mode", ctypes.c_int32),
        ("video_encoder", ctypes.c_char_p),
        ("metadata", ctypes.c_void_p),
        ("metadata_count", ctypes.c_size_t),
        ("has_background", ctypes.c_int32),
        ("background_argb", ctypes.c_uint32),
        ("color_space", ctypes.c_int32),
    ]


class McExportEvent(ctypes.Structure):
    _fields_ = [
        ("kind", ctypes.c_int32),
        ("progress", ctypes.c_double),
        ("error_message", ctypes.c_char_p),
        ("published_files", ctypes.c_void_p),
        ("published_file_count", ctypes.c_size_t),
        ("file_results", ctypes.c_void_p),
        ("file_result_count", ctypes.c_size_t),
        ("video_codec", ctypes.c_int32),
        ("audio_codec", ctypes.c_int32),
        ("video_encoder", ctypes.c_char_p),
        ("audio_encoder", ctypes.c_char_p),
        ("hardware_encode_fallback_reason", ctypes.c_char_p),
        ("hardware_encoding", ctypes.c_int32),
        ("gpu_input", ctypes.c_int32),
        ("stream_copied", ctypes.c_int32),
        ("audio_stream_copied", ctypes.c_int32),
        ("stream_copied_video_frames", ctypes.c_int64),
        ("parallel_segments", ctypes.c_uint32),
    ]


MC_EXPORT_CB = ctypes.CFUNCTYPE(None, ctypes.POINTER(McExportEvent), ctypes.c_void_p)
MC_THUMB_CB = ctypes.CFUNCTYPE(
    None,
    ctypes.c_int64,
    ctypes.c_int64,
    ctypes.c_int32,
    ctypes.c_int32,
    ctypes.c_int64,
    ctypes.POINTER(ctypes.c_uint8),
)


def load_mc(lib_path: str):
    lib = ctypes.CDLL(lib_path)
    lib.mc_abi_version.restype = ctypes.c_uint32
    abi = lib.mc_abi_version()
    if abi != MC_C_ABI_VERSION:
        raise RuntimeError(f"{lib_path} has MC C ABI {abi}; this script requires ABI {MC_C_ABI_VERSION}")
    lib.mc_error.restype = ctypes.c_char_p
    lib.mc_export_event_release.argtypes = [ctypes.POINTER(McExportEvent)]
    lib.mc_export_start.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(McExportOutput),
        ctypes.c_size_t,
        ctypes.c_int32,
        MC_EXPORT_CB,
        ctypes.c_void_p,
    ]
    lib.mc_export_start.restype = ctypes.c_void_p
    lib.mc_export_release.argtypes = [ctypes.c_void_p]
    lib.mc_project_thumbnails.argtypes = [
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.POINTER(McTime),
        ctypes.c_int64,
        ctypes.c_int32,
        ctypes.c_int32,
        ctypes.c_void_p,
        MC_THUMB_CB,
    ]
    lib.mc_project_thumbnails.restype = ctypes.c_int32
    return lib


def export_animated_webp(
    lib,
    wire: bytes,
    out_path: Path,
    width: int = WIDTH,
    height: int = HEIGHT,
    fps: int = FPS,
    preset: int = MC_VIDEO_PRESET_BALANCED,
) -> None:
    if out_path.exists():
        out_path.unlink()
    out = McExportOutput()
    out.format = 12  # MC_EXPORT_FORMAT_WEBP
    out.video_codec = 9  # MC_VIDEO_CODEC_WEBP
    out.audio_codec = 0
    out.utf8_path = str(out_path).encode("utf-8")
    out.width = width
    out.height = height
    out.fps_num = fps
    out.fps_den = 1
    out.sample_rate = 48000
    out.channels = 2
    out.video_bitrate = 0
    out.audio_bitrate = 0
    out.gif_loop = 0
    out.gif_palette_colors = 256
    out.video_preset = preset
    out.hardware_mode = 0
    out.video_encoder = None
    out.metadata = None
    out.metadata_count = 0
    out.has_background = 1
    out.background_argb = 0x00000000  # 100% transparent RGBA
    out.color_space = 0  # inherit the project sequence (Rec. 709)

    done = threading.Event()
    result: dict[str, object] = {"ok": False, "error": None}

    @MC_EXPORT_CB
    def cb(ev_ptr, _user):
        ev = ev_ptr.contents
        if ev.kind == 2:
            result["ok"] = True
        elif ev.kind == 4:
            result["error"] = (
                ev.error_message.decode("utf-8", "replace")
                if ev.error_message
                else "export failed"
            )
        elif ev.kind == 5:
            done.set()
        lib.mc_export_event_release(ev_ptr)

    job = lib.mc_export_start(
        wire,
        len(wire),
        ctypes.byref(out),
        1,
        1,  # MC_HW_DECODE_PREFERRED (enables GPU OpenGL text/shader pipeline)
        cb,
        None,
    )
    if not job:
        err = lib.mc_error()
        raise RuntimeError(
            f"mc_export_start returned NULL: {err.decode('utf-8', 'replace') if err else ''}"
        )
    if not done.wait(timeout=60):
        raise RuntimeError(f"mc_export_start timed out for {out_path}")
    lib.mc_export_release(job)
    if not result["ok"]:
        raise RuntimeError(f"Export failed for {out_path}: {result['error']}")


def render_thumbnail_frame(lib, wire: bytes, time_ms: int, extent: int = WIDTH) -> Image.Image:
    times = (McTime * 1)(McTime(time_ms, 1000))
    captured: list[Image.Image] = []

    @MC_THUMB_CB
    def cb(_val, _ts, w, h, stride, ptr):
        raw = ctypes.string_at(ptr, h * stride)
        im = Image.frombytes("RGBA", (w, h), raw, "raw", "RGBA", stride, 1)
        captured.append(im.copy())

    status = lib.mc_project_thumbnails(wire, len(wire), times, 1, extent, 1, None, cb)
    if status != 0 or not captured:
        err = lib.mc_error()
        raise RuntimeError(
            f"mc_project_thumbnails failed (status={status}): {err.decode('utf-8', 'replace') if err else ''}"
        )
    return captured[0]


def load_effect_entry(
    effects_root: Path,
    eid: str,
    extract_dir: Path,
) -> tuple[dict, dict[str, str]]:
    zp = effects_root / "packages" / eid / "package.zip"
    with zipfile.ZipFile(zp) as zf:
        zf.extractall(extract_dir)
    ej = json.loads((extract_dir / "effects.json").read_text(encoding="utf-8"))
    effect_models: dict[str, str] = {}
    graph = ej.get("graph", {})
    for asset in graph.get("assets", []):
        resolved_path = None
        if "path" in asset and asset["path"]:
            resolved_path = str((extract_dir / asset["path"]).resolve())
            asset["path"] = resolved_path
        model_id = asset.get("modelId")
        if isinstance(model_id, str) and model_id and resolved_path:
            effect_models[model_id] = resolved_path
        for page in asset.get("atlasPages", []):
            if "path" in page and page["path"]:
                page["path"] = str((extract_dir / page["path"]).resolve())
    ej["id"] = eid
    return ej, effect_models


def make_star_points(outer_r: float, inner_r: float) -> list[dict]:
    pts = []
    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        r = outer_r if i % 2 == 0 else inner_r
        pts.append(
            {
                "id": f"pt-{i}",
                "x": r * math.cos(angle),
                "y": r * math.sin(angle),
            }
        )
    return pts


def build_effect_graph(
    eid: str,
    etype: str,
    escope: str,
    effect_pkg: dict,
    effect_models: dict[str, str] | None = None,
    width: int = WIDTH,
    height: int = HEIGHT,
    fps: int = FPS,
) -> tuple[dict, int, int]:
    """Return `(graph_dict, clip_duration_ms, default_thumb_time_ms)`."""
    pb_dur = effect_pkg.get("playback", {}).get("duration", {"value": 800, "timescale": 1000})
    pb_ms = int(round(pb_dur["value"] * 1000.0 / pb_dur["timescale"]))

    if etype == "caption":
        clip_ms = 2000
        line_spacing = 1.05
        # --- WAVE01 CAPTION DICT BEGIN ---
        _w01_cap = {'caption-word-highlight': ('HIGHLIGHT\nTHIS WORD', 66.0, None), 'caption-word-pop': ('POP IT\nUP NOW!', 66.0, None), 'caption-highlight-box': ('PURPLE\nBOX POP', 70.0, None), 'caption-karaoke-sweep': ('SING NOW\nWITH ME!', 60.0, None), 'caption-karaoke-underline': ('READ IT\nOUT LOUD', 60.0, None), 'caption-word-reveal': ('ONE TWO\nTHREE GO!', 66.0, None), 'caption-one-word-punch': ('BOOM! POW! NOW!', 86.0, None), 'caption-line-focus': ('FOCUS ON\nTHIS LINE', 72.0, None), 'caption-hormozi-keyword': ('GO 10X\nVIRAL!', 72.0, 2), 'caption-spring-bounce': ('BOUNCE\nUP HIGH!', 70.0, None), 'caption-comic-tilt': ('COMIC\nPOP!', 72.0, None), 'caption-stack-pop': ('STACK UP\n123 GO!', 66.0, None), 'caption-one-word-slam': ('HIT! GO! SLAM!', 86.0, None), 'caption-marker-swipe': ('MARK KEY\nPOINTS!', 62.0, None), 'caption-pill-wipe': ('SWIPE\nPILL TAG', 70.0, None), 'caption-outline-trace': ('TRACE\nTHIS BOX', 70.0, None), 'caption-gradient-pill': ('CYBER\nPILL 26', 72.0, None), 'caption-double-bar': ('BRACKET\nBARS ON', 70.0, None), 'caption-3d-flip-up': ('FLIP UP\n3D NOW!', 68.0, None), 'caption-3d-swing-y': ('SWING 3D\nCARD!', 64.0, None), 'caption-elastic-track': ('STRETCH\nWIDE!', 68.0, None), 'caption-wave-ripple': ('WAVE UP\n123 GO', 60.0, None), 'caption-slide-curtain': ('SLIDE IN\nOPEN NOW', 64.0, None), 'caption-focus-blur': ('FOCUS IN\nSHARP!', 72.0, None), 'caption-rgb-glitch': ('GLITCH\nRGB 99', 72.0, None), 'caption-neon-sweep': ('NEON ON\nSWEEP!', 64.0, None), 'caption-gold-shimmer': ('GOLD UP\nSHINE!', 66.0, None), 'caption-strike-read': ('DONE TASK\nNEXT UP', 64.0, None)}
        # --- WAVE01 CAPTION DICT END ---
        # --- WAVE3 CAPTION DICT BEGIN ---
        _w3_cap = {'caption-liquid-glass': ('APPLE\nLIQUID UI', 68.0, None), 'caption-paper-cutout': ('VOX NEWS\nREPORT!', 68.0, None), 'caption-redacted-reveal': ('TOP\nSECRET 01', 68.0, None), 'caption-outline-fill': ('WATCH\nTHIS 123', 70.0, None), 'caption-brutalist-invert': ('RAW\nTRUTH 26', 70.0, None), 'caption-hud-brackets': ('LOCK ON\nTARGET!', 68.0, None), 'caption-y2k-iridescent': ('Y2K VIBE\n2026', 70.0, None), 'caption-submagic-pop': ('MAKE IT\n10X BIG!', 68.0, 3), 'caption-bento-pill': ('STEP 01\nFOCUS!', 72.0, None), 'caption-thermal-word': ('HEAT UP\n100C!', 70.0, None), 'caption-led-matrix': ('LIVE ON\nSTAGE 99', 64.0, None), 'caption-stopmotion-12fps': ('HAND\nCRAFT 12', 68.0, None), 'caption-vintage-8mm': ('SUMMER\nFILM 8MM', 68.0, None), 'caption-anime-slash': ('SLASH! POWER! MAX!', 66.0, None), 'caption-split-stack': ('DROP BEAT 2026', 84.0, None), 'caption-blueprint-cad': ('DESIGN\nSPEC 01', 68.0, None), 'caption-pastel-sticker': ('SO CUTE\nVLOG 01', 68.0, None), 'caption-quote-bar': ('KEY IDEA\nPOINT 1', 68.0, None), 'caption-glass-blur-word': ('STAY\nSHARP 26', 70.0, None), 'caption-news-ticker': ('BREAKING\nALERT 26', 66.0, None)}
        # --- WAVE3 CAPTION DICT END ---
        # --- WAVE2 CAPTION TEXT BEGIN ---
        _w2_cap = {'caption-3d-cube-roll': ('ROLL 3D CUBE', 96.0, None), 'caption-3d-extrude-pop': ('3D POP\nSTYLE', 76.0, None), 'caption-3d-tilt-card': ('TILT 3D\nCARD', 76.0, None), 'caption-3d-drop-bounce': ('DROP IN\n123 GO!', 72.0, None), 'caption-3d-carousel-word': ('SPIN 3D 123', 96.0, None), 'caption-chrome-bevel': ('CHROME\nSHINE 3D', 68.0, None), 'caption-vhs-retro': ('RETRO 98\nVHS', 72.0, None), 'caption-neon-pink-box': ('NEON\nGLOW BOX', 68.0, None), 'caption-ribbon-banner': ('LIVE NOW\nBREAKING', 62.0, None), 'caption-underline-glow': ('STEP ONE\nSTEP TWO', 66.0, None), 'caption-dashed-frame': ('FRAME\nTHIS ONE', 68.0, None), 'caption-keyword-pill': ('MAKE IT\nVIRAL!', 74.0, 2), 'caption-two-line-karaoke': ('LINE ONE\nLINE TWO', 66.0, None), 'caption-rainbow-active': ('COLOR\nPOP 123', 70.0, None), 'caption-fire-word': ('FIRE UP\nBURN!', 74.0, None), 'caption-ice-frost': ('ICE COLD\nFROST', 68.0, None), 'caption-comic-halftone': ('POW! ZAP! BOOM!', 92.0, None), 'caption-type-jump': ('HELLO\n1 2 3!', 72.0, None), 'caption-ghost-trail': ('FAST\nECHO 3D', 72.0, None), 'caption-shadow-lift': ('LIFT UP\nHIGH!', 74.0, None)}
        if eid in _w2_cap:
            content, font_size, _kw_idx = _w2_cap[eid]
            _toks = [(m.start(), m.end() - m.start()) for m in re.finditer(r'\S+', content)]
            _step = clip_ms // max(len(_toks), 1)
            words = []
            for _i, (_st, _ln) in enumerate(_toks):
                _off = _i * _step
                _dur = (clip_ms - _off) if _i == len(_toks) - 1 else _step
                _w = {'start': _st, 'length': _ln, 'offset': {'value': _off, 'timescale': 1000}, 'duration': {'value': _dur, 'timescale': 1000}}
                if _kw_idx is not None and _i == _kw_idx:
                    _w['keyword'] = True
                words.append(_w)
        # --- WAVE3 CAPTION BRANCH BEGIN ---
        elif eid in _w3_cap:
            content, font_size, _kw_idx = _w3_cap[eid]
            _toks = [(m.start(), m.end() - m.start()) for m in re.finditer(r'\S+', content)]
            _step = clip_ms // max(len(_toks), 1)
            words = []
            for _i, (_st, _ln) in enumerate(_toks):
                _off = _i * _step
                _dur = (clip_ms - _off) if _i == len(_toks) - 1 else _step
                _w = {'start': _st, 'length': _ln, 'offset': {'value': _off, 'timescale': 1000}, 'duration': {'value': _dur, 'timescale': 1000}}
                if _kw_idx is not None and _i == _kw_idx:
                    _w['keyword'] = True
                words.append(_w)
        # --- WAVE3 CAPTION BRANCH END ---
        # --- WAVE01 CAPTION BRANCH BEGIN ---
        elif eid in _w01_cap:
            content, font_size, _kw_idx = _w01_cap[eid]
            _toks = [(m.start(), m.end() - m.start()) for m in re.finditer(r'\S+', content)]
            _step = clip_ms // max(len(_toks), 1)
            words = []
            for _i, (_st, _ln) in enumerate(_toks):
                _off = _i * _step
                _dur = (clip_ms - _off) if _i == len(_toks) - 1 else _step
                _w = {'start': _st, 'length': _ln, 'offset': {'value': _off, 'timescale': 1000}, 'duration': {'value': _dur, 'timescale': 1000}}
                if _kw_idx is not None and _i == _kw_idx:
                    _w['keyword'] = True
                words.append(_w)
        # --- WAVE01 CAPTION BRANCH END ---
        elif eid == "caption-line-focus":
        # --- WAVE2 CAPTION TEXT END ---
            content = "Make it\npop now"
            words = [
                {"start": 0, "length": 4, "offset": {"value": 0, "timescale": 1000}, "duration": {"value": 500, "timescale": 1000}},
                {"start": 5, "length": 2, "offset": {"value": 500, "timescale": 1000}, "duration": {"value": 500, "timescale": 1000}},
                {"start": 8, "length": 3, "offset": {"value": 1000, "timescale": 1000}, "duration": {"value": 500, "timescale": 1000}},
                {"start": 12, "length": 3, "offset": {"value": 1500, "timescale": 1000}, "duration": {"value": 500, "timescale": 1000}},
            ]
            font_size = 88.0
        elif eid in ("caption-one-word-punch", "caption-one-word-slam"):
            content = "POP IT NOW"
            words = [
                {"start": 0, "length": 3, "offset": {"value": 0, "timescale": 1000}, "duration": {"value": 650, "timescale": 1000}},
                {"start": 4, "length": 2, "offset": {"value": 650, "timescale": 1000}, "duration": {"value": 650, "timescale": 1000}},
                {"start": 7, "length": 3, "offset": {"value": 1300, "timescale": 1000}, "duration": {"value": 700, "timescale": 1000}},
            ]
            font_size = 104.0
        elif eid == "caption-hormozi-keyword":
            content = "Make it\npop"
            words = [
                {"start": 0, "length": 4, "offset": {"value": 0, "timescale": 1000}, "duration": {"value": 650, "timescale": 1000}},
                {"start": 5, "length": 2, "offset": {"value": 650, "timescale": 1000}, "duration": {"value": 650, "timescale": 1000}},
                {"start": 8, "length": 3, "offset": {"value": 1300, "timescale": 1000}, "duration": {"value": 700, "timescale": 1000}, "keyword": True},
            ]
            font_size = 72.0
        elif eid in ("caption-karaoke-sweep", "caption-karaoke-underline", "caption-word-reveal", "caption-stack-pop", "caption-3d-flip-up", "caption-wave-ripple", "caption-slide-curtain", "caption-neon-sweep", "caption-strike-read"):
            content = "Make it\npop now"
            words = [
                {"start": 0, "length": 4, "offset": {"value": 0, "timescale": 1000}, "duration": {"value": 500, "timescale": 1000}},
                {"start": 5, "length": 2, "offset": {"value": 500, "timescale": 1000}, "duration": {"value": 500, "timescale": 1000}},
                {"start": 8, "length": 3, "offset": {"value": 1000, "timescale": 1000}, "duration": {"value": 500, "timescale": 1000}},
                {"start": 12, "length": 3, "offset": {"value": 1500, "timescale": 1000}, "duration": {"value": 500, "timescale": 1000}},
            ]
            font_size = 72.0
        else:
            # 2-line 3-word layout fills Inspector cards cleanly at ~76x43 px.
            content = "Make it\npop"
            words = [
                {"start": 0, "length": 4, "offset": {"value": 0, "timescale": 1000}, "duration": {"value": 650, "timescale": 1000}},
                {"start": 5, "length": 2, "offset": {"value": 650, "timescale": 1000}, "duration": {"value": 650, "timescale": 1000}},
                {"start": 8, "length": 3, "offset": {"value": 1300, "timescale": 1000}, "duration": {"value": 700, "timescale": 1000}},
            ]
            font_size = 70.0 if eid == "caption-highlight-box" else 74.0

        clip = {
            "id": "clip-1",
            "type": "text",
            "timeline": {
                "start": {"value": 0, "timescale": 1000},
                "duration": {"value": clip_ms, "timescale": 1000},
            },
            "text": {
                "content": content,
                "fontFamily": "Lato",
                "fontWeight": 800,
                "fontSize": font_size,
                "fontSizeUnit": "sequence-pixels",
                "fill": {"type": "solid", "solid": {"color": "#FFFFFFFF"}},
                "horizontalAlign": "center",
                "verticalAlign": "middle",
                "lineSpacing": line_spacing,
                "words": words,
            },
            "effects": [
                {
                    "id": "fx-caption-1",
                    "type": "caption",
                    "enabled": True,
                    "caption": {"effectId": eid},
                }
            ],
        }
        track_type = "text"
        default_thumb_ms = 900
    elif escope == "text":
        if etype == "motion-in":
            anim_ms = max(850, min(1100, pb_ms))
            clip_ms = anim_ms + 550
            motion_payload = {"in": {"effectId": eid, "duration": {"value": anim_ms, "timescale": 1000}}}
            default_thumb_ms = int(anim_ms * 0.56)
        elif etype == "motion-out":
            anim_ms = max(850, min(1100, pb_ms))
            hold_ms = 500
            clip_ms = hold_ms + anim_ms
            motion_payload = {"out": {"effectId": eid, "duration": {"value": anim_ms, "timescale": 1000}}}
            default_thumb_ms = hold_ms + int(anim_ms * 0.36)
        else:
            clip_ms = max(1200, pb_ms)
            motion_payload = {"combo": {"effectId": eid}}
            default_thumb_ms = int(clip_ms * 0.35)

        # --- WAVE2 MOTION TEXT BEGIN ---
        _w2_mot = {'text-3d-cube-roll-in': ('3D CUBE', 78.0), 'text-3d-windmill-in': ('ABC 123', 74.0), 'text-3d-z-fly-in': ('HELLO 3D', 68.0), 'text-3d-book-open-in': ('OPEN UP', 74.0), 'text-3d-skew-slam-in': ('SLAM 3D!', 62.0), 'text-3d-orbit-in': ('ORBIT 3D', 60.0), 'text-vertical-split-in': ('SPLIT\nOPEN', 74.0), 'text-diagonal-wipe-in': ('SWIPE\n1 2 3', 72.0), 'text-iris-circle-in': ('HELLO\nWORLD', 70.0), 'text-pixel-assemble-in': ('PIXEL 8', 76.0), 'text-slice-merge-in': ('SLICE\nMERGE', 70.0), 'text-blinds-in': ('BLINDS\nOPEN', 70.0), 'text-elastic-stretch-in': ('BOUNCE!', 56.0), 'text-whip-up-in': ('WHIP UP!', 70.0), 'text-type-bounce-in': ('HELLO 123', 62.0), 'text-ink-bleed-in': ('INK DROP', 68.0), 'text-flash-white-in': ('FLASH!', 84.0), 'text-shake-slam-in': ('IMPACT!', 76.0), 'text-wave-unroll-in': ('ABC 1234', 68.0), 'text-crt-turnon-in': ('CRT ON', 78.0), 'text-3d-cube-roll-out': ('3D CUBE', 78.0), 'text-3d-windmill-out': ('ABC 123', 74.0), 'text-3d-z-recede-out': ('BYE 3D!', 76.0), 'text-3d-book-close-out': ('CLOSE IT', 70.0), 'text-3d-tumble-out': ('TUMBLE!', 74.0), 'text-3d-orbit-out': ('ORBIT 3D', 68.0), 'text-vertical-split-out': ('SPLIT\nCLOSE', 72.0), 'text-diagonal-wipe-out': ('SWIPE\nOUT!', 72.0), 'text-iris-close-out': ('HELLO\nWORLD', 70.0), 'text-blinds-out': ('BLINDS\nSHUT', 70.0), 'text-elastic-snap-out': ('SNAP!', 88.0), 'text-whip-down-out': ('DROP OUT', 68.0), 'text-whip-left-out': ('ZIP OUT!', 72.0), 'text-ink-evaporate-out': ('FADE INK', 68.0), 'text-flash-burn-out': ('BURN!', 88.0), 'text-crt-turnoff-out': ('CRT OFF', 76.0), 'text-domino-fall-out': ('DOMINO!', 74.0), 'text-scatter-up-out': ('ABC 123', 74.0), 'text-reverse-type-out': ('HELLO 123', 62.0), 'text-ripple-vanish-out': ('RIPPLE\nAWAY', 70.0), 'text-loop-3d-spin-y': ('SPIN 3D', 78.0), 'text-loop-3d-flip-x': ('FLIP 123', 70.0), 'text-loop-3d-extrude-pulse': ('3D DEPTH', 62.0), 'text-loop-3d-seesaw': ('3D TILT', 78.0), 'text-loop-3d-domino-wave': ('WAVE 123', 68.0), 'text-loop-chrome-shine': ('CHROME', 78.0), 'text-loop-vhs-tape': ('VHS 1998', 70.0), 'text-loop-aurora-glow': ('AURORA', 78.0), 'text-loop-cyber-strobe': ('CYBER 99', 70.0), 'text-loop-comic-bounce': ('BOOM!', 88.0), 'text-loop-matrix-green': ('MATRIX 01', 64.0), 'text-loop-lava-heat': ('LAVA HOT', 70.0), 'text-loop-ice-crystal': ('FROST', 86.0), 'text-loop-prism-chromatic': ('PRISM 3D', 70.0), 'text-loop-rubber-band': ('ELASTIC', 74.0), 'text-loop-type-wave-color': ('ABC 1234', 68.0), 'text-loop-orbit-halo': ('HALO 3D', 76.0), 'text-loop-jitter-glitch': ('GLITCH!', 78.0), 'text-loop-breathing-blur': ('DREAMY', 78.0), 'text-loop-double-vision': ('2X ECHO', 76.0)}
        _mot_content, _mot_size = _w2_mot.get(eid, ('Text', 96.0))
        # --- WAVE2 MOTION TEXT END ---
        # --- WAVE3 MOTION TEXT BEGIN ---
        _w3_mot = {'text-apple-blur-in': ('APPLE PRO', 64.0), 'text-outline-fill-in': ('NEW TREND', 62.0), 'text-redacted-in': ('CLASSIFIED', 58.0), 'text-letterbox-in': ('CHAPTER 1', 62.0), 'text-3d-hinge-top-in': ('HANG 3D', 76.0), 'text-3d-helix-in': ('HELIX 3D', 68.0), 'text-3d-card-deck-in': ('DEAL 123', 68.0), 'text-12fps-stopmotion-in': ('VOX 12FPS', 62.0), 'text-beat-punch-in': ('BEAT DROP', 60.0), 'text-anime-slash-in': ('SLASH\nOPEN!', 70.0), 'text-liquid-glass-in': ('GLASS UI', 68.0), 'text-film-burn-in': ('FILM 8MM', 68.0), 'text-thermal-scan-in': ('HEAT SCAN', 62.0), 'text-hud-lock-in': ('TARGET 01', 62.0), 'text-brutalist-cut-in': ('RAW 2026', 56.0), 'text-y2k-chrome-in': ('Y2K 2026', 68.0), 'text-staircase-in': ('STEP 1234', 62.0), 'text-squeeze-open-in': ('KINETIC!', 66.0), 'text-echo-converge-in': ('SYNC 3X', 74.0), 'text-led-boot-in': ('LED 2026', 70.0), 'text-apple-blur-out': ('APPLE PRO', 64.0), 'text-fill-outline-out': ('END TREND', 62.0), 'text-redacted-out': ('TOP SECRET', 56.0), 'text-letterbox-out': ('THE END', 74.0), 'text-3d-hinge-top-out': ('FOLD 3D', 76.0), 'text-3d-helix-out': ('HELIX 3D', 68.0), 'text-3d-card-deck-out': ('DEAL 123', 68.0), 'text-12fps-stopmotion-out': ('VOX 12FPS', 62.0), 'text-beat-drop-out': ('DROP OUT!', 62.0), 'text-anime-slash-out': ('SLASH\nOUT!', 70.0), 'text-liquid-glass-out': ('GLASS UI', 68.0), 'text-film-burn-out': ('FILM 8MM', 68.0), 'text-thermal-cool-out': ('COOL DOWN', 60.0), 'text-hud-shutdown-out': ('OFFLINE', 72.0), 'text-brutalist-cut-out': ('CUT 2026', 56.0), 'text-y2k-chrome-out': ('Y2K 2026', 68.0), 'text-staircase-out': ('STEP 1234', 62.0), 'text-squeeze-shut-out': ('CRUSH IT', 66.0), 'text-echo-split-out': ('SYNC 3X', 62.0), 'text-led-poweroff-out': ('LED OFF', 74.0), 'text-loop-liquid-glass': ('LIQUID UI', 64.0), 'text-loop-y2k-oil': ('Y2K 2026', 68.0), 'text-loop-thermal': ('THERMAL', 68.0), 'text-loop-led-board': ('LIVE LED', 70.0), 'text-loop-hollow-neon': ('OUTLINE', 70.0), 'text-loop-3-layer-echo': ('STACK 3X', 64.0), 'text-loop-12fps-paper': ('CRAFT 12', 68.0), 'text-loop-8mm-projector': ('8MM FILM', 68.0), 'text-loop-brutalist-strobe': ('RAW CUT!', 68.0), 'text-loop-blueprint': ('SPEC 2026', 64.0), 'text-loop-kinetic-width': ('KINETIC', 62.0), 'text-loop-3d-carousel-chars': ('ORBIT 123', 62.0), 'text-loop-3d-wave-tilt': ('WAVE 3D!', 68.0), 'text-loop-3d-card-float': ('PRO 2026', 68.0), 'text-loop-anime-aura': ('POWER UP!', 62.0), 'text-loop-pastel-dream': ('PASTEL!', 74.0), 'text-loop-sunset-vapor': ('SYNTH 84', 68.0), 'text-loop-rgb-scan': ('SCAN 01', 74.0), 'text-loop-type-bounce-loop': ('BEAT 123', 68.0), 'text-loop-ink-shimmer': ('EDITORIAL', 60.0)}
        _mot_content, _mot_size = _w3_mot.get(eid, (_mot_content, _mot_size))
        # --- WAVE3 MOTION TEXT END ---
        # --- WAVE01 MOTION TEXT BEGIN ---
        _w01_mot = {'text-typewriter-in': ('TYPING 123', 60.0), 'text-flip-verbatim': ('FLIP 123', 70.0), 'text-drop-letter': ('DROP 123', 70.0), 'text-spring-twist': ('TWIST!', 68.0), 'text-elastic-unfold': ('UNFOLD!', 72.0), 'text-stellar-curve': ('STELLAR', 68.0), 'text-neon-fade': ('NEON ON', 74.0), 'text-neon-arrow': ('ARROW >', 72.0), 'text-led-pixel': ('PIXEL 99', 70.0), 'text-ode-to-joy': ('JOYFUL!', 72.0), 'text-surprise-jump': ('SURPRISE!', 62.0), 'text-neon-spasm': ('SPASM!', 76.0), 'text-smooth-tempo': ('TEMPO 12', 68.0), 'text-fast-landing': ('LANDING!', 66.0), 'text-letter-fade-in': ('ABC 1234', 66.0), 'text-letter-pop-in': ('POP 1234', 66.0), 'text-circle-text': ('CIRCLE!', 70.0), 'text-popup-queue': ('QUEUE 123', 62.0), 'text-pink-beep-in': ('BEEP 99', 72.0), 'text-lime-bling': ('BLING!', 78.0), 'text-fiery-lotus': ('FIERY!', 78.0), 'text-focus-fade-in': ('FOCUS IN', 70.0), 'text-gradual-approach': ('APPROACH', 64.0), 'text-slide-up-reveal': ('SLIDE UP', 72.0), 'text-slide-down-reveal': ('SLIDE DN', 72.0), 'text-wipe-left-in': ('WIPE IN>', 70.0), 'text-center-split-in': ('SPLIT\nCENTER', 66.0), 'text-slam-zoom-in': ('SLAM!', 72.0), 'text-elastic-bounce-in': ('BOUNCE!', 70.0), 'text-3d-flip-x-in': ('FLIP 3D', 74.0), 'text-3d-door-open': ('DOOR 3D', 74.0), 'text-letter-rain-in': ('RAIN 123', 70.0), 'text-center-bloom-in': ('BLOOM!', 74.0), 'text-tracking-compress-in': ('CINEMA', 68.0), 'text-whip-left-in': ('< WHIP IN', 64.0), 'text-rgb-glitch-in': ('GLITCH!', 74.0), 'text-blur-zoom-in': ('BOKEH IN', 70.0), 'text-wave-cascade-in': ('WAVE 123', 68.0), 'text-spiral-gather-in': ('SPIRAL!', 72.0), 'text-pendulum-in': ('SWING IN', 70.0), 'text-neon-ignite-in': ('IGNITE!', 74.0), 'text-prism-shine-in': ('PRISM!', 76.0), 'text-reverse-domino-in': ('DOMINO!', 72.0), 'text-fade-out': ('FADE OUT', 70.0), 'text-typewriter-out': ('DELETE 123', 58.0), 'text-circle-implode-out': ('IMPLODE', 70.0), 'text-windy-spark': ('SPARKS!', 72.0), 'text-fluid-scatter': ('SCATTER', 68.0), 'text-square-eraser': ('ERASE IT', 70.0), 'text-flame-swirl-out': ('FLAME!', 76.0), 'text-gold-burst-exit': ('GOLD OUT', 70.0), 'text-slide-down-out': ('SLIDE DN', 72.0), 'text-slide-up-out': ('SLIDE UP', 72.0), 'text-wipe-right-out': ('WIPE OUT', 70.0), 'text-center-close-out': ('CLOSE\nCENTER', 66.0), 'text-pop-shrink-out': ('SHRINK!', 72.0), 'text-zoom-fly-out': ('FLY OUT!', 70.0), 'text-3d-flip-out': ('FLIP 3D', 74.0), 'text-3d-door-close-out': ('DOOR 3D', 74.0), 'text-gravity-drop-out': ('GRAVITY', 70.0), 'text-radial-explode-out': ('EXPLODE!', 66.0), 'text-tracking-disperse-out': ('CINEMA', 68.0), 'text-whip-right-out': ('WHIP OUT>', 64.0), 'text-rgb-glitch-out': ('GLITCH!', 74.0), 'text-blur-dissolve-out': ('BOKEH OUT', 64.0), 'text-vapor-rise-out': ('SMOKE UP', 68.0), 'text-spiral-vortex-out': ('VORTEX!', 72.0), 'text-neon-poweroff-out': ('NEON OFF', 70.0), 'text-pixel-dissolve-out': ('PIXEL 8', 74.0), 'text-squash-flat-out': ('SQUASH!', 64.0), 'text-slice-split-out': ('SPLIT\nOUT!', 72.0), 'text-snake-2': ('SNAKE 123', 64.0), 'text-script-loop': ('SCRIPT!', 72.0), 'text-loop-bounce-wave': ('BOUNCE 12', 62.0), 'text-loop-heartbeat': ('HEART!', 68.0), 'text-loop-float': ('FLOAT UP', 68.0), 'text-loop-hand-jitter': ('DOODLE!', 72.0), 'text-loop-pendulum': ('SWING!', 76.0), 'text-loop-wobble': ('JELLY!', 78.0), 'text-loop-3d-flip-wave': ('FLIP 123', 70.0), 'text-loop-3d-tilt-rock': ('3D ROCK', 74.0), 'text-loop-tracking-breathe': ('SPACE', 64.0), 'text-loop-rainbow-wave': ('RAINBOW', 68.0), 'text-loop-neon-flicker': ('NEON 99', 74.0), 'text-loop-rgb-glitch': ('RGB 404', 72.0), 'text-loop-gold-glint': ('GOLD 24K', 70.0), 'text-loop-spotlight-scan': ('SPOTLIGHT', 60.0), 'text-loop-hologram': ('HOLO 3D', 74.0), 'text-loop-liquid-ripple': ('LIQUID!', 74.0), 'text-loop-fire-glow': ('FIRE ON!', 72.0), 'text-loop-type-cursor': ('SCAN 123', 70.0), 'text-loop-shake-alert': ('ALERT!', 78.0), 'text-loop-echo-ghost': ('ECHO 3D', 74.0)}
        _mot_content, _mot_size = _w01_mot.get(eid, (_mot_content, _mot_size))
        # --- WAVE01 MOTION TEXT END ---
        clip = {
            "id": "clip-1",
            "type": "text",
            "timeline": {
                "start": {"value": 0, "timescale": 1000},
                "duration": {"value": clip_ms, "timescale": 1000},
            },
            "text": {
                "content": _mot_content,
                "fontFamily": "Lato",
                "fontWeight": 800,
                "fontSize": _mot_size,
                "fontSizeUnit": "sequence-pixels",
                "fill": {"type": "solid", "solid": {"color": "#FFFFFFFF"}},
                "horizontalAlign": "center",
                "verticalAlign": "middle",
            },
            "effects": [
                {
                    "id": "fx-motion-1",
                    "type": "motion",
                    "enabled": True,
                    "motion": motion_payload,
                }
            ],
        }
        track_type = "text"
    else:
        if etype == "motion-in":
            anim_ms = max(750, min(1000, pb_ms))
            clip_ms = anim_ms + 500
            motion_payload = {"in": {"effectId": eid, "duration": {"value": anim_ms, "timescale": 1000}}}
            default_thumb_ms = int(anim_ms * 0.55)
        elif etype == "motion-out":
            anim_ms = max(750, min(1000, pb_ms))
            hold_ms = 500
            clip_ms = hold_ms + anim_ms
            motion_payload = {"out": {"effectId": eid, "duration": {"value": anim_ms, "timescale": 1000}}}
            default_thumb_ms = hold_ms + int(anim_ms * 0.35)
        else:
            clip_ms = max(1200, pb_ms)
            motion_payload = {"combo": {"effectId": eid}}
            default_thumb_ms = int(clip_ms * 0.32)

        clip = {
            "id": "clip-1",
            "type": "shape",
            "timeline": {
                "start": {"value": 0, "timescale": 1000},
                "duration": {"value": clip_ms, "timescale": 1000},
            },
            "shape": {
                "sequence": {"width": width, "height": height},
                "paths": [
                    {
                        "id": "star-1",
                        "contours": [
                            {
                                "id": "c-1",
                                "closed": True,
                                "points": make_star_points(78.0, 34.0),
                            }
                        ],
                        "fill": {
                            "enabled": True,
                            "type": "gradient",
                            "gradient": {
                                "type": "linear",
                                "start": {"x": 0.0, "y": -78.0},
                                "end": {"x": 0.0, "y": 78.0},
                                "stops": [
                                    {"offset": 0.0, "color": "#FF38BDF8"},
                                    {"offset": 1.0, "color": "#FF6366F1"},
                                ],
                            },
                        },
                        "stroke": {
                            "enabled": True,
                            "type": "solid",
                            "solid": {"color": "#FFFFFFFF"},
                            "opacity": 0.96,
                            "width": 4.5,
                            "join": "round",
                        },
                    }
                ],
            },
            "effects": [
                {
                    "id": "fx-motion-1",
                    "type": "motion",
                    "enabled": True,
                    "motion": motion_payload,
                }
            ],
        }
        track_type = "shape"

    graph: dict[str, object] = {
        "width": width,
        "height": height,
        "sequence": {
            "width": width,
            "height": height,
            "fps": {"num": fps, "den": 1},
            "audioSampleRate": 48000,
        },
        "paths": {},
        "effects": [effect_pkg],
        "tracks": [
            {
                "id": "track-1",
                "type": track_type,
                "clips": [clip],
            }
        ],
    }
    if effect_models:
        graph["effectModels"] = effect_models
    return graph, clip_ms, default_thumb_ms


def build_contact_sheet(items: list[tuple[str, Path]], out_path: Path, cols: int = 5) -> None:
    if not items:
        return
    tw, th = 224, 126
    pad = 10
    header = 20
    cw, ch = tw + pad * 2, th + header + pad
    rows = (len(items) + cols - 1) // cols
    sheet = Image.new("RGBA", (cols * cw, rows * ch), (22, 24, 28, 255))
    draw = ImageDraw.Draw(sheet)
    for idx, (label, thumb_path) in enumerate(items):
        r, c = divmod(idx, cols)
        x0, y0 = c * cw + pad, r * ch + header
        # Left 170px = #000000 (MiniCut card bg), right 54px = checkerboard (alpha proof)
        draw.rectangle([x0, y0, x0 + 170, y0 + th], fill=(0, 0, 0, 255))
        for yy in range(0, th, 9):
            for xx in range(170, tw, 9):
                col = (52, 56, 64, 255) if ((xx // 9 + yy // 9) % 2 == 0) else (34, 38, 44, 255)
                draw.rectangle([x0 + xx, y0 + yy, x0 + min(tw, xx + 9), y0 + min(th, yy + 9)], fill=col)
        with Image.open(thumb_path) as im:
            rgba = im.convert("RGBA").resize((tw, th), Image.Resampling.LANCZOS)
        sheet.alpha_composite(rgba, (x0, y0))
        draw.rectangle([x0, y0, x0 + tw - 1, y0 + th - 1], outline=(60, 65, 75, 255))
        draw.text((x0, y0 - 16), label[:28], fill=(225, 230, 240, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    sheet.convert("RGB").save(out_path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--libmc", default=DEFAULT_LIBMC, help="Path to libmc.so")
    parser.add_argument(
        "--scope",
        choices=("text", "shape", "all"),
        default="all",
        help="Effect scope(s) to re-render",
    )
    parser.add_argument(
        "--only",
        default="",
        help="Optional comma-separated effect IDs to render",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Optional output directory (<out-dir>/<id>/{thumbnail,preview}.webp) instead of modifying packages/ in-place",
    )
    parser.add_argument(
        "--sheet-dir",
        type=Path,
        default=None,
        help="Optional directory to write QA contact sheets",
    )
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    effects_root = repo_root / "assets" / "effects"
    manifest = json.loads((effects_root / "manifest.json").read_text(encoding="utf-8"))

    only_set = {s.strip() for s in args.only.split(",") if s.strip()}
    targets = []
    for entry in manifest["effects"]:
        eid = str(entry["id"])
        etype = str(entry["type"])
        escope = str(entry.get("scope", "video"))
        if only_set and eid not in only_set:
            continue
        is_text = escope == "text" or etype == "caption"
        is_shape = escope == "shape"
        if args.scope == "text" and not is_text:
            continue
        if args.scope == "shape" and not is_shape:
            continue
        if args.scope == "all" and not (is_text or is_shape):
            continue
        targets.append((eid, etype, escope))

    lib = load_mc(args.libmc)
    print(f"Loaded {args.libmc} (ABI v{lib.mc_abi_version()}). Rendering {len(targets)} effects at {WIDTH}x{HEIGHT}@{FPS}fps transparent RGBA...")

    total_thumb_bytes = 0
    total_preview_bytes = 0
    text_items: list[tuple[str, Path]] = []
    shape_items: list[tuple[str, Path]] = []

    with tempfile.TemporaryDirectory() as tmp_root:
        tmp_path = Path(tmp_root)
        for i, (eid, etype, escope) in enumerate(targets, start=1):
            pkg_dir = (args.out_dir / eid) if args.out_dir else (effects_root / "packages" / eid)
            pkg_dir.mkdir(parents=True, exist_ok=True)
            ext_dir = tmp_path / eid
            effect_pkg, effect_models = load_effect_entry(effects_root, eid, ext_dir)
            graph, clip_ms, default_thumb_ms = build_effect_graph(
                eid,
                etype,
                escope,
                effect_pkg,
                effect_models=effect_models,
            )
            wire = encode_mc_wire(graph)

            # 1. Animated transparent hover preview via MC's native WebP exporter
            preview_tmp = tmp_path / f"{eid}_preview.webp"
            export_animated_webp(
                lib,
                wire,
                preview_tmp,
                WIDTH,
                HEIGHT,
                FPS,
                preset=MC_VIDEO_PRESET_BALANCED,
            )

            # Verify animated WebP
            preview_bytes = preview_tmp.read_bytes()
            is_anim, loop_count, durs = parse_webp_animation_info(preview_bytes)
            with Image.open(preview_tmp) as im:
                if im.size != (WIDTH, HEIGHT):
                    raise RuntimeError(f"Size mismatch for {eid} preview: {im.size}")
                n_frames = getattr(im, "n_frames", 1)
                im.seek(min(n_frames - 1, max(0, n_frames // 2)))
                a_min, a_max = im.convert("RGBA").getchannel("A").getextrema()
                if a_min != 0:
                    raise RuntimeError(f"Preview {eid} is not transparent (alpha min={a_min})")
            if not is_anim or len(durs) < 2:
                raise RuntimeError(f"Preview {eid} lost animation (frames={len(durs)})")
            if loop_count != 0:
                raise RuntimeError(f"Preview {eid} loop count != 0 (got {loop_count})")

            # 2. Static transparent hero thumbnail via raw RGBA mc_project_thumbnails
            thumb_ms = min(clip_ms - 42, max(0, THUMBNAIL_TIME_OVERRIDES_MS.get(eid, default_thumb_ms)))
            thumb_img = render_thumbnail_frame(lib, wire, thumb_ms, extent=WIDTH)
            a_min, a_max = thumb_img.getchannel("A").getextrema()
            # Safety net: if a motion frame happens to be too faint, sample a few candidate timestamps
            if a_max < 125:
                best = (a_max, thumb_img)
                for frac in (0.45, 0.55, 0.65, 0.35, 0.75, 0.25):
                    cand = render_thumbnail_frame(lib, wire, int(clip_ms * frac), extent=WIDTH)
                    cmin, cmax = cand.getchannel("A").getextrema()
                    if cmin == 0 and cmax > best[0]:
                        best = (cmax, cand)
                thumb_img = best[1]
                a_min, a_max = thumb_img.getchannel("A").getextrema()
            if thumb_img.size != (WIDTH, HEIGHT):
                raise RuntimeError(f"Size mismatch for {eid} thumbnail: {thumb_img.size}")
            if a_min != 0 or a_max < 120:
                raise RuntimeError(f"Thumbnail {eid} invalid alpha range: ({a_min}, {a_max})")

            thumb_bytes = _encode_static_webp(thumb_img)

            # Atomic write into packages/<id>/
            thumb_dst = pkg_dir / "thumbnail.webp"
            preview_dst = pkg_dir / "preview.webp"
            t_tmp = pkg_dir / "thumbnail.webp.tmp"
            p_tmp = pkg_dir / "preview.webp.tmp"
            t_tmp.write_bytes(thumb_bytes)
            p_tmp.write_bytes(preview_bytes)
            t_tmp.replace(thumb_dst)
            p_tmp.replace(preview_dst)

            total_thumb_bytes += len(thumb_bytes)
            total_preview_bytes += len(preview_bytes)
            if escope == "text" or etype == "caption":
                text_items.append((eid, thumb_dst))
            else:
                shape_items.append((eid, thumb_dst))

            print(
                f"  [{i:2d}/{len(targets)}] {eid:32s} | "
                f"thumb={len(thumb_bytes)/1024:5.1f}KB | "
                f"preview={len(preview_bytes)/1024:5.1f}KB ({len(durs):2d}f)"
            )

    if args.sheet_dir:
        if text_items:
            p = args.sheet_dir / "qa_text_caption_thumbs.png"
            build_contact_sheet(text_items, p, cols=5)
            print("Wrote QA sheet:", p)
        if shape_items:
            p = args.sheet_dir / "qa_shape_thumbs.png"
            build_contact_sheet(shape_items, p, cols=5)
            print("Wrote QA sheet:", p)

    print(
        f"Done! Rendered {len(targets)} effects | "
        f"thumbnails={total_thumb_bytes / 1024:.1f} KB | "
        f"previews={total_preview_bytes / (1024 * 1024):.2f} MB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
