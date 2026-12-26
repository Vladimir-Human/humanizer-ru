# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Pin the public skill layout and check local packaging inputs before reading their bytes.
# SCOPE: shared by the two builders, not shipped. No links (including Windows junctions), path
#        escapes or special files. Only the explicitly ignored local debris is left out of a scan.
# DEPENDS: Python 3.8+ stdlib.
# LINKS: M-BUILD-ZIP; M-BUILD-DIRECTORY; R-DIRECTORY.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# SKILL_FILES_V1: reviewed paths relative to the skill, independent of the working tree.
# check_location / member: check roots and each path component before traversal or I/O.
# inventory / require_exact: enumerate actual regular files; compare with a declared layout.
# read_member / check_bytes: bounded reads and checks on source and transformed bytes.
# END_MODULE_MAP
from __future__ import annotations

import os
import stat
from pathlib import Path

# Layout version, not the product version. Change it deliberately when the shipped paths change.
SKILL_FILES_V1 = (
    "SKILL.md",
    "references/detectors.md",
    "references/examples.md",
    "references/genres.md",
    "references/interview.md",
    "references/longform.md",
    "references/patterns.md",
    "scripts/check_facts.py",
    "scripts/clean_paste.py",
    "scripts/lint_style.py",
    "scripts/rules.json",
)
SKIP_SUFFIXES = frozenset({".pyc", ".bak", ".swp"})
SKIP_NAMES = frozenset({".DS_Store", "Thumbs.db"})
MAX_BYTES = 256 * 1024  # exclusive, on uncompressed bytes, not characters
MAX_ICON_BYTES = 2 * 1024 * 1024  # the separate image limit in check_repo.py


# START_BLOCK_PATHS
def _mode(path: Path) -> int:
    try:
        info = path.lstat()
    except OSError as exc:
        raise SystemExit("Не удалось проверить %s: %s" % (path, exc)) from None
    # is_symlink() alone misses junctions, and Path.is_junction() requires Python 3.12.
    if stat.S_ISLNK(info.st_mode) or (os.name == "nt" and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise SystemExit("Символическая ссылка или точка повторной обработки запрещена: %s" % path)
    return info.st_mode


def check_location(path: Path) -> None:
    """Reject a redirected root (including a link above it) or output before using it."""
    if os.path.lexists(path):
        _mode(path)
    if path.resolve() != Path(os.path.abspath(path)):
        raise SystemExit("Путь проходит через ссылку: %s" % path)


def member(root: Path, rel: str) -> Path:
    """An existing POSIX relative path, never a Windows drive, stream or rooted path."""
    parts = rel.split("/")
    if "\\" in rel or ":" in rel or "\0" in rel or any(p in ("", ".", "..") for p in parts):
        raise SystemExit("Недопустимый путь в поставке: %s" % rel)
    path = root
    _mode(root)
    for part in parts:
        path = path / part
        _mode(path)
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        raise SystemExit("Путь выходит за пределы %s: %s" % (root, rel)) from None
    return path


# START_CONTRACT: inventory
# PURPOSE: Inspect a tree without descending through links or treating a failed scan as empty.
# INPUTS: root directory, ignore_junk only for a skill source, never for a built tree.
# OUTPUTS: sorted POSIX names or SystemExit; even a link with an ignored name is an error.
# SIDE_EFFECTS: directory and metadata reads only.
# END_CONTRACT: inventory
def inventory(root: Path, *, ignore_junk: bool = False) -> list:
    check_location(root)
    pending = [root]
    names = []
    while pending:
        folder = pending.pop()
        try:
            children = sorted(folder.iterdir())
        except OSError as exc:
            raise SystemExit("Не удалось прочитать папку %s: %s" % (folder, exc)) from None
        for path in children:
            mode = _mode(path)
            if stat.S_ISDIR(mode):
                pending.append(path)
                continue
            if not stat.S_ISREG(mode):
                raise SystemExit("Нужен обычный файл: %s" % path)
            rel = path.relative_to(root)
            if ignore_junk and ("__pycache__" in rel.parts or path.suffix in SKIP_SUFFIXES or path.name in SKIP_NAMES):
                continue
            names.append(rel.as_posix())
    return sorted(names)


def require_exact(names, required) -> None:
    actual, expected = set(names), set(required)
    extra = sorted(actual - expected)
    missing = sorted(expected - actual)
    if extra or missing:
        raise SystemExit("\n".join(["%s: лишний файл" % rel for rel in extra] +
                                   ["%s: нет обязательного файла" % rel for rel in missing]))
# END_BLOCK_PATHS


# START_BLOCK_BYTES
def check_bytes(rel: str, data: bytes, *, icon: bool = False) -> None:
    limit = MAX_ICON_BYTES if icon else MAX_BYTES
    if len(data) >= limit:
        size = "больше" if len(data) > limit else "ровно"
        raise SystemExit("%s: %s %d КиБ, размер должен быть меньше %d байт" % (rel, size, limit // 1024, limit))
    if icon:
        return
    if b"\0" in data:
        raise SystemExit("%s: двоичный файл, нужен текст в UTF-8" % rel)
    if b"\r" in data:
        raise SystemExit("%s: переводы строк CRLF или CR, нужны LF" % rel)
    if data.startswith(b"\xef\xbb\xbf"):
        raise SystemExit("%s: сохраните файл в UTF-8 без BOM" % rel)
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise SystemExit("%s: файл не читается в UTF-8" % rel) from None


def read_member(root: Path, rel: str, *, icon: bool = False) -> bytes:
    path = member(root, rel)
    if not path.is_file():
        raise SystemExit("%s: нужен обычный файл" % rel)
    try:
        with path.open("rb") as stream:
            data = stream.read((MAX_ICON_BYTES if icon else MAX_BYTES) + 1)
    except OSError as exc:
        raise SystemExit("Не удалось прочитать %s: %s" % (rel, exc)) from None
    check_bytes(rel, data, icon=icon)
    return data
# END_BLOCK_BYTES
