# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Pin the two release layouts independently of the builders. Check repeatability, rejected
#          source and output mutations, and the three offline CLIs in an unpacked skill.
# SCOPE: public skill files and disposable roots only; no checkout changes, archive data or installs.
# DEPENDS: Python 3.8+ stdlib, scripts/build_zip.py and scripts/build_directory.py.
# LINKS: V-M-BUILD-ZIP; V-M-BUILD-DIRECTORY; R-DIRECTORY; R-TEXT-ONLY; R-LINT-STYLE.cli.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# DistributionTest: clean builds, exact paths, bytes, limits, caches, links and mutations.
# UnpackedCliTest: run identical inputs against source and ZIP in isolated Python processes.
# END_MODULE_MAP
import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = "skills/humanizer-ru"
MANIFEST = ".claude-plugin/plugin.json"
ICON = ".claude-plugin/icon.png"
LIMIT = 262144

# Review these release expectations separately from scripts/skill_files.py. No glob, listing()
# or other producer output is an oracle for what *should* ship.
SKILL_V1 = (
    "SKILL.md", "references/detectors.md", "references/examples.md", "references/genres.md",
    "references/interview.md", "references/longform.md", "references/patterns.md",
    "scripts/check_facts.py", "scripts/clean_paste.py", "scripts/lint_style.py", "scripts/rules.json",
)
ZIP_V1 = sorted("humanizer-ru/" + rel for rel in SKILL_V1)
PLUGIN = (MANIFEST, ICON, "LICENSE", "README.md", "README.en.md")
DIRECTORY_V1 = sorted(list(PLUGIN) + [SKILL + "/" + rel for rel in SKILL_V1])


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_zip = _load("build_zip")
build_directory = _load("build_directory")


def _put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def _source(root, reverse=False):
    # Both READMEs exercise local and off-tree destinations without needing the repository's
    # unrelated link targets. Only the files of this public distribution are copied.
    for rel in reversed(DIRECTORY_V1) if reverse else DIRECTORY_V1:
        if rel.startswith("README"):
            data = (rel + '\n[текст](docs/guide.md#top "глава") [папка](docs/)\n'
                    '[навык](skills/humanizer-ru/SKILL.md) ` [код](docs/) `\n').encode()
        else:
            data = (ROOT / rel).read_bytes()
        _put(root / rel, data)
        if reverse:
            os.utime(root / rel, (1000000000, 1000000000))
    _put(root / "docs/guide.md", b"# Guide\n")
    return root


class _Scratch(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        self.src = _source(self.tmp / "исходники")


# START_BLOCK_ARTIFACTS
class DistributionTest(_Scratch):
    def test_reproducible_zip_and_directory(self):
        self.assertEqual(build_directory.listing(ROOT), DIRECTORY_V1)
        artifacts = []
        for i, root in enumerate((self.src, _source(self.tmp / "другие исходники", reverse=True))):
            originals = _snapshot(root)
            archive = self.tmp / ("skill%d.zip" % i)
            self.assertEqual(build_zip.build(archive, src=root / SKILL), ZIP_V1)
            with zipfile.ZipFile(archive) as zf:
                self.assertEqual(zf.namelist(), ZIP_V1)  # order, duplicates and directory entries too
                for entry in zf.infolist():
                    self.assertLess(entry.file_size, LIMIT)
                    self.assertEqual(entry.create_system, 3)  # Unix mode bits, including on Windows
                    self.assertEqual(entry.external_attr >> 16, 0o755 if entry.filename.endswith(".py") else 0o644)
                    self.assertEqual(zf.read(entry), originals["skills/" + entry.filename])
                facts = ast.parse(zf.read("humanizer-ru/scripts/check_facts.py"))
                self.assertFalse(any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(facts)))

            tree = self.tmp / ("directory%d" % i)
            self.assertEqual(build_directory.build(tree, root), DIRECTORY_V1)
            self.assertEqual(build_directory.verify(tree, root), [])
            actual = _snapshot(tree)
            self.assertEqual(sorted(actual), DIRECTORY_V1)
            for rel, data in actual.items():
                self.assertLess(len(data), 2 * 1024 * 1024 if rel == ICON else LIMIT)
                expected = originals[rel]
                if rel == MANIFEST:
                    for key in (b'name', b'displayName'):
                        field = b'  "' + key + b'": "humanizer-ru"'
                        self.assertEqual(expected.count(field), 1)
                        expected = expected.replace(field, field[:-1] + b'ssian"')
                elif rel in ("README.md", "README.en.md"):
                    base = b"https://github.com/Vladimir-Human/humanizer-ru/"
                    expected = expected.replace(b"](docs/guide.md", b"](" + base + b"blob/main/docs/guide.md")
                    expected = expected.replace(b"](docs/)", b"](" + base + b"tree/main/docs/)", 1)
                self.assertEqual(data, expected, rel)
            self.assertEqual(_snapshot(root), originals)
            artifacts.append((archive.read_bytes(), actual))
        self.assertEqual(artifacts[0], artifacts[1])

    def _reject(self, reason, directory_only=False):
        with tempfile.TemporaryDirectory(dir=self.tmp) as tmp:
            if not directory_only:
                archive = Path(tmp) / "previous.zip"
                archive.write_bytes(b"previous")
                with self.subTest(builder="zip"):
                    with self.assertRaises(SystemExit) as error:
                        build_zip.build(archive, src=self.src / SKILL)
                    self.assertIn(reason, str(error.exception))
                    self.assertEqual(archive.read_bytes(), b"previous")
            with self.subTest(builder="directory"):
                tree = Path(tmp) / "tree"
                with self.assertRaises(SystemExit) as error:
                    build_directory.build(tree, self.src)
                self.assertIn(reason, str(error.exception))
                self.assertFalse(tree.exists() and any(tree.iterdir()))

    def test_missing_required_files(self):
        for rel in DIRECTORY_V1:
            with self.subTest(missing=rel):
                path = self.src / rel
                saved = path.read_bytes()
                path.unlink()
                self._reject(path.name, directory_only=rel in PLUGIN)
                path.write_bytes(saved)

    def test_extra_files_and_explicit_cache_exceptions(self):
        skill = self.src / SKILL
        for rel in ("_tmp.py", "scripts/_tmp.py", "references/notes.md", "scripts/данные.txt"):
            with self.subTest(extra=rel):
                _put(skill / rel, b"not for distribution\n")
                self._reject(Path(rel).name)
                (skill / rel).unlink()
        for rel in ("scripts/__pycache__/a.pyc", "scripts/b.pyc", "SKILL.md.bak", "old.swp", ".DS_Store", "Thumbs.db"):
            _put(skill / rel, b"ignored\r\n")
        self.assertEqual(sorted(build_zip.build(self.tmp / "skill.zip", skill)), ZIP_V1)
        self.assertEqual(build_directory.build(self.tmp / "tree", self.src), DIRECTORY_V1)

    def test_limits_are_strict_in_bytes_before_and_after_rewriting(self):
        path = self.src / SKILL / "scripts/check_facts.py"
        near_limit = path.read_bytes() + b"\n#"
        path.write_bytes(near_limit.ljust(LIMIT - 1, b" "))
        build_zip.build(self.tmp / "skill.zip", self.src / SKILL)
        build_directory.build(self.tmp / "tree", self.src)
        for raw in ("я".encode() * (LIMIT // 2), b"a" * (LIMIT + 1), b"a\r\n"):
            with self.subTest(size=len(raw)):
                path.write_bytes(raw)
                self._reject(path.name)
        path.write_bytes(near_limit)
        (self.src / "README.md").write_bytes(b"[guide](docs/)\n".ljust(LIMIT - 1, b"x"))
        self._reject("README.md", directory_only=True)

    def test_source_links_and_escaping_targets(self):
        # Link targets stay in our scratch space, never in a user's folders.
        for rel in (SKILL + "/SKILL.md", SKILL + "/references", SKILL, MANIFEST, ".claude-plugin"):
            with self.subTest(link=rel):
                path = self.src / rel
                target = self.tmp / "цель"
                path.rename(target)
                try:
                    path.symlink_to(target, target_is_directory=target.is_dir())
                    self._reject("ссылк", directory_only=not rel.startswith(SKILL))
                finally:
                    if path.is_symlink():
                        path.unlink()
                    target.rename(path)
        (self.src / "README.md").write_bytes(b"[bad](../outside)\n")
        self._reject("../outside", directory_only=True)
        (self.src / "README.md").write_bytes(b"ok\n")
        manifest = self.src / MANIFEST
        manifest.write_bytes(manifest.read_bytes().replace(b"./.claude-plugin/icon.png", b"./../outside.png"))
        self._reject("icon", directory_only=True)

    def test_verify_is_not_a_second_glob_of_the_source(self):
        tree = self.tmp / "tree"
        build_directory.build(tree, self.src)
        for rel, data in ((SKILL + "/scripts/_tmp.py", b"extra\n"), (SKILL + "/references/genres.md", None),
                          (SKILL + "/scripts/rules.json", b"{}\n"), ("README.en.md", b"other\n")):
            with self.subTest(path=rel):
                paths = [tree / rel]
                if rel.endswith(("_tmp.py", "genres.md")):
                    paths.append(self.src / rel)  # a mirrored omission or extra must still fail
                saved = {p: p.read_bytes() if p.exists() else None for p in paths}
                for path in paths:
                    path.unlink() if data is None else path.write_bytes(data)
                self.assertIn(rel, "\n".join(build_directory.verify(tree, self.src)))
                for path, original in saved.items():
                    path.unlink() if original is None else path.write_bytes(original)
# END_BLOCK_ARTIFACTS


# START_BLOCK_CLI
class UnpackedCliTest(_Scratch):
    def setUp(self):
        super().setUp()
        archive = self.tmp / "install.zip"
        build_zip.build(archive, self.src / SKILL)
        install = self.tmp / "распакованный навык"
        with zipfile.ZipFile(archive) as zf:
            self.assertEqual(sorted(zf.namelist()), ZIP_V1)
            zf.extractall(install)
        self.scripts = (self.src / SKILL / "scripts", install / "humanizer-ru/scripts")

    def _both(self, command, args, code, files, stdin=b"", after=None):
        results = []
        for scripts in self.scripts:
            with tempfile.TemporaryDirectory(dir=self.tmp, prefix="рабочая папка ") as tmp:
                work = Path(tmp)
                for name, data in files.items():
                    _put(work / name, data)
                # No site packages, inherited PYTHONPATH, script directory or checkout on sys.path.
                env = {key: tmp for key in ("TEMP", "TMP", "TMPDIR", "HOME", "USERPROFILE")}
                if os.name == "nt":
                    env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
                result = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", "-I", "-S", str(scripts / command), *args],
                    cwd=work, env=env, input=stdin, capture_output=True,
                )
                err = result.stderr.decode("utf-8")
                self.assertEqual(result.returncode, code, (command, args, err))
                self.assertNotIn("Traceback", err)
                if code == 2:
                    self.assertTrue(err)
                    self.assertEqual(result.stdout, b"")
                self.assertEqual(_snapshot(work), files if after is None else after)
                # OSError uses repr(filename) (doubled backslashes on Windows).
                for path in (str(scripts), tmp):
                    err = err.replace(repr(path)[1:-1], "<path>").replace(path, "<path>")
                results.append((result.stdout, err))
        self.assertEqual(results[0], results[1], (command, args))
        return results[1]

    def test_facts_clean_checks_errors_and_stdin(self):
        cmd, before, after = "check_facts.py", "До правки.txt", "После правки.txt"
        files = {before: "Возврат возможен только с чеком.\r\n".encode(),
                 after: "Возврат возможен с чеком.\r\n".encode()}
        out, err = self._both(cmd, ["-", after, "--json"], 0, files, files[before])
        report = json.loads(out)
        self.assertEqual((report["errors"], err), ([], ""))
        self.assertTrue(report["checks"])
        out, _ = self._both(cmd, [before, "-", "--json"], 0, files, files[before])
        self.assertEqual((json.loads(out)["errors"], json.loads(out)["checks"]), ([], []))
        files = {before: "Марине выдали 18 бланков, а Лидии оставили 12.\r\n".encode(),
                 after: "Марине выдали 12 бланков, а Лидии оставили 18.\r\n".encode()}
        out, _ = self._both(cmd, [before, after, "--json"], 1, files)
        self.assertTrue(json.loads(out)["errors"])
        _, err = self._both(cmd, ["-", "-"], 2, files)
        self.assertIn("stdin", err)

    def test_clean_preserves_crlf_and_check_is_read_only(self):
        cmd, name = "clean_paste.py", "Текст ёжика.txt"
        dirty = "Ёжик\u200b дома.\r\nВсё хорошо.\r\n".encode()
        clean = "Ёжик дома.\r\nВсё хорошо.\r\n".encode()
        files = {name: dirty}
        out, _ = self._both(cmd, [name, "--check"], 1, files)
        self.assertEqual(out, b"")
        out, _ = self._both(cmd, [name, "--check", "--json"], 1, files)
        self.assertEqual(json.loads(out), {"file": name, "changed": True, "counts": {"invisible": 1}})
        out, _ = self._both(cmd, ["-"], 1, files, dirty)
        self.assertEqual(out, clean)
        self._both(cmd, [name, "--in-place"], 1, files, after={name: clean, name + ".bak": dirty})
        self._both(cmd, [name, "--check"], 0, {name: clean})
        self._both(cmd, [name, "--in-place", "--check"], 2, files)

    def test_lint_threshold_is_opt_in_and_rules_are_local(self):
        cmd, name = "lint_style.py", "Проверка стиля.txt"
        files = {name: "Важно отметить, что всё готово.\r\n".encode()}
        out, _ = self._both(cmd, ["-", "--json"], 0, files, files[name])
        self.assertIn("empty_opener", {hit["id"] for hit in json.loads(out)["hits"]})
        out, _ = self._both(cmd, [name, "--json"], 0, files)
        score = json.loads(out)["score"]
        self.assertIn(type(score), (int, float))
        self.assertGreater(score, 0)
        for threshold, code in (("0", 1), (str(score), 0)):
            result, _ = self._both(cmd, [name, "--json", "--max-score", threshold], code, files)
            self.assertEqual(json.loads(result), json.loads(out))
        for scripts in self.scripts:
            (scripts / "rules.json").unlink()  # only disposable copies
        _, err = self._both(cmd, [name, "--json"], 2, files)
        self.assertIn("rules.json", err)

    def test_invalid_utf8_never_changes_files(self):
        name, other = "Сбой ввода.txt", "Копия текста.txt"
        files = {name: b"\xff\xfe\r\n", other: b"ok\r\n", name + ".bak": b"keep"}
        for cmd, extra in (("check_facts.py", [other]), ("clean_paste.py", []), ("lint_style.py", [])):
            for source in (name, "-"):
                with self.subTest(command=cmd, source=source):
                    args = [source, *extra, "--json"]
                    if source == name and cmd == "clean_paste.py":
                        args.append("--in-place")
                    _, err = self._both(cmd, args, 2, files, files[name])
                    self.assertIn("utf-8", err.lower())
# END_BLOCK_CLI


if __name__ == "__main__":
    unittest.main()
