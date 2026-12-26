#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Build dist/humanizer-ru-skill.zip for Claude.ai upload and manual installs:
#          one top-level folder humanizer-ru/ with SKILL.md, references/ and scripts/.
# SCOPE: packaging only; exact v1 paths, UTF-8/LF text under 256 KiB per file, no links or
#        out-of-tree files, platform-independent ZIP metadata and atomic replacement.
# DEPENDS: Python 3.8+ stdlib; scripts/skill_files.py.
# LINKS: M-BUILD-ZIP; V-M-BUILD-ZIP.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# ZIP_FILES_V1: required archive paths in stable POSIX order, independent of source discovery.
# build: validate the complete source, then write a deterministic zip atomically.
# main: CLI `build_zip.py [OUT]`; --help exits 0.
# END_MODULE_MAP
from __future__ import annotations

import argparse
import importlib.util
import os
import sys
import tempfile
import zipfile
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "skills" / "humanizer-ru"
# Support both the standalone CLI and loading by filename without relying on cwd or sys.path.
_spec = importlib.util.spec_from_file_location("skill_files", Path(__file__).with_name("skill_files.py"))
skill_files = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(skill_files)
SKIP_SUFFIXES = skill_files.SKIP_SUFFIXES
SKIP_NAMES = skill_files.SKIP_NAMES
ZIP_FILES_V1 = tuple("humanizer-ru/" + rel for rel in skill_files.SKILL_FILES_V1)


# START_BLOCK_BUILD
# START_CONTRACT: build
# PURPOSE: Do not replace a good archive with a partial, polluted or oversized release.
# INPUTS: output path and skill root, not a repository root.
# OUTPUTS: ordered ZIP entry names; invalid inputs stop the build with SystemExit.
# SIDE_EFFECTS: after validation, write a temporary file beside out and atomically replace out.
# END_CONTRACT: build
def build(out: Path, src: Path = SRC) -> list:
    skill_files.check_location(out)
    found = skill_files.inventory(src, ignore_junk=True)
    skill_files.require_exact(("humanizer-ru/" + rel for rel in found), ZIP_FILES_V1)
    entries = []
    for arc in ZIP_FILES_V1:
        if not arc.isascii():
            raise SystemExit("Не-ASCII имя файла в архиве: %s" % arc)
        rel = arc.split("/", 1)[1]
        entries.append((arc, skill_files.read_member(src, rel)))

    out.parent.mkdir(parents=True, exist_ok=True)
    names = []
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=out.parent, prefix=".tmp-", suffix=".zip", delete=False) as fh:
            tmp_path = Path(fh.name)
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for arc, raw in entries:
                info = zipfile.ZipInfo(arc, date_time=(2026, 1, 1, 0, 0, 0))
                info.create_system = 3  # Unix modes even if the builder runs on Windows
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (0o755 if arc.endswith(".py") else 0o644) << 16
                zf.writestr(info, raw)
                names.append(arc)
        os.replace(tmp_path, out)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink()
    return names
# END_BLOCK_BUILD


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Собрать ZIP-архив навыка humanizer-ru для Claude.ai.")
    ap.add_argument("out", nargs="?", default=str(ROOT / "dist" / "humanizer-ru-skill.zip"),
                    help="Путь к выходному архиву (по умолчанию dist/humanizer-ru-skill.zip)")
    args = ap.parse_args(argv)
    out = Path(args.out)
    names = build(out)
    print("%s: %d файлов" % (out, len(names)))
    for n in names:
        print("  " + n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
