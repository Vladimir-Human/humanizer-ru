#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Check the offline tools distribution, including the console entry point, against
#          both the source scripts and the unpacked skill. Never import a checkout as the wheel.
# SCOPE: Public examples, temporary build inputs and damaged copies only; no pip, venv or network.
# DEPENDS: Python 3.8+ stdlib; local build and setuptools for the build step (REQUIRE_BUILD in CI).
# LINKS: M-BUILD-ZIP; M-CHECK-FACTS; M-CLEAN-PASTE; M-LINT-STYLE; R-FACTS; R-RECEIPT;
#        R-PASTE; R-LINT-STYLE.cli; R-TEXT-ONLY.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# _stage / _build: build only from the distribution inputs plus deliberately unrelated files.
# CliPackageTest: inspect the archives and compare bytes and exit codes in an isolated interpreter.
# END_MODULE_MAP
from __future__ import annotations

import importlib.metadata as metadata
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "packaging" / "humanizer_ru_tools"
SKILL = ROOT / "skills" / "humanizer-ru"
SCRIPTS = {"check": "check_facts.py", "clean": "clean_paste.py", "lint": "lint_style.py"}
PYTHON = [sys.executable, "-B", "-X", "utf8"]
ISOLATED = PYTHON + ["-I", "-S"]

# -I -S removes the current directory, PYTHONPATH and site-packages. Resolve the actual
# console_scripts record rather than assuming that the configured callable is cli.main.
ENTRY = """
import sys
from importlib import metadata
sys.path.insert(0, sys.argv.pop(1))
sys.argv[0] = 'humanizer-ru-tools'
dist = metadata.distribution(sys.argv[0])
entry, = (e for e in dist.entry_points if e.group == 'console_scripts' and e.name == sys.argv[0])
raise SystemExit(entry.load()())
"""


# START_BLOCK_BUILD
PAYLOAD = {
    "__init__.py": PACKAGE / "__init__.py",
    "__main__.py": PACKAGE / "__main__.py",
    "cli.py": PACKAGE / "cli.py",
    "skill/SKILL.md": SKILL / "SKILL.md",
    "prompt/chat.md": ROOT / "prompt" / "chat.md",
    **{"scripts/" + name: SKILL / "scripts" / name for name in (*SCRIPTS.values(), "rules.json")},
}
PAYLOAD["lint_paths.py"] = PACKAGE / "lint_paths.py"
BUILD_INPUTS = [ROOT / file for file in ("pyproject.toml", "MANIFEST.in", "LICENSE", "README.en.md")]
BUILD_INPUTS += [PACKAGE / "_build" / "guard.py", *PAYLOAD.values()]


def _stage(source: Path) -> None:
    for src in BUILD_INPUTS:
        dest = source / src.relative_to(ROOT)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    for name in ("README.md", "LICENSE.bak", "tests/test_dev.py", "prompt/chat.md.bak", "skills/humanizer-ru/SKILL.md.bak",
                 "skills/humanizer-ru/scripts/rules.json.bak", "skills/humanizer-ru/scripts/snapshots/old.py",
                 "packaging/humanizer_ru_tools/snapshots/old.py",
                 "packaging/humanizer_ru_tools/py.typed", "packaging/humanizer_ru_tools/cli.py.bak"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not for distribution\n")


def _build(source: Path, *targets: str) -> subprocess.CompletedProcess:
    work = str(source.parent)
    env = dict(os.environ, TMPDIR=work, TEMP=work, TMP=work, PYTHONDONTWRITEBYTECODE="1",
               PYTHONUTF8="1", PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    return subprocess.run(PYTHON + ["-m", "build", "--no-isolation", *targets], cwd=source, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8")
# END_BLOCK_BUILD


class CliPackageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get("REQUIRE_BUILD") and not all(importlib.util.find_spec(name)
                                                           for name in ("build", "setuptools")):
            raise unittest.SkipTest("Для локальной сборки нужны build и setuptools.")
        work = tempfile.TemporaryDirectory(dir=PACKAGE)
        cls.addClassCleanup(work.cleanup)
        cls.root = Path(work.name)
        source = cls.root / "source"
        _stage(source)
        result = _build(source, "--wheel", "--sdist")
        if result.returncode:
            raise AssertionError(result.stdout)
        cls.wheel, = (source / "dist").glob("*.whl")
        cls.sdist, = (source / "dist").glob("*.tar.gz")
        archive = cls.root / "skill.zip"
        subprocess.run(PYTHON + [str(ROOT / "scripts" / "build_zip.py"), str(archive)],
                       cwd=cls.root, check=True, stdout=subprocess.PIPE)
        with zipfile.ZipFile(archive) as skill:
            skill.extractall(cls.root / "zip")

    def setUp(self):
        case = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(case.cleanup)
        self.cwd = Path(case.name) / "мои тексты"
        self.cwd.mkdir()
        self.site = Path(case.name) / "site"
        with zipfile.ZipFile(self.wheel) as wheel:
            wheel.extractall(self.site)

    def test_distribution_scope_and_entry_points(self):
        dist, = metadata.distributions(path=[str(self.site)])
        self.assertEqual(dist.metadata["Name"], "humanizer-ru-tools")
        self.assertEqual(dist.metadata["Requires-Python"], ">=3.8")
        self.assertFalse(dist.requires)
        self.assertEqual({(e.group, e.name, e.value) for e in dist.entry_points}, {
            ("console_scripts", "humanizer-ru-tools", "humanizer_ru_tools.cli:main"),
            ("console_scripts", "humanizer-ru-lint-paths", "humanizer_ru_tools.lint_paths:main"),
        })
        base = "humanizer_ru_tools-" + dist.version
        self.assertEqual(self.wheel.name, base + "-py3-none-any.whl")
        info = base + ".dist-info/"
        with zipfile.ZipFile(self.wheel) as wheel:
            license_path = "licenses/LICENSE" if info + "licenses/LICENSE" in wheel.namelist() else "LICENSE"
            fields = ("METADATA", "RECORD", "WHEEL", "entry_points.txt", "top_level.txt", license_path)
            self.assertCountEqual(wheel.namelist(), [info + name for name in fields] +
                                  ["humanizer_ru_tools/" + path for path in PAYLOAD])
            for path, source in PAYLOAD.items():
                self.assertEqual(wheel.read("humanizer_ru_tools/" + path), source.read_bytes(), path)
        with tarfile.open(self.sdist) as archive:
            files = {entry.name.split("/", 1)[1] for entry in archive if entry.isfile()}
        self.assertEqual({name for name in files if not name.startswith("humanizer_ru_tools.egg-info/")},
                         {p.relative_to(ROOT).as_posix() for p in BUILD_INPUTS} | {"PKG-INFO", "setup.cfg"})

    def test_build_rejects_unexpected_module_and_missing_rules(self):
        for name in ("_tmp.py", "rules.json", "lint_paths.py"):
            with self.subTest(name=name):
                source = self.cwd / name.replace(".", "_")
                _stage(source)
                path = source / "skills" / "humanizer-ru" / "scripts" / name
                if name == "lint_paths.py":
                    path = source / "packaging" / "humanizer_ru_tools" / name
                if name == "_tmp.py":
                    path.write_bytes(b"# not a skill script\n")
                else:
                    path.unlink()
                result = _build(source, "--wheel")
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn(name, result.stdout)
                self.assertFalse(list((source / "dist").glob("*.whl")))

    # START_BLOCK_PARITY
    def _run(self, *args, data=b""):
        return subprocess.run([*ISOLATED, *args], cwd=self.cwd, input=data, capture_output=True)

    def _cli(self, *args, data=b""):
        return self._run("-c", ENTRY, self.site, *args, data=data)

    def _parity(self, code, command, *args, data=b""):
        script = SCRIPTS[command]
        direct = self._run(SKILL / "scripts" / script, *args, data=data)
        self.assertEqual(direct.returncode, code, direct.stderr)
        unpacked = self._run(self.root / "zip" / "humanizer-ru" / "scripts" / script, *args, data=data)
        installed = self._cli(command, *args, data=data)
        for result in (unpacked, installed):
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual(result.stderr, direct.stderr)
            self.assertEqual(result.stdout, direct.stdout)
        return installed

    def test_version_help_and_self_test(self):
        dist, = metadata.distributions(path=[str(self.site)])
        for option in ("version", "--version"):
            result = self._cli(option)
            self.assertEqual((result.returncode, result.stdout.decode().strip(), result.stderr), (0, dist.version, b""))
        for option in ("--help", "--self-test"):
            result = self._cli(option)
            self.assertEqual((result.returncode, result.stderr), (0, b""))
            self.assertIn("Самопроверка" if option == "--self-test" else "check", result.stdout.decode())
        for args in ((), ("unknown",), ("--self-test", "лишнее"), ("version", "--json")):
            result = self._cli(*args)
            self.assertEqual((result.returncode, result.stdout), (2, b""))
            self.assertTrue(result.stderr)
            self.assertNotIn(b"Traceback", result.stderr)

    def test_article_keeps_raw_and_direction_in_wheel(self):
        src, edit, ref = [self.cwd / name for name in ("до.txt", "после.txt", "статья.txt")]
        src.write_text("Обязательно проверьте журнал.", encoding="utf-8")
        ref.write_text("Проверьте журнал.", encoding="utf-8")
        edit.write_text("Проверьте журнал. --- Редактору: осталось 37 листов.", encoding="utf-8")
        default = self._cli("article", src, edit)
        self.assertEqual(default.returncode, 1, default.stderr)
        whole = json.loads(default.stdout)
        self.assertEqual(whole["raw"], whole["article"])
        self.assertIn(("added", "число", "37"), {(e["kind"], e["what"], e["detail"]) for e in whole["raw"]["errors"]})
        local = self._cli("article", src, edit, "--answer-body-file", ref)
        self.assertEqual(local.returncode, 0, local.stderr)
        scoped = json.loads(local.stdout)
        self.assertEqual(scoped["raw"], whole["raw"])
        self.assertEqual(scoped["article"]["errors"], [])
        self.assertEqual(scoped["decision"], "manual_checks")
        self.assertEqual([(c["kind"], c["what"]) for c in scoped["article"]["checks"]],
                         [("modality", "ослабление повелительной формы")])
        refused = self._cli("article", src, edit, "--answer-body-file", src)
        self.assertEqual(refused.returncode, 2)
        self.assertFalse(refused.stdout)
        self.assertTrue(refused.stderr)

    def test_check_reports_and_two_stdin(self):
        path = self.cwd / "после правки.txt"
        path.write_bytes("Нужно оплатить картой.\r\n".encode())
        self._parity(0, "check", path.name, path.name)
        result = self._parity(0, "check", "--json", "-", path.name, data="Можно оплатить картой.\r\n".encode())
        report = json.loads(result.stdout)
        self.assertTrue(report["checks"])
        self.assertFalse(report["errors"])
        self.assertIn("receipt_hint", report)
        price = self.cwd / "-до правки.txt"
        price.write_bytes("Цена 240 рублей.".encode())
        result = self._parity(1, "check", "--json", "--", price.name, "-", data="Цена 260 рублей.".encode())
        self.assertTrue(json.loads(result.stdout)["errors"])
        self._parity(2, "check", "-", "-", "--json")

    def test_clean_preserves_crlf_and_check_does_not_write(self):
        path = self.cwd / "черновик 1.txt"
        raw = "При\u200bвет!\r\nЕщё строка.\r\n".encode()
        path.write_bytes(raw)
        self.assertEqual(self._parity(1, "clean", "-", data=raw).stdout, raw.replace("\u200b".encode(), b""))
        self._parity(0, "clean", "--json", "-", "--exit-zero", data=raw)
        self._parity(1, "clean", "--check", path.name)
        self._parity(2, "clean", path.name, "--check", "--in-place")
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(list(self.cwd.iterdir()), [path])

    def test_lint_threshold_and_option_errors(self):
        data = "Важно отметить, что автобус приходит в 8:00.".encode()
        report = json.loads(self._parity(0, "lint", "--json", "-", data=data).stdout)
        self.assertGreater(report["score"], 0)
        self._parity(1, "lint", "-", "--max-score", "0", data=data)
        self._parity(0, "lint", "--max-score", str(report["score"]), "-", data=data)
        self._parity(2, "lint", "-", "--max-score", "нет")
        self._parity(2, "clean", "-", "--unknown")

    def test_bad_encoding_is_not_a_text_finding(self):
        path = self.cwd / "старая кодировка.txt"
        raw = "Текст для проверки.".encode("cp1251")
        path.write_bytes(raw)
        self._parity(2, "clean", "--in-place", path.name)
        self._parity(2, "lint", path.name, "--json")
        self._parity(2, "check", path.name, path.name)
        self._parity(0, "lint", path.name, "--encoding=cp1251", "--json")
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(list(self.cwd.iterdir()), [path])
    # END_BLOCK_PARITY

    def test_no_fallback_when_installed_data_is_missing(self):
        for resource in ("skill/SKILL.md", "prompt/chat.md", "scripts/rules.json"):
            with self.subTest(resource=resource):
                path = self.site / "humanizer_ru_tools" / resource
                decoy = self.cwd / path.name
                path.rename(decoy)
                try:
                    result = self._cli("--self-test")
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, b"")
                    self.assertIn(path.name, result.stderr.decode())
                    self.assertNotIn(b"Traceback", result.stderr)
                    if path.name == "rules.json":
                        bad = self._cli("lint", "-", "--json")
                        direct = self._run(SKILL / "scripts" / "lint_style.py", "-", "--json", "--rules", path)
                        self.assertEqual((bad.returncode, bad.stdout, bad.stderr), (2, b"", direct.stderr))
                        self._parity(0, "lint", "--rules", path.name, "-")
                        self._parity(0, "clean", "--check", "-", data="Привет!".encode())
                finally:
                    decoy.rename(path)

    def test_self_test_checks_answers_not_just_files(self):
        path = self.site / "humanizer_ru_tools" / "scripts" / "rules.json"
        rules = json.loads(path.read_bytes())
        rules["phrases"] = [rule for rule in rules["phrases"] if rule["id"] != "empty_opener"]
        path.write_text(json.dumps(rules), encoding="utf-8")
        self.assertEqual(self._cli("lint", "-", data="Важно отметить, что всё готово.".encode()).returncode, 0)
        result = self._cli("--self-test")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, b"")
        self.assertIn("Самопроверка", result.stderr.decode())
        self.assertIn(b"rules.json", result.stderr)
        self.assertNotIn(b"Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
