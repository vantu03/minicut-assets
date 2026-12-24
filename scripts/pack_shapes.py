#!/usr/bin/env python3
"""Build MiniCut shape directories under assets/shapes/packages/<id>/.

Layout per shape:
  assets/shapes/packages/<id>/
    thumbnail.webp                    (converted from source thumbnail.* when present)
    preview.webp                      (converted from source preview.* when present)
    package.zip                       (shape.json + optional assets/ + runtime files)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import sys
import zipfile
from collections.abc import Callable, Collection
from pathlib import Path
from typing import NoReturn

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

MAX_CANVAS_PIXELS = 16 * 1024 * 1024
MAX_COORDINATE = 1_000_000.0
MAX_GROUP_DEPTH = 32
MAX_NODES = 65536
VALID_NODE_TYPES = {"path", "group", "boolean"}
VALID_BOOL_OPS = {"union", "subtract", "intersect", "exclude"}
VALID_FILL_RULES = {"non-zero", "even-odd"}
VALID_CAPS = {"butt", "round", "square"}
VALID_JOINS = {"miter", "bevel", "round"}
VALID_INTERPOLATIONS = {"hold", "linear", "bezier"}
VALID_TIMING_SOLVERS = {"bisection", "newton-then-bisection"}
VALID_TIME_MODES = {"stretch", "once", "hold", "loop", "ping-pong"}
VALID_PATTERN_REPEATS = {"repeat", "no-repeat"}
VALID_GRADIENT_KEYS = {"linear": {"start", "end"}, "radial": {"center", "radius"}}
COLOR_PATTERN = re.compile(r"#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_finite_num(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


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
    """Validate shape.json against the MC 1.2.0 Canonical ShapeDefinition schema."""

    def fail(message: str) -> NoReturn:
        raise RuntimeError(f"shape.json for {shape_id} {message}")

    def fields(
        value: object,
        name: str,
        required: set[str] = set(),
        optional: set[str] = set(),
    ) -> dict:
        if not isinstance(value, dict):
            fail(f"{name} must be a JSON object")
        unknown = set(value) - required - optional
        if unknown:
            fail(f"{name} has unrecognized keys: {sorted(unknown)}")
        missing = required - set(value)
        if missing:
            fail(f"{name} is missing keys: {sorted(missing)}")
        return value

    def choice(value: object, name: str, allowed: Collection[str]) -> str:
        if not isinstance(value, str) or value not in allowed:
            fail(f"has invalid {name}: {value!r}")
        return value

    def number(value: object, name: str, low: float = -math.inf, high: float = math.inf) -> float:
        if not _is_finite_num(value) or not low <= value <= high:
            fail(f"has invalid {name}: {value!r}")
        return float(value)

    def boolean(value: object, name: str) -> bool:
        if not isinstance(value, bool):
            fail(f"has invalid {name}: {value!r}")
        return value

    def color(value: object, name: str) -> str:
        if not isinstance(value, str) or not COLOR_PATTERN.fullmatch(value):
            fail(f"has invalid {name}: {value!r}; use #RRGGBB or #AARRGGBB")
        return value

    def time_obj(
        value: object,
        name: str,
        positive: bool = False,
        non_negative: bool = False,
    ) -> float:
        row = fields(value, name, {"value", "timescale"})
        v, ts = row["value"], row["timescale"]
        exact_limit = 9007199254740991
        if (
            not isinstance(v, int)
            or isinstance(v, bool)
            or not isinstance(ts, int)
            or isinstance(ts, bool)
            or ts <= 0
            or ts > exact_limit
            or abs(v) > exact_limit
            or (positive and v <= 0)
            or (non_negative and v < 0)
        ):
            fail(f"has invalid {name}: {value!r}")
        return v / ts

    ids: set[str] = set()
    animation_ids: set[str] = set()
    referenced_animation_ids: set[str] = set()

    def unique_id(value: object, kind: str) -> str:
        if not isinstance(value, str) or not value or "." in value or value in ids:
            fail(f"has invalid or duplicate {kind} id: {value!r}")
        ids.add(value)
        return value

    def animated(
        value: object,
        name: str,
        check_val: Callable[[object, str], object],
        required_value: bool = False,
        is_bool: bool = False,
    ) -> list:
        if isinstance(value, dict):
            row = fields(value, name, optional={"value", "keyframes"})
            if "value" in row and row["value"] is not None:
                vals = [check_val(row["value"], f"{name}.value")]
            elif required_value:
                fail(f"{name} requires value")
            else:
                vals = []
            if "keyframes" in row and row["keyframes"] is not None:
                kfs = row["keyframes"]
                if not isinstance(kfs, list):
                    fail(f"{name}.keyframes must be a list")
                kf_ids: set[str] = set()
                prev_t = -math.inf
                for idx, kf in enumerate(kfs):
                    krow = fields(
                        kf,
                        f"{name}.keyframes[{idx}]",
                        {"id", "offset", "value", "interpolation"},
                        {"cubicBezier", "animationId"},
                    )
                    kid = krow["id"]
                    if not isinstance(kid, str) or not kid or kid in kf_ids:
                        fail(f"has invalid or duplicate keyframe id in {name}: {kid!r}")
                    kf_ids.add(kid)
                    if "animationId" in krow and krow["animationId"] is not None:
                        aid = krow["animationId"]
                        if not isinstance(aid, str) or not aid:
                            fail(f"{name}.keyframes[{idx}].animationId must be a non-empty string")
                        referenced_animation_ids.add(aid)
                    t = time_obj(krow["offset"], f"{name}.keyframes[{idx}].offset")
                    if t <= prev_t:
                        fail(f"{name}.keyframes offsets must strictly increase")
                    prev_t = t
                    vals.append(check_val(krow["value"], f"{name}.keyframes[{idx}].value"))
                    interp = choice(
                        krow["interpolation"],
                        f"{name}.keyframes[{idx}].interpolation",
                        VALID_INTERPOLATIONS,
                    )
                    if is_bool and interp != "hold":
                        fail(f"{name}.keyframes[{idx}] must use hold interpolation for boolean")
                    if "cubicBezier" in krow and krow["cubicBezier"] is not None:
                        if interp != "bezier":
                            fail(
                                f"{name}.keyframes[{idx}] has cubicBezier without bezier interpolation"
                            )
                        brow = fields(
                            krow["cubicBezier"],
                            f"{name}.keyframes[{idx}].cubicBezier",
                            {"controlPoints"},
                            {"solverTolerance", "snapEndpoints", "strictTolerance", "timingSolver"},
                        )
                        cp = brow["controlPoints"]
                        if not isinstance(cp, list) or len(cp) != 4:
                            fail(
                                f"{name}.keyframes[{idx}].cubicBezier.controlPoints must have 4 numbers"
                            )
                        number(cp[0], "cubicBezier.x1", 0.0, 1.0)
                        number(cp[1], "cubicBezier.y1")
                        number(cp[2], "cubicBezier.x2", 0.0, 1.0)
                        number(cp[3], "cubicBezier.y2")
                        if "solverTolerance" in brow:
                            if number(brow["solverTolerance"], "cubicBezier.solverTolerance", 0.0) <= 0.0:
                                fail("cubicBezier.solverTolerance must be positive")
                        if "snapEndpoints" in brow:
                            boolean(brow["snapEndpoints"], "cubicBezier.snapEndpoints")
                        if "strictTolerance" in brow:
                            boolean(brow["strictTolerance"], "cubicBezier.strictTolerance")
                        if "timingSolver" in brow:
                            choice(
                                brow["timingSolver"],
                                "cubicBezier.timingSolver",
                                VALID_TIMING_SOLVERS,
                            )
            return vals
        return [check_val(value, name)]

    def point2d(value: object, name: str) -> tuple[float, float]:
        row = fields(value, name, {"x", "y"})
        return number(row["x"], f"{name}.x"), number(row["y"], f"{name}.y")

    def validate_gradient(value: object, name: str) -> None:
        if not isinstance(value, dict):
            fail(f"{name} must be a JSON object")
        gtype = choice(value.get("type"), f"{name}.type", VALID_GRADIENT_KEYS)
        grow = fields(value, name, {"type", "stops"} | VALID_GRADIENT_KEYS[gtype])
        if gtype == "linear":
            point2d(grow["start"], f"{name}.start")
            point2d(grow["end"], f"{name}.end")
        else:
            point2d(grow["center"], f"{name}.center")
            if number(grow["radius"], f"{name}.radius", 0.0) <= 0.0:
                fail(f"requires a positive {name}.radius")
        stops = grow["stops"]
        if not isinstance(stops, list) or not (2 <= len(stops) <= 256):
            fail(f"{name} requires 2..256 stops")
        prev = -1.0
        for s in stops:
            srow = fields(s, f"{name}.stop", {"offset", "color"})
            off = number(srow["offset"], f"{name}.stop.offset", 0.0, 1.0)
            if off < prev:
                fail(f"{name} stop offsets must not decrease")
            prev = off
            color(srow["color"], f"{name}.stop.color")

    def validate_paint_common(row: dict, name: str, allow_pattern: bool) -> None:
        allowed_types = {"solid", "gradient"} | ({"pattern"} if allow_pattern else set())
        ptype = row.get("type", "solid")
        choice(ptype, f"{name}.type", allowed_types)
        active_payloads = {k for k in ("solid", "gradient", "pattern") if k in row and row[k] is not None}
        if active_payloads - {ptype}:
            fail(f"{name} has mismatched paint payload {sorted(active_payloads)} for type {ptype!r}")
        if ptype == "solid" and "solid" in row and row["solid"] is not None:
            srow = fields(row["solid"], f"{name}.solid", optional={"color"})
            if "color" in srow:
                animated(srow["color"], f"{name}.solid.color", color)
        elif ptype == "gradient":
            if "gradient" not in row:
                fail(f"{name} with type 'gradient' requires 'gradient'")
            validate_gradient(row["gradient"], f"{name}.gradient")
        elif ptype == "pattern":
            if "pattern" not in row:
                fail(f"{name} with type 'pattern' requires 'pattern'")
            prow = fields(row["pattern"], f"{name}.pattern", {"assetId"}, {"repeat", "transform"})
            if not isinstance(prow["assetId"], str) or not prow["assetId"]:
                fail(f"invalid {name}.pattern.assetId")
            if "repeat" in prow:
                choice(prow["repeat"], f"{name}.pattern.repeat", VALID_PATTERN_REPEATS)
            if "transform" in prow:
                trow = fields(
                    prow["transform"],
                    f"{name}.pattern.transform",
                    optional={"positionX", "positionY", "scaleX", "scaleY", "rotation"},
                )
                for k in ("positionX", "positionY", "rotation"):
                    if k in trow:
                        number(trow[k], f"{name}.pattern.transform.{k}")
                for k in ("scaleX", "scaleY"):
                    if k in trow and number(trow[k], f"{name}.pattern.transform.{k}", 0.0) <= 0.0:
                        fail(f"requires positive {name}.pattern.transform.{k}")

    def validate_transform(value: object, name: str) -> None:
        num_keys = {"positionX", "positionY", "scaleX", "scaleY", "rotation", "pivotX", "pivotY", "opacity"}
        bool_keys = {"flipHorizontal", "flipVertical"}
        row = fields(value, name, optional=num_keys | bool_keys)
        for k in ("positionX", "positionY", "rotation", "pivotX", "pivotY"):
            if k in row:
                animated(row[k], f"{name}.{k}", lambda v, n: number(v, n))
        for k in ("scaleX", "scaleY"):
            if k in row:
                animated(
                    row[k],
                    f"{name}.{k}",
                    lambda v, n: (
                        number(v, n) if number(v, n) > 0.0 else fail(f"requires positive {n}")
                    ),
                )
        if "opacity" in row:
            animated(row["opacity"], f"{name}.opacity", lambda v, n: number(v, n, 0.0, 1.0))
        for k in bool_keys:
            if k in row:
                animated(row[k], f"{name}.{k}", boolean, is_bool=True)

    node_count = 0

    def validate_node(value: object, name: str, depth: int) -> None:
        nonlocal node_count
        node_count += 1
        if node_count > MAX_NODES:
            fail("exceeds maximum shape node count")
        if depth > MAX_GROUP_DEPTH + 1:
            fail("exceeds maximum shape group nesting depth")
        if not isinstance(value, dict):
            fail(f"{name} must be a JSON object")
        ntype = choice(value.get("type", "path"), f"{name}.type", VALID_NODE_TYPES)
        base_opt = {"type", "name", "visible", "transform"}
        if ntype == "path":
            opt = base_opt | {"contours", "fill", "stroke", "trim"}
            req = {"id"}
        elif ntype == "group":
            opt = base_opt
            req = {"id", "paths"}
        else:
            opt = base_opt | {"fill", "stroke", "trim"}
            req = {"id", "operation", "paths"}
        row = fields(value, name, req, opt)
        unique_id(row["id"], "shape node")
        if "name" in row and not isinstance(row["name"], str):
            fail(f"{name}.name must be a string")
        if "visible" in row:
            animated(row["visible"], f"{name}.visible", boolean, is_bool=True)
        if "transform" in row:
            validate_transform(row["transform"], f"{name}.transform")
        if ntype == "boolean":
            choice(row["operation"], f"{name}.operation", VALID_BOOL_OPS)

        if "contours" in row:
            contours = row["contours"]
            if not isinstance(contours, list):
                fail(f"{name}.contours must be a list")
            for ci, c in enumerate(contours):
                crow = fields(c, f"{name}.contours[{ci}]", {"id"}, {"closed", "points"})
                unique_id(crow["id"], "contour")
                if "closed" in crow:
                    boolean(crow["closed"], f"{name}.contours[{ci}].closed")
                if "points" in crow:
                    pts = crow["points"]
                    if not isinstance(pts, list):
                        fail(f"{name}.contours[{ci}].points must be a list")
                    for pi, pt in enumerate(pts):
                        prow = fields(
                            pt,
                            f"{name}.contours[{ci}].points[{pi}]",
                            {"id", "x", "y"},
                            {"handleIn", "handleOut"},
                        )
                        unique_id(prow["id"], "point")
                        animated(prow["x"], "point.x", lambda v, n: number(v, n), required_value=True)
                        animated(prow["y"], "point.y", lambda v, n: number(v, n), required_value=True)
                        for hk in ("handleIn", "handleOut"):
                            if hk in prow and prow[hk] is not None:
                                hrow = fields(prow[hk], f"point.{hk}", {"x", "y"})
                                animated(hrow["x"], f"point.{hk}.x", lambda v, n: number(v, n), required_value=True)
                                animated(hrow["y"], f"point.{hk}.y", lambda v, n: number(v, n), required_value=True)

        if "fill" in row and row["fill"] is not None:
            frow = fields(
                row["fill"],
                f"{name}.fill",
                optional={"enabled", "rule", "opacity", "type", "solid", "gradient", "pattern"},
            )
            if "enabled" in frow:
                animated(frow["enabled"], f"{name}.fill.enabled", boolean, is_bool=True)
            if "rule" in frow:
                choice(frow["rule"], f"{name}.fill.rule", VALID_FILL_RULES)
            if "opacity" in frow:
                animated(frow["opacity"], f"{name}.fill.opacity", lambda v, n: number(v, n, 0.0, 1.0))
            validate_paint_common(frow, f"{name}.fill", allow_pattern=True)

        if "stroke" in row and row["stroke"] is not None:
            srow = fields(
                row["stroke"],
                f"{name}.stroke",
                optional={
                    "enabled",
                    "opacity",
                    "width",
                    "cap",
                    "join",
                    "miterLimit",
                    "dashArray",
                    "dashOffset",
                    "type",
                    "solid",
                    "gradient",
                },
            )
            if "enabled" in srow:
                animated(srow["enabled"], f"{name}.stroke.enabled", boolean, is_bool=True)
            if "opacity" in srow:
                animated(srow["opacity"], f"{name}.stroke.opacity", lambda v, n: number(v, n, 0.0, 1.0))
            if "width" in srow:
                animated(srow["width"], f"{name}.stroke.width", lambda v, n: number(v, n, 0.0))
            if "cap" in srow:
                choice(srow["cap"], f"{name}.stroke.cap", VALID_CAPS)
            if "join" in srow:
                choice(srow["join"], f"{name}.stroke.join", VALID_JOINS)
            if "miterLimit" in srow and number(srow["miterLimit"], f"{name}.stroke.miterLimit", 0.0) <= 0.0:
                fail(f"requires positive {name}.stroke.miterLimit")
            if "dashArray" in srow:
                dashes = srow["dashArray"]
                if not isinstance(dashes, list) or len(dashes) > 256:
                    fail(f"invalid {name}.stroke.dashArray")
                for d in dashes:
                    number(d, f"{name}.stroke.dashArray[]", 0.0)
            if "dashOffset" in srow:
                animated(srow["dashOffset"], f"{name}.stroke.dashOffset", lambda v, n: number(v, n))
            validate_paint_common(srow, f"{name}.stroke", allow_pattern=False)

        if "trim" in row and row["trim"] is not None:
            trow = fields(row["trim"], f"{name}.trim", optional={"start", "end", "offset"})
            for k in ("start", "end"):
                if k in trow:
                    animated(trow[k], f"{name}.trim.{k}", lambda v, n: number(v, n, 0.0, 1.0))
            if "offset" in trow:
                animated(trow["offset"], f"{name}.trim.offset", lambda v, n: number(v, n))

        if "paths" in row:
            children = row["paths"]
            if not isinstance(children, list) or (ntype == "boolean" and len(children) < 2):
                fail(f"{name}.paths invalid child list")
            for idx, ch in enumerate(children):
                validate_node(ch, f"{name}.paths[{idx}]", depth + 1)

    payload = json.loads(shape_json_bytes.decode("utf-8"))
    root = fields(payload, "root", {"sequence"}, {"paths", "animations"})
    seq = fields(root["sequence"], "sequence", {"width", "height"})
    ws = animated(seq["width"], "sequence.width", lambda v, n: number(v, n), required_value=True)
    hs = animated(seq["height"], "sequence.height", lambda v, n: number(v, n), required_value=True)
    max_w, max_h = max(ws), max(hs)
    if max_w <= 0.0 or max_h <= 0.0 or max_w * max_h > MAX_CANVAS_PIXELS:
        fail("has invalid sequence canvas dimensions")

    if "animations" in root:
        anims = root["animations"]
        if not isinstance(anims, list):
            fail("animations must be a list")
        for ai, anim in enumerate(anims):
            arow = fields(
                anim,
                f"animations[{ai}]",
                {"id"},
                {"name", "enabled", "timing"},
            )
            aid = unique_id(arow["id"], "animation")
            animation_ids.add(aid)
            if "name" in arow and not isinstance(arow["name"], str):
                fail(f"animations[{ai}].name must be a string")
            if "enabled" in arow:
                boolean(arow["enabled"], f"animations[{ai}].enabled")
            if "timing" in arow and arow["timing"] is not None:
                trow = fields(
                    arow["timing"],
                    f"animations[{ai}].timing",
                    {"duration", "mode"},
                    {
                        "start",
                        "length",
                        "playbackRate",
                        "reverse",
                        "phaseOffset",
                        "loopStart",
                    },
                )
                dur = time_obj(
                    trow["duration"],
                    f"animations[{ai}].timing.duration",
                    positive=True,
                )
                mode = choice(
                    trow["mode"],
                    f"animations[{ai}].timing.mode",
                    VALID_TIME_MODES,
                )
                if "start" in trow:
                    time_obj(trow["start"], f"animations[{ai}].timing.start")
                if "length" in trow and trow["length"] is not None:
                    time_obj(
                        trow["length"],
                        f"animations[{ai}].timing.length",
                        positive=True,
                    )
                if "playbackRate" in trow and trow["playbackRate"] is not None:
                    rrow = fields(
                        trow["playbackRate"],
                        f"animations[{ai}].timing.playbackRate",
                        optional={"num", "den"},
                    )
                    r_num = rrow.get("num", 1)
                    r_den = rrow.get("den", 1)
                    if (
                        not isinstance(r_num, int)
                        or isinstance(r_num, bool)
                        or r_num <= 0
                        or not isinstance(r_den, int)
                        or isinstance(r_den, bool)
                        or r_den <= 0
                    ):
                        fail(f"invalid animations[{ai}].timing.playbackRate")
                    if mode == "stretch" and r_num != r_den:
                        fail(
                            f"animations[{ai}].timing has playbackRate != 1 with stretch mode"
                        )
                if "reverse" in trow:
                    boolean(trow["reverse"], f"animations[{ai}].timing.reverse")
                if "phaseOffset" in trow:
                    time_obj(
                        trow["phaseOffset"],
                        f"animations[{ai}].timing.phaseOffset",
                    )
                if "loopStart" in trow:
                    ls = time_obj(
                        trow["loopStart"],
                        f"animations[{ai}].timing.loopStart",
                        non_negative=True,
                    )
                    if ls > 0.0 and (mode != "loop" or ls >= dur):
                        fail(f"invalid animations[{ai}].timing.loopStart")

    paths = root.get("paths", [])
    if not isinstance(paths, list) or len(paths) == 0:
        fail("must contain at least one path")
    for idx, p in enumerate(paths):
        validate_node(p, f"paths[{idx}]", 1)
    unknown_anims = referenced_animation_ids - animation_ids
    if unknown_anims:
        fail(f"references undefined animationId: {sorted(unknown_anims)}")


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
        prev = existing_manifest.get(shape_id, {})
        localized = localized_name_fields(entry, prev)
        pkg_dir = src_packages_dir / shape_id
        if not pkg_dir.is_dir():
            print(f"ERROR: missing shape package directory: {pkg_dir}", file=sys.stderr)
            return 1

        out_pkg_dir = args.shapes_out_dir / "packages" / shape_id
        if out_pkg_dir.exists():
            shutil.rmtree(out_pkg_dir)
        out_pkg_dir.mkdir(parents=True, exist_ok=True)

        rel_prefix = f"packages/{shape_id}"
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
            if "shape.json" not in names:
                raise RuntimeError(f"Missing shape.json in {zip_path}")
            validate_shape_json(zf.read("shape.json"), shape_id)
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
        "shapes": packed_entries,
    }
    manifest_out.write_text(
        json.dumps(out_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    total_kb = (total_zip_bytes + total_ui_bytes) / 1024
    print(
        f"Built {len(packed_entries)} shapes -> "
        f"UI={total_ui_bytes / 1024:.1f} KB, "
        f"package.zip={total_zip_bytes / 1024:.1f} KB, "
        f"total={total_kb:.1f} KB; "
        f"largest file: {max_file[1]} ({max_file[0] / 1024:.1f} KB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
