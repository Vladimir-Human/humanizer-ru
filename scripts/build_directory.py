#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Build the plugin-only tree for Anthropic's plugin directory: the manifest and icon, the
#          skill, both READMEs and the LICENSE. It is committed to the git branch `directory`. The
#          portal's Validate and the later security scan read that branch, so eval/, scripts/,
#          tests/ and the maintainers' notes (they name the icon, read FAL_KEY and add up to more
#          than 1800 files) are not what a reviewer holds the listing for.
# SCOPE: building and checking the tree. Making the branch is the git recipe in AGENTS.md. A README
#        link to a path that is not in the tree becomes an absolute link to that path on main.
#        The tree's plugin.json gets the directory's own name (DIRECTORY_NAME): the portal holds
#        the name humanizer-ru as a look-alike of other plugins named humanizer, and passes
#        humanizer-russian (portal Validate, 2026-10-29). main and the GitHub marketplace keep
#        humanizer-ru. The release layout is fixed independently of the checkout. Validate every
#        input and both README and manifest transformations before writing any file.
# DEPENDS: Python 3.8+ stdlib; scripts/skill_files.py.
# LINKS: M-BUILD-DIRECTORY; V-M-BUILD-DIRECTORY; R-DIRECTORY.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# DIRECTORY_FILES_V1 / listing: declared plugin paths (relative, with /) checked against inputs.
# map_links: apply a function to the target of every inline markdown link outside code fences and inline code spans.
# rewrite_links: a relative link that leaves the tree becomes an absolute link to main on GitHub.
# rename_plugin: plugin.json text with name and displayName set to DIRECTORY_NAME, every other byte kept.
# _prepared / build: prepare the exact bytes, then write into an empty folder, return the file list.
# verify: list of problems for a built tree (files that should not be there or are missing, CRLF,
#         binaries, secret/network API strings, inline/HTML/reference links that lead nowhere,
#         unexpected byte changes, the icon named in another file, the directory's limits).
# main: CLI `build_directory.py <out>`; --help exits 0, clean exits 0, problems exit 1.
# END_MODULE_MAP
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import posixpath
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

ROOT = Path(__file__).resolve().parents[1]
# Support both the standalone CLI and loading by filename without relying on cwd or sys.path.
_spec = importlib.util.spec_from_file_location("skill_files", Path(__file__).with_name("skill_files.py"))
skill_files = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(skill_files)
MANIFEST = ".claude-plugin/plugin.json"
ICON = ".claude-plugin/icon.png"
FILES = (MANIFEST, ICON, "README.md", "README.en.md", "LICENSE")
SKILL = "skills/humanizer-ru"
DIRECTORY_FILES_V1 = tuple(sorted(FILES + tuple(SKILL + "/" + name for name in skill_files.SKILL_FILES_V1)))
DOCS = ("README.md", "README.en.md")  # the files whose links are made to resolve inside the tree
DIRECTORY_NAME = "humanizer-russian"  # plugin name and displayName in the tree, see SCOPE
LINK_REF = "main"
MAX_FILES = 512  # the portal screens the first 512 files by path
MAX_BYTES = skill_files.MAX_BYTES
SKIP_SUFFIXES = skill_files.SKIP_SUFFIXES
SKIP_NAMES = skill_files.SKIP_NAMES
LINK = re.compile(r"(\]\()([^)\s]+)((?:\s+\"[^\"]*\")?\))")
HTML_LINK = re.compile(r'<(?:a|img)\b[^>]*?\b(?:href|src)=["\']([^"\']+)["\']', re.I)
REF_LINK = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?([^\s>]+)>?")
OUTSIDE = re.compile(r"(?:[a-z][a-z0-9+.-]*:|#|/)", re.I)  # https:, mailto:, #anchor, /from-root
FORBIDDEN_STRINGS = re.compile(r"\b(?:FAL_KEY|API_KEY|os\.environ|urllib\.request|subprocess|socket)\b")


# START_BLOCK_LINKS
# Inline links `[text](target "title")` and images are rewritten by map_links; verify() additionally
# scans HTML `<a>`/`<img>` and reference-style `[label]: target` links so no broken link slips past.
# Both helpers skip fenced code blocks and CommonMark inline backtick code spans in O(N) linear time.
def _split_inline_code(line: str) -> list:
    """Split a non-fenced Markdown line into (is_code, text) segments in O(N) time."""
    if "`" not in line:
        return [(False, line)]
    runs = []
    i = 0
    n = len(line)
    while i < n:
        if line[i] == "`":
            j = i + 1
            while j < n and line[j] == "`":
                j += 1
            runs.append((i, j, j - i))
            i = j
        else:
            i += 1
    by_len: dict = {}
    for idx, (_s, _e, rlen) in enumerate(runs):
        by_len.setdefault(rlen, []).append(idx)
    heads = {rlen: 0 for rlen in by_len}

    parts = []
    pos = 0
    r_idx = 0
    r_cnt = len(runs)
    while r_idx < r_cnt:
        s, _e, rlen = runs[r_idx]
        idx_list = by_len[rlen]
        h = heads[rlen]
        while h < len(idx_list) and idx_list[h] <= r_idx:
            h += 1
        heads[rlen] = h
        if h < len(idx_list):
            close_idx = idx_list[h]
            _cs, ce, _clen = runs[close_idx]
            if s > pos:
                parts.append((False, line[pos:s]))
            parts.append((True, line[s:ce]))
            pos = ce
            r_idx = close_idx + 1
        else:
            r_idx += 1
    if pos < n:
        parts.append((False, line[pos:]))
    return parts


def map_links(text: str, fn) -> str:
    out, fenced = [], False
    for line in text.split("\n"):
        if re.match(r"\s{0,3}(```|~~~)", line):
            fenced = not fenced
        elif not fenced:
            segs = _split_inline_code(line)
            line = "".join(
                seg if is_code else LINK.sub(lambda m: m.group(1) + fn(m.group(2)) + m.group(3), seg)
                for is_code, seg in segs
            )
        out.append(line)
    return "\n".join(out)


def _scan_extra_md_links(text: str, fn) -> None:
    """Scan HTML <a href>/<img> and reference-style [label]: target links outside code fences and inline code."""
    fenced = False
    for line in text.split("\n"):
        if re.match(r"\s{0,3}(```|~~~)", line):
            fenced = not fenced
            continue
        if fenced:
            continue
        prose = "".join(" " if is_code else seg for is_code, seg in _split_inline_code(line))
        for m in HTML_LINK.finditer(prose):
            fn(m.group(1))
        rm = REF_LINK.match(prose)
        if rm:
            fn(rm.group(1))


def _resolve(rel: str, target: str) -> str:
    """Path of a relative link target from the repository root, without the #fragment."""
    return posixpath.normpath(posixpath.join(posixpath.dirname(rel), target.partition("#")[0]))


def _in_tree(path: str, names) -> bool:
    return path in names or any(name.startswith(path + "/") for name in names)


def rewrite_links(text: str, rel: str, root: Path, base: str, names) -> str:
    def fix(target: str) -> str:
        if OUTSIDE.match(target):
            return target
        full = _resolve(rel, target)
        if _in_tree(full, names):
            return target
        path, sep, frag = target.partition("#")
        # Public sparse checkouts (ci.yml) and isolated public copies omit eval/ (R-HOLDOUT).
        if full == "eval" and path == "eval/" and not os.path.lexists(root / "eval"):
            skill_files.check_location(root)
            if not skill_files.member(root, SKILL + "/SKILL.md").is_file():
                raise SystemExit("Missing ordinary SKILL.md for public eval/ link")
            is_dir = True
        else:
            try:
                src = skill_files.member(root, full)
            except SystemExit as exc:
                raise SystemExit("%s: проверьте ссылку %s. %s" % (rel, target, exc)) from None
            is_dir = src.is_dir()
            if path.endswith("/") and not is_dir:
                raise SystemExit("%s: directory link points to a file: %s" % (rel, target))
        return "%s/%s/%s/%s%s%s%s" % (base, "tree" if is_dir else "blob", LINK_REF, full,
                                      "/" if path.endswith("/") else "", sep, frag)
    return map_links(text, fix)
# END_BLOCK_LINKS


# START_BLOCK_BUILD
def rename_plugin(text: str) -> str:
    """plugin.json for the directory: name and displayName replaced, every other byte kept."""
    for key in ("name", "displayName"):
        # two spaces and the key at the start of the line: the author's "name" sits inside a line
        text, n = re.subn(r'^(  "%s": ")[^"]*(")' % key, r"\g<1>%s\g<2>" % DIRECTORY_NAME, text, flags=re.M)
        if n != 1:
            raise SystemExit("%s: поле %s должно быть одно, а найдено %d" % (MANIFEST, key, n))
    return text


def _manifest_problems(plugin: dict, names) -> list:
    # These values are data, not permission to stat or open arbitrary paths on the machine.
    problems = []
    for key in ("icon", "skills"):
        value = plugin.get(key)
        path = value[2:].rstrip("/") if isinstance(value, str) and value.startswith("./") else ""
        if not _in_tree(path, names) or (key == "icon" and path != ICON):
            problems.append("%s: %s ведёт на %s, нужен путь внутри дерева плагина" % (MANIFEST, key, value))
    return problems


def _sources(root: Path) -> tuple:
    skill_files.check_location(root)
    data = {rel: skill_files.read_member(root, rel, icon=rel == ICON) for rel in FILES}
    try:
        plugin = json.loads(data[MANIFEST])
    except ValueError as exc:
        raise SystemExit("%s: ошибка JSON: %s" % (MANIFEST, exc)) from None
    if not isinstance(plugin, dict) or not isinstance(plugin.get("repository"), str):
        raise SystemExit("%s: укажите адрес репозитория в поле repository" % MANIFEST)

    skill = skill_files.member(root, SKILL)
    found = skill_files.inventory(skill, ignore_junk=True)
    paths = sorted(list(FILES) + [SKILL + "/" + rel for rel in found])
    # The directory API also serves as a dry-run validator for other, unversioned plain-text
    # plugins. They have no release layout; verify() diagnoses their portal limits. Never use
    # that mode for the release root, either product name, a versioned manifest or a code tree.
    preview = (root.resolve() != ROOT and "version" not in plugin
               and plugin.get("name") not in (None, "humanizer-ru", DIRECTORY_NAME)
               and "SKILL.md" in found and not any("/" in n or n.lower().endswith(".py") for n in found))
    if not preview:
        skill_files.require_exact(paths, DIRECTORY_FILES_V1)
    problems = _manifest_problems(plugin, paths)
    if problems:
        raise SystemExit("\n".join(problems))
    for rel in found:
        path = SKILL + "/" + rel
        data[path] = (skill_files.member(skill, rel).read_bytes() if preview
                      else skill_files.read_member(skill, rel))
    return plugin, {name: data[name] for name in paths}


def listing(root: Path) -> list:
    return list(_sources(root)[1])


def _prepared(root: Path) -> tuple:
    plugin, data = _sources(root)
    base = re.sub(r"(\.git)?/*$", "", plugin["repository"])
    for rel in (*DOCS, MANIFEST):
        text = data[rel].decode("utf-8")
        text = rename_plugin(text) if rel == MANIFEST else rewrite_links(text, rel, root, base, data)
        data[rel] = text.encode("utf-8")
        skill_files.check_bytes(rel, data[rel])  # absolute URLs and the longer name can cross the cap
    return plugin, data


def build(out: Path, root: Path = ROOT) -> list:
    skill_files.check_location(out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise SystemExit("%s не пуста: дерево собирается только в пустую папку" % out)
    _, data = _prepared(root)
    for rel, raw in data.items():
        dst = out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(raw)
    return list(data)
# END_BLOCK_BUILD


# START_BLOCK_VERIFY
# START_CONTRACT: verify
# PURPOSE: Verify the materialized files, including the only three permitted transformations.
# INPUTS: output tree and original repository root.
# OUTPUTS: list of diagnostics, empty on success; unsafe paths stop traversal.
# SIDE_EFFECTS: reads only, never follows a path supplied by the output manifest or README.
# END_CONTRACT: verify
def verify(out: Path, root: Path = ROOT) -> list:
    problems = []
    try:
        found = skill_files.inventory(out)
        source, want = _prepared(root)
    except SystemExit as exc:
        return [str(exc)]
    for rel in sorted(set(found) - set(want)):
        problems.append("%s: лишний файл, его нет в списке плагина" % rel)
    for rel in sorted(set(want) - set(found)):
        problems.append("%s: файла нет в собранной папке" % rel)
    if len(found) > MAX_FILES:
        problems.append("файлов %d, а каталог проверяет только первые %d" % (len(found), MAX_FILES))

    actual = {}
    for rel in found:
        if rel not in want:
            continue
        try:
            actual[rel] = skill_files.read_member(out, rel, icon=rel == ICON)
        except SystemExit as exc:
            problems.append(str(exc))
    try:
        plugin = json.loads(actual[MANIFEST])
        if not isinstance(plugin, dict):
            raise ValueError
    except (KeyError, ValueError):
        plugin = {}
        problems.append("%s не читается" % MANIFEST)
    if (plugin != dict(source, name=DIRECTORY_NAME, displayName=DIRECTORY_NAME)
            or actual.get(MANIFEST) != want[MANIFEST]):
        problems.append("%s: не совпадает с plugin.json репозитория, допустимо отличие только в name и displayName (%s)"
                        % (MANIFEST, DIRECTORY_NAME))
    problems.extend(_manifest_problems(plugin, actual))
    if ICON in actual and actual[ICON] != want[ICON]:
        problems.append("%s: иконка отличается от иконки в репозитории" % ICON)

    def look(rel: str):
        def check(target: str) -> str:
            full = _resolve(rel, target)
            if not OUTSIDE.match(target) and not _in_tree(full, actual):
                problems.append("%s: ссылка %s не ведёт ни на какой файл дерева" % (rel, target))
            return target
        return check

    for rel, raw in actual.items():
        if rel == ICON:
            continue
        if rel != MANIFEST and raw != want[rel]:
            problems.append("%s: содержимое отличается от ожидаемого после сборки" % rel)
        # the portal holds the listing for any file that names an image it cannot read as code
        if rel != MANIFEST and posixpath.basename(ICON).encode() in raw:
            problems.append("%s: называет файл иконки %s, каталог за это придерживает плагин" % (rel, ICON))
        text = raw.decode("utf-8")
        bad_tok = FORBIDDEN_STRINGS.search(text)
        if bad_tok:
            problems.append("%s: содержит запрещённую строку %s (секрет или сетевой/процессный API)" % (rel, bad_tok.group(0)))
        if rel.endswith(".md"):
            checker = look(rel)
            map_links(text, checker)
            _scan_extra_md_links(text, checker)
    return problems
# END_BLOCK_VERIFY


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Собрать дерево плагина для каталога Anthropic (ветка directory) в пустую папку.")
    ap.add_argument("out", help="Путь к пустой папке для собранного дерева")
    args = ap.parse_args(argv)
    out = Path(args.out)
    names = build(out)
    problems = verify(out)
    print("%s: %d файлов, %d байт" % (out, len(names), sum((out / n).stat().st_size for n in names)))
    for n in names:
        print("  " + n)
    for p in problems:
        print("ОШИБКА:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
