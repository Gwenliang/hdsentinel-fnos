#!/usr/bin/env python3
"""Build the fnOS .fpk package for hdsentinel-fnos."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import re
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
BUILD = ROOT / "build"
DIST = ROOT / "dist"
IGNORE_PARTS = {"__pycache__", ".git", ".DS_Store"}
IGNORE_SUFFIXES = {".pyc", ".pyo", ".log", ".db", ".db-wal", ".db-shm"}


def app_version() -> str:
    text = (APP / "server" / "app.py").read_text(encoding="utf-8")
    m = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    if not m:
        raise SystemExit("cannot find APP_VERSION in app/server/app.py")
    return m.group(1)


def _tarinfo(name: str, mode: int, is_dir: bool = False) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.mode = mode
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mtime = 0
    if is_dir:
        info.type = tarfile.DIRTYPE
    return info


def _file_mode(rel: Path) -> int:
    parts = rel.parts
    if len(parts) >= 2 and parts[0] == "bin" and rel.name in {"smartctl", "HDSentinel", "hds-sentinel"}:
        return 0o755
    if rel.as_posix() in ("server/app.py", "server/cli.py"):
        return 0o755
    return 0o644


def _should_include(path: Path) -> bool:
    if any(part in IGNORE_PARTS for part in path.parts):
        return False
    if path.suffix.lower() in IGNORE_SUFFIXES:
        return False
    if path.name in ("settings.json", "hdsentinel.db"):
        return False
    return True


def build_app_tgz() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.GNU_FORMAT) as tf:
        dirs = sorted((p for p in APP.rglob("*") if p.is_dir()), key=lambda p: p.as_posix())
        for d in dirs:
            rel = d.relative_to(APP)
            if any(part in IGNORE_PARTS for part in rel.parts):
                continue
            tf.addfile(_tarinfo(rel.as_posix(), 0o755, is_dir=True))
        files = sorted((p for p in APP.rglob("*") if p.is_file()), key=lambda p: p.as_posix())
        for f in files:
            rel = f.relative_to(APP)
            if not _should_include(rel):
                continue
            data = f.read_bytes()
            info = _tarinfo(rel.as_posix(), _file_mode(rel))
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    raw = buffer.getvalue()
    return gzip.compress(raw, compresslevel=9, mtime=0)


def build_fpk(app_tgz: bytes, manifest: bytes, version: str) -> bytes:
    entries: list[tuple[str, int, bytes | None]] = []
    entries.append(("cmd", 0o755, None))
    entries.append(("config", 0o755, None))
    entries.append(("manifest", 0o644, manifest))
    entries.append(("ICON.PNG", 0o644, (ROOT / "ICON.PNG").read_bytes()))
    entries.append(("ICON_256.PNG", 0o644, (ROOT / "ICON_256.PNG").read_bytes()))
    entries.append(("app.tgz", 0o644, app_tgz))
    for sub in ("cmd", "config"):
        base = ROOT / sub
        for f in sorted(p for p in base.rglob("*") if p.is_file()):
            rel = f.relative_to(ROOT).as_posix()
            mode = 0o755 if sub == "cmd" else 0o644
            entries.append((rel, mode, f.read_bytes()))

    # tar directories and files in a deterministic order (dirs first).
    entries.sort(key=lambda e: (e[0].count("/"), e[0]))
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.GNU_FORMAT) as tf:
        for name, mode, data in entries:
            if data is None:
                tf.addfile(_tarinfo(name, mode, is_dir=True))
            else:
                info = _tarinfo(name, mode)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
    raw = buffer.getvalue()
    return gzip.compress(raw, compresslevel=9, mtime=0)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build hdsentinel-fnos .fpk")
    parser.add_argument("--version", default="")
    args = parser.parse_args()

    version = args.version or app_version()
    BUILD.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)

    app_tgz = build_app_tgz()
    checksum = hashlib.md5(app_tgz).hexdigest()
    old_manifest = (BUILD / "manifest").read_text(encoding="utf-8") if (BUILD / "manifest").exists() else ""
    manifest = (ROOT / "scripts" / "manifest.in").read_text(encoding="utf-8")
    manifest = manifest.replace("__VERSION__", version).replace("__CHECKSUM__", checksum)
    (BUILD / "manifest").write_text(manifest, encoding="utf-8")
    (BUILD / "app.tgz").write_bytes(app_tgz)
    fpk = build_fpk(app_tgz, manifest.encode("utf-8"), version)
    out = DIST / f"hdsentinel-{version}.fpk"
    out.write_bytes(fpk)
    sha = hashlib.sha256(fpk).hexdigest()
    (DIST / "SHA256SUMS").write_text(f"{sha}  {out.name}\n", encoding="utf-8")

    print(f"version      : {version}")
    print(f"app.tgz      : {len(app_tgz):,} bytes (checksum {checksum})")
    print(f"fpk          : {out} ({len(fpk):,} bytes)")
    print(f"sha256       : {sha}")
    if old_manifest and old_manifest != manifest:
        print("manifest     : changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
