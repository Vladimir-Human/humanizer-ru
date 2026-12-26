"""Tests for the release planner. Only disposable synthetic checkouts are written."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import unittest
from unittest import mock


def load_planner():
    script = Path(__file__).resolve().parents[1] / "scripts" / "bump_version.py"
    spec = importlib.util.spec_from_file_location("_humanizer_bump_under_test", str(script))
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bump = load_planner()
OLD = "4.5.0"
NEW = "4.6.0"
MARKET = ".claude-plugin/marketplace.json"
XML = ".grace/context/requirements.xml"
SKILL = "skills/humanizer-ru/SKILL.md"
HTML = "site/index.html"
LLMS = "site/llms.txt"
PLUGINS = (".claude-plugin/plugin.json", ".cursor-plugin/plugin.json",
           ".codex-plugin/plugin.json", "gemini-extension.json")
LOG = "CHANGELOG.md"
PROJECT = "pyproject.toml"
MCP = "mcp/pyproject.toml"


class BumpTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="version with spaces ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.write(SKILL, '---\nname: humanizer-ru\nmetadata:\n  author: Владимир\n'
                   '  version: "4.5.0"\n  homepage: https://example.invalid\n---\n'
                   'В документации осталось version: "4.5.0".\n')
        for rel in PLUGINS:
            self.write(rel, '{"name":"humanizer-ru", "extra":{"version":"4.5.0"}, '
                       '"version" : "4.5.0", "desc":"версия 4.5.0"}\r\n')
        self.write(MARKET, '{"name": "humanizer-ru", "owner":{"version":"4.5.0"}, '
                   '"plugins":[{"name":"humanizer-ru","version":"4.5.0"},'
                   '{"name":"other","version":"4.5.0"}]}\n')
        self.write(XML, '<?xml version="1.0" encoding="UTF-8"?>\n<!-- пример 4.5.0 -->\n'
                   '<requirements project="humanizer-ru" evidence="было 4.5.0" '
                   'version="4.5.0"><r version="4.5.0"/></requirements>\n')
        self.write(HTML, '<!-- русский пример -->\r\n<script type="application/ld+json">'
                   '{"name":"другая","softwareVersion":"4.5.0"}</script>\r\n'
                   '<script type="application/ld+json">\n{"@type":"SoftwareApplication",'
                   '"name":"humanizer-ru","softwareVersion":"4.5.0","previous":"4.5.0"}'
                   '\n</script>\n<script>var softwareVersion="4.5.0"</script>\n')
        self.write(LLMS, '## Установка (Agent Skills & Plugins, v4.5.0)\n\n'
                   'История сайта: v4.5.0.\n')
        self.write(LOG, "# История\n\n## [4.5.0] - 2026-12-10\n\n- Заметка автора.\n")
        self.write("chrome/manifest.json", '{"version":"4.5.0"}')
        self.write("firefox/manifest.json", '{"version":"4.5.0"}')
        self.write("src/humanizer_ru_tools/cli.py", "# 4.5.0\n")

    def write(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def read(self, rel):
        return (self.root / rel).read_bytes().decode("utf-8")

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bump.main(["--root", str(self.root)] + list(args))
        return code, out.getvalue(), err.getvalue()

    def project(self, rel=MCP):
        self.write(rel, '[build-system]\nrequires = ["setuptools"]\n[project]\n'
                   'name = "example"\nversion = "4.5.0"  # 4.5.0\n'
                   'authors = [{name = "Ира"}]\n'
                   'dependencies = [\n  "other==4.5.0",\n'
                   '  "humanizer-ru-tools==4.5.0",\n'
                   '  "Humanizer_Ru.Tools == 4.5.0 ; python_version >= \'3.8\'",\n]\n'
                   '[project.optional-dependencies]\n'
                   'extra = ["humanizer-ru-tools[test]==4.5.0"]\n'
                   '[tool.example]\nversion = "4.5.0"\n')

    def test_normal_check_and_byte_exact_nine_file_bump(self):
        original = self.snapshot()
        self.assertEqual(self.call("--check")[0], 0)
        status, output, warning = self.call(NEW, "--date", "2027-01-15")
        self.assertEqual(status, 0, warning)
        self.assertIn("2027-01-15", output)
        self.assertIn(LOG, warning)
        expected = original.copy()
        selected = {SKILL: '  version: "4.5.0"', HTML: '"softwareVersion":"4.5.0","previous"',
                    XML: 'version="4.5.0"><r', LLMS: "(Agent Skills & Plugins, v4.5.0)",
                    MARKET: '"name":"humanizer-ru","version":"4.5.0"'}
        selected.update({rel: '"version" : "4.5.0"' for rel in PLUGINS})
        for rel, token in selected.items():
            raw = expected[rel]
            self.assertEqual(raw.count(token.encode()), 1)
            expected[rel] = raw.replace(token.encode(), token.replace(OLD, NEW).encode())
        self.assertEqual(self.snapshot(), expected)
        self.assertEqual(self.call("--check")[0], 1)
        self.write(LOG, "# Журнал\n\n## [4.6.0] - 2027-01-15\n\n- Проверена установка.\n"
                   + self.read(LOG))
        self.assertEqual(self.call("--check")[0], 0)

    def test_dry_run_builds_the_same_plan_without_staging(self):
        before = self.snapshot()
        with mock.patch.object(bump, "stage", side_effect=AssertionError("write")), \
                mock.patch.object(bump.os, "replace", side_effect=AssertionError("replace")):
            rc, out, warning = self.call(NEW, "--dry-run")
        self.assertEqual(rc, 0, warning)
        self.assertEqual(len(out.splitlines()), 9)
        self.assertIn(LOG, warning)
        self.assertEqual(before, self.snapshot())

    def test_numeric_order_and_bad_cli(self):
        before = self.snapshot()
        for args in ((OLD,), ("4.4.99",), ("4.05.1",), ("5.0",), ("+5.0.1",),
                     ("٤.٦.٠",), ("",), (NEW, "--check"), ("--check", "--dry-run"),
                     ("--check", "--date", "2027-01-15"), (NEW, "--date", "2027-02-29")):
            with self.subTest(args=args):
                self.assertEqual(self.call(*args)[0], 2)
        self.assertEqual(self.call("4.10.0", "--dry-run")[0], 0)
        self.assertEqual(before, self.snapshot())

    def test_malformed_final_file_or_duplicate_aborts_before_first_write(self):
        for rel, transform in (
                (LLMS, lambda s: s + s),
                (SKILL, lambda s: s.replace('  version:', '  version: "4.5.0"\n  version:')),
                (MARKET, lambda s: s[:-4]),
                (PLUGINS[0], lambda s: s.replace('"version" :', '"version":"4.5.0","version" :')),
                (XML, lambda s: s.replace("</requirements>", "</wrong>")),
                (HTML, lambda s: s + s),
                (LLMS, lambda s: s.replace(OLD, "broken"))):
            with self.subTest(rel=rel):
                valid = self.read(rel)
                self.write(rel, transform(valid))
                before = self.snapshot()
                with mock.patch.object(bump, "stage", side_effect=AssertionError("write")):
                    code, _, err = self.call(NEW)
                self.assertEqual(code, 1)
                self.assertIn(rel, err)
                self.assertEqual(before, self.snapshot())
                self.write(rel, valid)

    def test_read_errors_and_drift_report_paths(self):
        (self.root / PLUGINS[0]).write_bytes(b"\xff")
        self.write(PLUGINS[1], self.read(PLUGINS[1]).replace('"version" : "4.5.0"',
                                                             '"version" : "4.5.1"'))
        (self.root / LLMS).unlink()
        before = self.snapshot()
        status, _, err = self.call("--check")
        self.assertEqual(status, 1)
        for rel in (PLUGINS[0], PLUGINS[1], LLMS):
            self.assertIn(rel, err)
        self.assertEqual(self.call(NEW)[0], 1)
        self.assertEqual(self.snapshot(), before)

    def test_optional_package_slots_update_without_reserializing_toml(self):
        for rel in (PROJECT, MCP):
            self.project(rel)
        before = self.snapshot()
        rc, out, err = self.call(NEW)
        self.assertEqual(rc, 0, err)
        for rel in (PROJECT, MCP):
            self.assertIn(rel + ":", out)
            old = before[rel].decode()
            expected = (old.replace('version = "4.5.0"  #', 'version = "4.6.0"  #')
                        .replace('tools==4.5.0"', 'tools==4.6.0"')
                        .replace(" == 4.5.0 ;", " == 4.6.0 ;")
                        .replace("tools[test]==4.5.0", "tools[test]==4.6.0"))
            self.assertEqual(self.read(rel), expected)

    def test_prepared_optional_file_is_left_intact(self):
        self.write(PROJECT, '[project]\nname="humanizer-ru-tools"\nversion="4.6.0"\n')
        before = self.read(PROJECT)
        self.assertEqual(self.call("--check")[0], 1)
        self.assertEqual(self.call(NEW)[0], 0)
        self.assertEqual(self.read(PROJECT), before)

    def test_mcp_runtime_pin_is_unconditional_and_unique(self):
        self.project()
        baseline = self.read(MCP)
        pin = '  "humanizer-ru-tools==4.5.0",'
        self.assertEqual(baseline.count(pin), 1)
        for replacement in ("", pin + "\n" + pin):
            self.write(MCP, baseline.replace(pin, replacement))
            before = self.snapshot()
            for args in (("--check",), (NEW,)):
                rc, _, err = self.call(*args)
                self.assertEqual(rc, 1)
                self.assertIn(MCP, err)
                self.assertEqual(self.snapshot(), before)

    def test_toml_errors_or_wrong_pins_do_not_degrade_to_regex(self):
        self.project()
        valid = self.read(MCP)
        for text in (valid + 'version = "4.5.0"\n',
                     valid.replace('authors = [', 'authors = [invalid:'),
                     valid.replace(" == 4.5.0 ;", " >= 4.5.0 ;"),
                     valid.replace(" == 4.5.0 ;", " == 4.3.0 ;")):
            self.write(MCP, text)
            before = self.snapshot()
            with mock.patch.object(bump, "stage", side_effect=AssertionError("write")):
                rc, _, err = self.call(NEW)
            self.assertEqual(rc, 1)
            self.assertIn(MCP, err)
            self.assertEqual(before, self.snapshot())

    def test_old_python_toml_subset_is_scoped_and_fails_closed(self):
        self.project()
        with mock.patch.object(bump, "tomllib", None):
            self.assertEqual(self.call(NEW)[0], 0)
            self.assertIn('[tool.example]\nversion = "4.5.0"', self.read(MCP))
            self.write(MCP, self.read(MCP) + 'multiline = """opaque\nvalue"""\n')
            before = self.snapshot()
            self.assertEqual(self.call("4.7.0")[0], 1)
            self.assertEqual(before, self.snapshot())

    def test_checked_in_version_grammar_in_an_isolated_copy(self):
        repo = Path(__file__).resolve().parents[1]
        # No git, recursive copy, check_repo traversal, builds or network.
        with tempfile.TemporaryDirectory(prefix="baseline grammar ") as folder:
            isolated = Path(folder)
            for rel in (SKILL,) + PLUGINS + (MARKET, XML, HTML, LLMS, LOG, PROJECT, MCP):
                source = repo / rel
                if rel in (PROJECT, MCP) and not source.exists():
                    continue
                dest = isolated / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(str(source), str(dest))
            self.root = isolated
            rc, out, err = self.call("--check")
            self.assertEqual(rc, 0, err)
            current = out.strip().split(": ")[-1].rstrip(".")
            major, minor, patch = current.split(".")
            next_version = "%s.%s.%d" % (major, minor, int(patch) + 1)
            before = self.snapshot()
            rc, _, err = self.call(next_version, "--dry-run")
            self.assertEqual(rc, 0, err)
            self.assertEqual(self.snapshot(), before)
            rc, _, err = self.call(next_version)
            self.assertEqual(rc, 0, err)
            self.assertEqual(self.snapshot()[LOG], before[LOG])
            self.write(LOG, "# Журнал\n\n## [%s] - 2027-01-15\n\n- Заметка теста.\n"
                       % next_version + self.read(LOG))
            rc, _, err = self.call("--check")
            self.assertEqual(rc, 0, err)

    def test_no_notes_created_even_if_changelog_missing_or_has_empty_section(self):
        (self.root / LOG).unlink()
        rc, _, err = self.call(NEW)
        self.assertEqual(rc, 0)
        self.assertIn(LOG, err)
        self.assertFalse((self.root / LOG).exists())
        self.assertEqual(self.call("--check")[0], 1)
        self.write(LOG, "# Релизы\n## [4.6.0] - 2027-01-15\n- \n"
                   "## [4.5.0] - 2026-12-10\n- История.\n")
        self.assertEqual(self.call("--check")[0], 1)

    def test_stage_failure_removes_temps_before_first_replace(self):
        before = self.snapshot()
        original_stage = bump.stage
        def fail_second_backup(path, data, mode, role):
            if path.name == "plugin.json" and role == "original":
                raise OSError("no space")
            return original_stage(path, data, mode, role)
        with mock.patch.object(bump, "stage", side_effect=fail_second_backup), \
                mock.patch.object(bump.os, "replace", side_effect=AssertionError("early write")):
            self.assertEqual(self.call(NEW)[0], 1)
        self.assertEqual(self.snapshot(), before)

    def test_replace_failure_restores_all_installed_originals(self):
        before = self.snapshot()
        original_replace = os.replace
        def fail_late(src, dst):
            if Path(dst) == self.root / LLMS and ".new-" in Path(src).name:
                raise PermissionError("file is busy")
            return original_replace(src, dst)
        with mock.patch.object(bump.os, "replace", side_effect=fail_late):
            self.assertEqual(self.call(NEW)[0], 1)
        self.assertEqual(self.snapshot(), before)

    def test_rollback_error_is_reported_and_original_is_kept(self):
        before = self.snapshot()
        real = os.replace
        def fail_twice(src, dst):
            if Path(dst) == self.root / LLMS and ".new-" in Path(src).name:
                raise PermissionError("write failed")
            if Path(dst) == self.root / XML and ".original-" in Path(src).name:
                raise PermissionError("restore failed")
            return real(src, dst)
        with mock.patch.object(bump.os, "replace", side_effect=fail_twice):
            rc, _, err = self.call(NEW)
        self.assertEqual(rc, 1)
        self.assertIn("Откат не завершён", err)
        after = self.snapshot()
        leftover = set(after) - set(before)
        self.assertEqual(len(leftover), 1)
        recovery = leftover.pop()
        self.assertIn(str(self.root / recovery), err)
        self.assertEqual(after[recovery], before[XML])
        self.assertIn('version="4.6.0"><r', self.read(XML))
        for rel in set(before) - {XML}:
            self.assertEqual(after[rel], before[rel])

    def test_late_external_edit_not_overwritten(self):
        before = self.snapshot()
        real = os.replace
        def edit_second_after_first(src, dst):
            result = real(src, dst)
            if Path(dst) == self.root / SKILL and ".new-" in Path(src).name:
                self.write(PLUGINS[0], "независимая правка")
            return result
        with mock.patch.object(bump.os, "replace", side_effect=edit_second_after_first):
            self.assertEqual(self.call(NEW)[0], 1)
        before[PLUGINS[0]] = "независимая правка".encode()
        self.assertEqual(before, self.snapshot())

    @unittest.skipIf(os.name == "nt", "POSIX mode bits")
    def test_posix_file_modes_are_preserved(self):
        path = self.root / LLMS
        path.chmod(0o640)
        self.assertEqual(self.call(NEW)[0], 0)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)

    def test_symlink_is_never_replaced_or_followed(self):
        path = self.root / LLMS
        path.rename(path.with_name("other.txt"))
        try:
            path.symlink_to("other.txt")
        except (NotImplementedError, OSError) as exc:
            self.skipTest(str(exc))
        before = (path.parent / "other.txt").read_bytes()
        with mock.patch.object(bump, "stage", side_effect=AssertionError("write")):
            rc, _, err = self.call(NEW)
        self.assertEqual(rc, 1)
        self.assertIn(LLMS, err)
        self.assertTrue(path.is_symlink())
        self.assertEqual((path.parent / "other.txt").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
