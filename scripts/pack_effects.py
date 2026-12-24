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
import math
import os
import shutil
import sys
import zipfile
from pathlib import Path
from typing import NoReturn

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

ASSET_ALLOWED_FIELDS: dict[str, set[str]] = {
    "image": {
        "id",
        "type",
        "path",
        "assetId",
        "colorPolicy",
        "alphaImport",
        "colorImport",
    },
    "video": {"id", "type", "path", "assetId", "colorPolicy"},
    "atlas": {
        "id",
        "type",
        "path",
        "assetId",
        "colorPolicy",
        "colorImport",
        "atlasPages",
        "atlasFrames",
        "frameDuration",
    },
    "color-lut": {"id", "type", "path", "assetId", "table"},
    "mesh-data": {"id", "type", "mesh"},
    "binary-data": {"id", "type", "path", "assetId", "modelId", "binaryData"},
    "audio": {"id", "type", "path", "assetId", "binaryData"},
}
VALID_PARAM_TYPES = {"scalar", "boolean", "string", "vector"}
VALID_KEYFRAME_CLOCKS = {"clip-local", "intrinsic"}
VALID_INTERPOLATIONS = {"hold", "linear", "bezier"}
VALID_OUT_OF_RANGE = {"hold", "loop", "transparent"}
VALID_COLOR_POLICIES = {"sdr", "hdr-pq"}
VALID_ALPHA_IMPORTS = {"display", "byte-premultiply"}
VALID_COLOR_IMPORTS = {"display", "preserve-encoded"}
VALID_PLAYBACK_MODES = {"stretch", "once", "hold", "loop", "ping-pong"}


def _is_finite_num(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def validate_effects_json(
    effects_json_bytes: bytes,
    effect_id: str,
    archive_names: set[str] | None = None,
) -> None:
    """Validate effects.json against MC 1.2.0 EffectProgramWire closed schema."""

    def fail(msg: str) -> NoReturn:
        raise RuntimeError(f"effects.json for {effect_id}: {msg}")

    def closed_dict(
        val: object,
        subject: str,
        allowed: set[str],
        required: set[str] = set(),
    ) -> dict:
        if not isinstance(val, dict):
            fail(f"{subject} must be a JSON object")
        unknown = set(val.keys()) - allowed
        if unknown:
            fail(f"{subject} has unsupported fields: {sorted(unknown)}")
        missing = required - set(val.keys())
        if missing:
            fail(f"{subject} is missing required fields: {sorted(missing)}")
        return val

    def check_clock(val: object, subject: str) -> None:
        row = closed_dict(val, subject, {"value", "timescale"}, {"value", "timescale"})
        v, ts = row["value"], row["timescale"]
        if (
            not isinstance(v, int)
            or isinstance(v, bool)
            or not isinstance(ts, int)
            or isinstance(ts, bool)
            or ts <= 0
        ):
            fail(f"{subject} requires integer value and positive integer timescale")

    def check_port(val: object, subject: str) -> None:
        row = closed_dict(val, subject, {"node", "port"}, {"node"})
        if not isinstance(row["node"], str) or not row["node"]:
            fail(f"{subject}.node must be a non-empty string")
        if "port" in row and not isinstance(row["port"], str):
            fail(f"{subject}.port must be a string")

    payload = json.loads(effects_json_bytes.decode("utf-8"))
    root = closed_dict(
        payload,
        "Effect definition",
        {"id", "graph", "playback", "controls"},
        {"graph"},
    )
    if "id" in root and root["id"] != effect_id:
        fail(f"id {root['id']!r} does not match package id {effect_id!r}")

    graph = closed_dict(
        root["graph"],
        "Effect graph",
        {"output", "nodes", "parameters", "assets", "seed"},
        {"output"},
    )
    check_port(graph["output"], "graph.output")

    if "seed" in graph:
        seed = graph["seed"]
        if isinstance(seed, str):
            if not seed.isdigit() or int(seed) >= (1 << 64):
                fail(f"invalid graph.seed string: {seed!r}")
        elif (
            not isinstance(seed, int)
            or isinstance(seed, bool)
            or not (0 <= seed < (1 << 64))
        ):
            fail(f"invalid graph.seed integer: {seed!r}")

    if "parameters" in graph:
        params = graph["parameters"]
        if not isinstance(params, list):
            fail("graph.parameters must be a list")
        for idx, param in enumerate(params):
            prow = closed_dict(
                param,
                f"Effect parameter[{idx}]",
                {
                    "id",
                    "type",
                    "defaultValue",
                    "minimum",
                    "maximum",
                    "choices",
                    "unit",
                    "animatable",
                    "step",
                    "initialValue",
                    "keyframes",
                    "keyframeClock",
                },
                {"id", "type", "defaultValue"},
            )
            if not isinstance(prow["id"], str) or not prow["id"]:
                fail(f"Effect parameter[{idx}].id must be a non-empty string")
            if prow["type"] not in VALID_PARAM_TYPES:
                fail(f"Effect parameter[{idx}].type unsupported: {prow['type']!r}")
            if "keyframeClock" in prow and prow["keyframeClock"] not in VALID_KEYFRAME_CLOCKS:
                fail(
                    f"Effect parameter[{idx}].keyframeClock unsupported: {prow['keyframeClock']!r}"
                )
            if "keyframes" in prow:
                if not isinstance(prow["keyframes"], list):
                    fail(f"Effect parameter[{idx}].keyframes must be a list")
                for ki, kf in enumerate(prow["keyframes"]):
                    krow = closed_dict(
                        kf,
                        f"Effect parameter[{idx}].keyframes[{ki}]",
                        {"id", "offset", "value", "interpolation", "cubicBezier"},
                        {"id", "offset", "value"},
                    )
                    if not isinstance(krow["id"], str) or not krow["id"]:
                        fail(f"Effect parameter[{idx}].keyframes[{ki}].id invalid")
                    check_clock(krow["offset"], f"Effect parameter[{idx}].keyframes[{ki}].offset")
                    if not _is_finite_num(krow["value"]):
                        fail(f"Effect parameter[{idx}].keyframes[{ki}].value must be finite")
                    if (
                        "interpolation" in krow
                        and krow["interpolation"] not in VALID_INTERPOLATIONS
                    ):
                        fail(
                            f"Effect parameter[{idx}].keyframes[{ki}].interpolation invalid: {krow['interpolation']!r}"
                        )

    if "nodes" in graph:
        nodes = graph["nodes"]
        if not isinstance(nodes, list):
            fail("graph.nodes must be a list")
        for idx, node in enumerate(nodes):
            nrow = closed_dict(
                node,
                f"Effect node[{idx}]",
                {
                    "id",
                    "operation",
                    "inputs",
                    "parameters",
                    "bindings",
                    "times",
                    "sampling",
                    "bindingTransforms",
                    "bindingCurves",
                    "bindingInitialValues",
                },
                {"id", "operation"},
            )
            if not isinstance(nrow["id"], str) or not nrow["id"]:
                fail(f"Effect node[{idx}].id must be a non-empty string")
            if not isinstance(nrow["operation"], str) or not nrow["operation"]:
                fail(f"Effect node[{idx}].operation must be a non-empty string")
            if "inputs" in nrow:
                if not isinstance(nrow["inputs"], dict):
                    fail(f"Effect node[{idx}].inputs must be an object")
                for ik, iv in nrow["inputs"].items():
                    check_port(iv, f"Effect node[{idx}].inputs.{ik}")
            if "times" in nrow:
                if not isinstance(nrow["times"], dict):
                    fail(f"Effect node[{idx}].times must be an object")
                for tk, tv in nrow["times"].items():
                    check_clock(tv, f"Effect node[{idx}].times.{tk}")
            if "sampling" in nrow:
                srow = closed_dict(
                    nrow["sampling"],
                    f"Effect node[{idx}].sampling",
                    {"offset", "rate", "outOfRange"},
                )
                if "offset" in srow:
                    check_clock(srow["offset"], f"Effect node[{idx}].sampling.offset")
                if "rate" in srow:
                    rrow = closed_dict(
                        srow["rate"],
                        f"Effect node[{idx}].sampling.rate",
                        {"num", "den"},
                        {"num", "den"},
                    )
                    if (
                        not isinstance(rrow["num"], int)
                        or isinstance(rrow["num"], bool)
                        or rrow["num"] <= 0
                        or not isinstance(rrow["den"], int)
                        or isinstance(rrow["den"], bool)
                        or rrow["den"] <= 0
                    ):
                        fail(f"Effect node[{idx}].sampling.rate must be positive rationals")
                if "outOfRange" in srow and srow["outOfRange"] not in VALID_OUT_OF_RANGE:
                    fail(f"Effect node[{idx}].sampling.outOfRange invalid")

    if "assets" in graph:
        assets = graph["assets"]
        if not isinstance(assets, list):
            fail("graph.assets must be a list")
        for idx, asset in enumerate(assets):
            if not isinstance(asset, dict):
                fail(f"Effect asset[{idx}] must be an object")
            atype = asset.get("type")
            if not isinstance(atype, str) or atype not in ASSET_ALLOWED_FIELDS:
                fail(f"Effect asset[{idx}] unsupported type: {atype!r}")
            arow = closed_dict(
                asset,
                f"{atype} asset[{idx}]",
                ASSET_ALLOWED_FIELDS[atype],
                {"id", "type"},
            )
            if not isinstance(arow["id"], str) or not arow["id"]:
                fail(f"Effect asset[{idx}].id must be a non-empty string")
            if atype == "atlas" and "path" in arow and "atlasPages" in arow:
                fail(f"Atlas asset[{idx}] takes path or atlasPages, not both")
            if "colorPolicy" in arow and arow["colorPolicy"] not in VALID_COLOR_POLICIES:
                fail(f"Effect asset[{idx}].colorPolicy invalid: {arow['colorPolicy']!r}")
            if "alphaImport" in arow and arow["alphaImport"] not in VALID_ALPHA_IMPORTS:
                fail(f"Effect asset[{idx}].alphaImport invalid: {arow['alphaImport']!r}")
            if "colorImport" in arow and arow["colorImport"] not in VALID_COLOR_IMPORTS:
                fail(f"Effect asset[{idx}].colorImport invalid: {arow['colorImport']!r}")
            if "frameDuration" in arow:
                check_clock(arow["frameDuration"], f"Atlas asset[{idx}].frameDuration")
            if "path" in arow:
                rel = arow["path"]
                if not isinstance(rel, str):
                    fail(f"Effect asset[{idx}].path must be a string")
                if rel and archive_names is not None and rel not in archive_names:
                    fail(f"Effect asset[{idx}].path {rel!r} missing from package.zip")
            if "atlasFrames" in arow:
                if not isinstance(arow["atlasFrames"], list):
                    fail(f"Atlas asset[{idx}].atlasFrames must be a list")
                for fi, fr in enumerate(arow["atlasFrames"]):
                    closed_dict(
                        fr,
                        f"Atlas asset[{idx}].atlasFrames[{fi}]",
                        {"x", "y", "width", "height", "pageIndex"},
                        {"x", "y", "width", "height"},
                    )
            if "atlasPages" in arow:
                if not isinstance(arow["atlasPages"], list):
                    fail(f"Atlas asset[{idx}].atlasPages must be a list")
                for pi, pg in enumerate(arow["atlasPages"]):
                    pgrow = closed_dict(
                        pg,
                        f"Atlas asset[{idx}].atlasPages[{pi}]",
                        {"path", "assetId", "alphaImport", "colorImport"},
                    )
                    if "path" in pgrow:
                        prel = pgrow["path"]
                        if not isinstance(prel, str):
                            fail(f"Atlas page[{pi}].path must be a string")
                        if prel and archive_names is not None and prel not in archive_names:
                            fail(f"Atlas page[{pi}].path {prel!r} missing from package.zip")
            if "table" in arow:
                closed_dict(
                    arow["table"],
                    f"LUT asset[{idx}].table",
                    {"size", "domainMin", "domainMax", "data"},
                    {"size", "domainMin", "domainMax", "data"},
                )
            if "mesh" in arow:
                mrow = closed_dict(
                    arow["mesh"],
                    f"Mesh asset[{idx}].mesh",
                    {"vertices", "pieces"},
                )
                for vi, vert in enumerate(mrow.get("vertices", [])):
                    closed_dict(
                        vert,
                        f"Mesh asset[{idx}].vertices[{vi}]",
                        {"x", "y", "z", "u", "v"},
                        {"x", "y", "z", "u", "v"},
                    )
                for pi, piece in enumerate(mrow.get("pieces", [])):
                    closed_dict(
                        piece,
                        f"Mesh asset[{idx}].pieces[{pi}]",
                        {"ordinal", "indices", "pivot"},
                        {"ordinal"},
                    )

    if "playback" in root:
        pb = closed_dict(
            root["playback"],
            "Effect playback",
            {"duration", "mode", "loopStart"},
            {"duration"},
        )
        check_clock(pb["duration"], "playback.duration")
        if "mode" in pb and pb["mode"] not in VALID_PLAYBACK_MODES:
            fail(f"playback.mode unsupported: {pb['mode']!r}")
        if "loopStart" in pb:
            check_clock(pb["loopStart"], "playback.loopStart")

    if "controls" in root:
        ctrls = root["controls"]
        if not isinstance(ctrls, list):
            fail("controls must be a list")
        for idx, ctrl in enumerate(ctrls):
            crow = closed_dict(
                ctrl,
                f"Effect control[{idx}]",
                {"parameter", "label"},
                {"parameter", "label"},
            )
            if not isinstance(crow["parameter"], str) or not isinstance(crow["label"], str):
                fail(f"Effect control[{idx}] parameter and label must be strings")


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

        # Verify generated zip opens cleanly, has effects.json, and excludes UI preview files
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            if "effects.json" not in names:
                raise RuntimeError(f"Missing effects.json in {zip_path}")
            validate_effects_json(zf.read("effects.json"), effect_id, set(names))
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
