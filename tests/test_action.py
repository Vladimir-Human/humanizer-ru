"""Acceptance on the real engines, a consumer repo and installed pre-commit.

The mandatory integration gate fails on missing pre-commit; ordinary stdlib
discovery may skip that single optional tool. Other defects are always errors.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCH = ROOT / "scripts" / "lint_paths.py"
STYLE = ROOT / "skills" / "humanizer-ru" / "scripts" / "lint_style.py"
CLEANER = STYLE.with_name("clean_paste.py")
PY = [sys.executable, "-I", "-B"]
CLEAN = "Дождь кончился. Ира вышла во двор.\r\n".encode()
PASTE = "Мы полу\u200bчили письмо.\r\n".encode()
STYLE_TEXT = (
    "В современном мире важно отметить, что данный подход играет ключевую роль. "
    "Таким образом, в рамках комплексного подхода необходимо подчеркнуть, "
    "что это не просто инструмент, а мощное решение. Более того, речь идёт о синергии.\n"
).encode()
FILES = ("action.yml", ".pre-commit-hooks.yaml", "scripts/lint_paths.py",
         "packaging/humanizer_ru_tools/lint_paths.py", "tests/test_action.py", "docs/ci-usage.md")


class Batch(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="humanizer ci ")
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.repo = base / "consumer with spaces"
        self.repo.mkdir()
        self.summary = base / "step summary.md"
        self.env = os.environ.copy()
        for key in tuple(self.env):
            if key in ("SKIP", "GITHUB_STEP_SUMMARY", "GIT_DIR", "GIT_INDEX_FILE",
                       "GIT_WORK_TREE", "GIT_COMMON_DIR", "PYTHONPATH", "PRE_COMMIT_COLOR"):
                self.env.pop(key)
        self.env.update(PYTHONIOENCODING="utf-8", PYTHONUTF8="1",
                        PRE_COMMIT_HOME=str(base / "hook cache"), PIP_NO_INDEX="1",
                        PIP_DISABLE_PIP_VERSION_CHECK="1", VIRTUALENV_DOWNLOAD="0",
                        GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="file", NO_COLOR="1")
        self.git("init", "-q")
        self.git("config", "user.name", "Integration fixture")
        self.git("config", "user.email", "fixture@invalid.example")
        self.git("config", "core.autocrlf", "false")

    def proc(self, args, code=0, overrides=None, cwd=None):
        env = self.env.copy()
        env.update(overrides or {})
        proc = subprocess.run([str(x) for x in args], cwd=cwd or self.repo, env=env,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if code is not None:
            self.assertEqual(proc.returncode, code,
                             (proc.stdout + proc.stderr).decode("utf-8", "replace"))
        return proc

    def git(self, *args, **kw):
        return self.proc(["git", "--literal-pathspecs"] + list(args), **kw).stdout

    def put(self, name, data):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def local(self, *args, **kw):
        return self.proc(PY + [LAUNCH] + list(args), **kw)

    def action(self, paths, code=0, **options):
        env = dict(HR_PATHS=paths, HR_EXCLUDE="node_modules/** .git/** CHANGELOG.md",
                   HR_MAX_SCORE="", HR_CLEAN="true", HR_REPORT="both",
                   GITHUB_STEP_SUMMARY=str(self.summary))
        env.update(options)
        return self.local("--action", code=code, overrides=env)

    def state(self, *names):
        return (self.git("ls-files", "--stage", "-z"),
                tuple((n, (self.repo / n).read_bytes() if (self.repo / n).exists() else None)
                      for n in names))

    def test_action_metadata_single_fixed_command(self):
        action = (ROOT / "action.yml").read_text(encoding="utf-8")
        inputs = action.split("\ninputs:\n", 1)[1].split("\nruns:\n", 1)[0]
        groups = re.split(r"(?m)^  ([a-z-]+):\n", inputs)[1:]
        mapping = dict(zip(groups[::2], groups[1::2]))
        self.assertEqual(set(mapping), {"paths", "exclude", "max-score", "clean-paste-check",
                                      "python-version", "report"})
        for body in mapping.values():
            self.assertRegex(body, r"(?m)^    description: .+")
        self.assertRegex(mapping["max-score"], r"(?m)^    default: ''$")
        self.assertIn("runs:\n  using: composite\n", action)
        remote_steps = re.findall(r"(?m)^\s*-\s+uses:\s*(\S+)", action)
        self.assertEqual(len(remote_steps), 1)
        self.assertRegex(remote_steps[0], r"\Aactions/setup-python@[a-f0-9]{40}\Z")
        self.assertEqual(re.findall(r"(?m)^\s+run: (.*)$", action),
                         ['python -I -B "$HR_ACTION_DIR/scripts/lint_paths.py" --action'])
        hooks = (ROOT / ".pre-commit-hooks.yaml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^  entry: (.+)$", hooks),
                         ["humanizer-ru-lint-paths --staged --mode lint",
                          "humanizer-ru-lint-paths --staged --mode clean"])

    def test_action_consumer_added_deleted_empty_and_cli_parity(self):
        self.put("keep.md", CLEAN)
        self.put("gone.md", CLEAN)
        self.git("add", "--", "keep.md", "gone.md")
        self.git("commit", "-qm", "baseline")
        self.git("rm", "-q", "--", "gone.md")
        added = "docs/с пробелом.md"
        self.put(added, CLEAN)
        self.git("add", "--", added)
        self.put("node_modules/vendor.md", b"\xff")
        names = ("keep.md", "gone.md", added, "node_modules/vendor.md")
        before = self.state(*names)
        clean = self.proc([sys.executable, "-B", CLEANER, "--check", self.repo / added], code=None)
        self.assertEqual(clean.returncode, 0, clean.stderr)
        reference = json.loads(self.proc([sys.executable, "-B", STYLE, self.repo / added, "--json"]).stdout)
        action = self.action('**/*.md "docs/с пробелом.md"')
        table = self.summary.read_text(encoding="utf-8")
        self.assertIn("| %s | %s |" % (added, reference["score"]), table)
        self.assertEqual(table.count("| %s |" % added), 1)
        self.assertIn("keep.md", table)
        self.assertNotIn("gone.md", table)
        self.assertNotIn("vendor.md", table)
        cli = self.local("**/*.md", added, "--report", "both")
        self.assertTrue(cli.stdout.endswith(table.encode()))
        self.assertEqual(cli.stdout[:-len(table.encode())], action.stdout)
        for pats in ("", "absent/**/*.md", "gone.md"):
            self.summary.unlink()
            self.action(pats)
            self.assertIn("Нет подходящих файлов", self.summary.read_text(encoding="utf-8"))
        self.assertEqual(before, self.state(*names))

    def test_threshold_findings_skip_and_readme(self):
        self.put("style.md", STYLE_TEXT)
        self.put("skip.md", b"<!-- humanizer-ru: skip -->\r\n" + STYLE_TEXT + PASTE)
        self.put("clean.md", CLEAN)
        baseline = json.loads(self.proc([sys.executable, "-B", STYLE, "style.md", "--json"]).stdout)
        score = baseline["score"]
        self.assertGreater(score, 0, "Фикстура должна дать ненулевой балл штатного CLI.")
        sel = "style.md skip.md clean.md"
        for threshold, code in (("", 0), (str(score), 0), ("0", 1)):
            proc = self.action(sel, code, HR_MAX_SCORE=threshold, HR_CLEAN="false")
            if code:
                self.assertIn(b"::warning file=style.md,line=", proc.stdout)
                self.assertIn(b"::error file=style.md,line=1::", proc.stdout)
            self.assertNotIn(b"file=skip.md", proc.stdout)
        self.assertIn("пропуск по первой строке", self.summary.read_text(encoding="utf-8"))
        for invalid in ("nan", "inf", "-1", "три"):
            self.action(sel, 2, HR_MAX_SCORE=invalid)
        self.put("README.md", (ROOT / "README.md").read_bytes())
        native = json.loads(self.proc([sys.executable, "-B", STYLE, "README.md", "--json"]).stdout)
        self.action("README.md", HR_CLEAN="false")
        self.assertIn("| README.md | %s |" % native["score"], self.summary.read_text(encoding="utf-8"))

    def test_summary_shows_blocking_paste_after_many_style_warnings(self):
        # R-RC-DISTRIBUTION.summary: without annotations the table must explain the exit code.
        text = "Важно отметить. Следует подчеркнуть. Стоит заметить. «Мы успели%s»."
        self.put("ok.md", (text % "").encode())
        self.put("bad.md", (text % "[cite: 1]").encode())
        self.local("ok.md")
        table = self.local("ok.md", "bad.md", code=1).stdout.decode()
        self.assertEqual(self.action("ok.md bad.md", 1, HR_REPORT="summary").stdout, b"")
        self.assertEqual(self.summary.read_text(encoding="utf-8"), table)
        ok, bad = table.splitlines()[-2:]
        self.assertNotIn("Следы вставки", ok)
        self.assertIn("Следы вставки: cite: 1", bad)
        self.assertLess(bad.index("Следы вставки"), bad.index("Пустая подводка"))
        self.assertEqual(bad.count("<br>"), 2)
        both = self.local("bad.md", "--max-score", "0", "--report", "both", code=1).stdout.decode()
        self.assertIn("выше порога", both.splitlines()[-1])
        self.assertIn("Следы вставки", both.splitlines()[-1])
        self.assertEqual(both.count("::warning file=bad.md"), 3)

    def test_action_bad_utf8_in_both_orders_and_precedence(self):
        self.put("плохой файл.md", b"abc\xffz")
        self.put("clean.md", CLEAN)
        self.put("paste.md", PASTE)
        self.proc([sys.executable, "-B", CLEANER, "--check", "paste.md"], code=1)
        self.action("paste.md", 1)
        self.action("paste.md", 0, HR_CLEAN="false")
        for paths in ('"плохой файл.md" clean.md', 'clean.md "плохой файл.md"',
                      'paste.md "плохой файл.md"', '"плохой файл.md" paste.md'):
            proc = self.action(paths, 2)
            self.assertIn("плохой файл.md", proc.stderr.decode())
            self.assertIn("UTF-8", proc.stderr.decode())
            self.assertIn("::error file=плохой файл.md,line=1::", proc.stdout.decode())
        self.assertEqual((self.repo / "плохой файл.md").read_bytes(), b"abc\xffz")

    def test_staged_literal_names_and_bytes_no_worktree_fallback(self):
        exact, decoy = "part [x].md", "part x.md"
        dashed = "--max-score.md"
        self.put(exact, PASTE)
        self.put(decoy, b"\xff")
        self.put(dashed, CLEAN)
        self.git("add", "--", exact, decoy, dashed)
        self.put(exact, CLEAN)
        self.put(dashed, b"\xff")
        before = self.state(exact, decoy, dashed)
        physical_index = (self.repo / ".git" / "index").read_bytes()
        self.local("--staged", "--mode", "clean", "--", exact, code=1)
        self.local("--staged", "--mode", "clean", "--", dashed)
        self.local("--staged", "--mode", "clean", "--", decoy, code=2)
        self.assertEqual(physical_index, (self.repo / ".git" / "index").read_bytes())
        self.assertEqual(before, self.state(exact, decoy, dashed))
        self.git("rm", "--cached", "-f", "--", exact)
        self.local("--staged", "--mode", "clean", "--", exact)
        self.local("--staged", "--mode", "clean", "--")
        self.local("--staged", "--mode", "lint", exact, code=2)

    def test_glob_boundaries_and_platform_paths(self):
        self.put("ok.md", CLEAN)
        self.put(".git/should-never-be-linted.md", b"\xff")
        self.local("--exclude", "unused", "--", ".git/*.md", "**/*.md")
        self.local("--", "../outside.md", code=2)
        if os.name == "nt":
            self.local("--exclude", "unused", "--", ".GiT/*.md")
            self.local("--", "ok.md:other", code=2)
            self.local("--", "NUL.txt", code=2)

    def test_labels_are_data_report_selectors_and_first_error(self):
        name = "цена $HOME,100%.md"
        self.put(name, b"\xff")
        self.put("next.md", b"\xfe")
        proc = self.action('"%s" next.md' % name, 2, HR_REPORT="annotations")
        self.assertIn("::error file=цена $HOME%2C100%25.md,line=1::", proc.stdout.decode())
        self.assertLess(proc.stderr.decode().index(name), proc.stderr.decode().index("next.md"))
        self.assertFalse(self.summary.exists())
        self.action("**/*.md", 2, HR_REPORT="summary")
        self.assertIn(name, self.summary.read_text(encoding="utf-8"))
        self.action("**/*.md", 2, HR_REPORT="invalid")
        self.action("**/*.md", 2, HR_CLEAN="maybe")

    def test_real_installed_hooks_separate_from_action(self):
        if importlib.util.find_spec("pre_commit") is None:
            if os.environ.get("HUMANIZER_REQUIRE_INTEGRATIONS") == "1":
                self.fail("Обязательный приёмочный прогон: не установлен pre-commit.")
            self.skipTest("Для проверки установленного хука нужен pre-commit.")
        # No network and no installation from an unrelated published package.
        # pre-commit plus an offline wheelhouse for the package build are part
        # of the release test environment (PIP_FIND_LINKS may point to it).
        sha = self.git("rev-parse", "HEAD", cwd=ROOT).decode().strip()
        for rel in FILES:
            self.git("cat-file", "-e", "%s:%s" % (sha, rel), cwd=ROOT)
        self.git("diff", "--exit-code", "HEAD", "--", *FILES, cwd=ROOT)
        # A sparse Actions checkout may be a promisor repository. Serving its
        # history to pre-commit would lazily fetch excluded archive blobs.
        # Export the exact committed package inputs into a complete local origin.
        origin = self.repo.parent / "hook origin"
        # git archive can prefetch unrelated missing blobs in a partial clone.
        # Read only selected tree entries by object ID, without archive filters.
        entries = self.git("ls-tree", "-rz", sha, "--", ".pre-commit-hooks.yaml",
                           "pyproject.toml", "README.en.md", "LICENSE",
                           "packaging", "skills", "prompt", cwd=ROOT)
        for entry in entries.rstrip(b"\0").split(b"\0"):
            meta, name = entry.split(b"\t", 1)
            mode, kind, oid = meta.split()
            self.assertIn(mode, (b"100644", b"100755"))
            self.assertEqual(kind, b"blob")
            target = origin / name.decode("utf-8")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(self.git("cat-file", "blob", oid.decode("ascii"), cwd=ROOT))
        self.git("init", "-q", cwd=origin)
        self.git("-c", "core.autocrlf=false", "add", "--all", cwd=origin)
        self.git("-c", "user.name=Integration fixture", "-c", "user.email=fixture@invalid.example",
                 "commit", "-qm", "Package inputs from " + sha, cwd=origin)
        revision = self.git("rev-parse", "HEAD", cwd=origin).decode().strip()
        config = ("repos:\n- repo: %s\n  rev: '%s'\n  hooks:\n"
                  "  - id: humanizer-ru-lint\n"
                  "  - id: humanizer-ru-clean-paste-check\n" % (json.dumps(origin.as_uri()), revision))
        self.put(".pre-commit-config.yaml", config.encode())
        self.git("add", "--", ".pre-commit-config.yaml")
        self.git("commit", "-qm", "configure hooks")
        pre = [sys.executable, "-m", "pre_commit"]
        self.proc(pre + ["install", "--install-hooks"])
        self.assertTrue((self.repo / ".git/hooks/pre-commit").is_file())
        clean_name, bad = "clean.md", "частичный [x].md"
        self.put(clean_name, CLEAN)
        self.put(bad, b"a\xffb")
        self.git("add", "--", clean_name, bad)
        self.put(bad, CLEAN)
        before = self.state(clean_name, bad)
        for hook in ("humanizer-ru-lint", "humanizer-ru-clean-paste-check"):
            for order in ((clean_name, bad), (bad, clean_name)):
                p = self.proc(pre + ["run", hook, "--verbose", "--color", "never", "--files", *order],
                              code=1)
                output = (p.stdout + p.stderr).decode()
                self.assertIn("exit code: 2", output)
                self.assertIn(bad, output)
                self.assertIn("UTF-8", output)
                self.assertEqual(before, self.state(clean_name, bad))
        # Invoke the actual .git/hooks/pre-commit through Git. pre-commit can
        # briefly stash unstaged edits; both worktree and stage must be restored.
        p = self.proc(["git", "hook", "run", "pre-commit"], code=1)
        self.assertIn("UTF-8", (p.stdout + p.stderr).decode())
        self.assertEqual(before, self.state(clean_name, bad))
        self.put(bad, STYLE_TEXT)
        self.git("add", "--", bad)
        self.put(bad, b"invalid worktree: \\xff")
        before = self.state(clean_name, bad)
        p = self.proc(pre + ["run", "humanizer-ru-lint", "--verbose", "--color", "never",
                             "--files", bad])
        self.assertIn("Passed", (p.stdout + p.stderr).decode())
        self.assertNotIn("(no files to check)", (p.stdout + p.stderr).decode())
        self.assertEqual(before, self.state(clean_name, bad))
        for staged, working, expected, word in ((PASTE, CLEAN, 1, "Следы вставки"),
                                                (CLEAN, PASTE, 0, "Passed")):
            self.put(bad, staged)
            self.git("add", "--", bad)
            self.put(bad, working)
            before = self.state(clean_name, bad)
            p = self.proc(pre + ["run", "humanizer-ru-clean-paste-check", "--verbose",
                                 "--color", "never", "--files", bad], code=expected)
            output = (p.stdout + p.stderr).decode()
            self.assertIn(word, output)
            self.assertNotIn("(no files to check)", output)
            self.assertEqual(before, self.state(clean_name, bad))


if __name__ == "__main__":
    unittest.main()
