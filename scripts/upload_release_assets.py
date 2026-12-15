#!/usr/bin/env python3
"""Upload release assets to a GitHub Release concurrently with retries & verification."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import mimetypes
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def gh_token() -> str:
    return subprocess.check_output(["gh", "auth", "token"], text=True).strip()


def api_json(url: str, token: str, method: str = "GET") -> object:
    req = urllib.request.Request(
        url,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "minicut-assets-uploader",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def find_release(repo: str, tag: str, token: str) -> dict:
    page = 1
    while True:
        items = api_json(
            f"https://api.github.com/repos/{repo}/releases?per_page=100&page={page}",
            token,
        )
        if not items:
            break
        for rel in items:
            if rel.get("tag_name") == tag:
                return rel
        if len(items) < 100:
            break
        page += 1
    raise RuntimeError(f"Release with tag_name={tag!r} not found in {repo}")


def list_release_assets(repo: str, release_id: int, token: str) -> dict[str, tuple[int, int]]:
    assets: dict[str, tuple[int, int]] = {}
    page = 1
    while True:
        items = api_json(
            f"https://api.github.com/repos/{repo}/releases/{release_id}/assets?per_page=100&page={page}",
            token,
        )
        if not items:
            break
        for asset in items:
            assets[asset["name"]] = (int(asset["id"]), int(asset["size"]))
        if len(items) < 100:
            break
        page += 1
    return assets


def delete_asset(repo: str, asset_id: int, token: str) -> None:
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/releases/assets/{asset_id}",
        method="DELETE",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "minicut-assets-uploader",
        },
    )
    with urllib.request.urlopen(req, timeout=30):
        pass


def upload_one(
    upload_base: str,
    repo: str,
    file_path: Path,
    token: str,
    existing: dict[str, tuple[int, int]],
    retries: int = 5,
) -> tuple[str, str]:
    name = file_path.name
    size = file_path.stat().st_size
    if name in existing:
        existing_id, existing_size = existing[name]
        if existing_size == size:
            return name, "skipped"
        delete_asset(repo, existing_id, token)

    ctype = "application/zip" if name.endswith(".zip") else (
        "application/json" if name.endswith(".json") else (
            mimetypes.guess_type(name)[0] or "application/octet-stream"
        )
    )
    data = file_path.read_bytes()
    url = f"{upload_base}?name={urllib.parse.quote(name)}"

    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                url,
                data=data,
                method="POST",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "Content-Type": ctype,
                    "Content-Length": str(size),
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "minicut-assets-uploader",
                },
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                if resp.status not in (200, 201):
                    raise RuntimeError(f"HTTP {resp.status}")
            return name, "uploaded"
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "ignore")
            # 422 already_exists can happen after a timeout right as upload succeeded
            if e.code == 422 and "already_exists" in body:
                return name, "exists"
            last_err = RuntimeError(f"HTTP {e.code} uploading {name}: {body[:200]}")
        except Exception as e:
            last_err = e
        time.sleep(min(2.0 * attempt, 10.0))
    raise RuntimeError(f"Failed uploading {name} after {retries} attempts: {last_err}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default="vantu03/minicut-assets")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--extra", type=Path, action="append", default=[])
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()

    token = gh_token()
    release = find_release(args.repo, args.tag, token)
    release_id = int(release["id"])
    upload_base = release["upload_url"].split("{", 1)[0]
    existing = list_release_assets(args.repo, release_id, token)

    files = sorted(p for p in args.dir.iterdir() if p.is_file() and not p.name.endswith(".tmp"))
    for extra in args.extra:
        if extra.is_file():
            files.append(extra)

    print(
        f"Uploading {len(files)} files to {args.repo} release {args.tag} "
        f"(id={release_id}, existing={len(existing)}, workers={args.workers})...",
        flush=True,
    )

    done = 0
    uploaded = 0
    skipped = 0
    failed: list[tuple[str, str]] = []
    start = time.time()

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {
            pool.submit(upload_one, upload_base, args.repo, fp, token, existing): fp
            for fp in files
        }
        for fut in concurrent.futures.as_completed(futs):
            fp = futs[fut]
            done += 1
            try:
                _, status = fut.result()
                if status == "skipped":
                    skipped += 1
                else:
                    uploaded += 1
            except Exception as e:
                failed.append((fp.name, str(e)))
                print(f"ERROR: {e}", file=sys.stderr, flush=True)
            if done % 50 == 0 or done == len(files):
                elapsed = time.time() - start
                print(
                    f"  [{done}/{len(files)}] uploaded={uploaded} skipped={skipped} "
                    f"failed={len(failed)} ({elapsed:.1f}s)",
                    flush=True,
                )

    if failed:
        print(f"FAILED {len(failed)} uploads.", file=sys.stderr)
        return 1

    # Verify every single expected file & exact byte size on the release
    final_assets = list_release_assets(args.repo, release_id, token)
    missing = []
    size_mismatch = []
    for fp in files:
        if fp.name not in final_assets:
            missing.append(fp.name)
        elif final_assets[fp.name][1] != fp.stat().st_size:
            size_mismatch.append(
                (fp.name, fp.stat().st_size, final_assets[fp.name][1])
            )

    if missing or size_mismatch:
        print(f"VERIFICATION FAILED: missing={missing[:5]}, mismatch={size_mismatch[:5]}", file=sys.stderr)
        return 1

    print(
        f"VERIFIED: all {len(files)} assets present on {args.repo}@{args.tag} with exact sizes!"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
