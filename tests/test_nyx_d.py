"""Offline release-contract tests. All receipts and corpus entries are invented."""
import argparse
import importlib.util
import io
import sys
import unittest

from test_article_comparison import plain_article
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def source(name):
    spec = importlib.util.spec_from_file_location("_nyx_d_" + name, ROOT / "scripts" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    prior = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        # Dataclasses need a registered module. Do not replace the test runner's stream.
        with patch.dict(sys.modules, {spec.name: module}), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = prior
    return module


REL = source("release_bundle")
BUMP = source("bump_version")
EXT = source("build_extension")
VERIFY = source("check_scripts")
CI = "toy-owner/toy-project"
HEAD = "a" * 40
BASE = "b" * 40
NATIVE = (
    "Сверить принятые байты и подготовить зависимости проверок",
    "Подготовить локальные зависимости и Chromium для этого раннера",
    "Публичные проверки и паритет",
    "Установка принятых wheel и проверка интеграций",
)
MENU = "Подготовить отдельную среду для настоящего меню Chromium"
SMOKE = "Автономный навык без зависимостей в пустой папке"


def receipt():
    run = dict(id=738, run_attempt=1, event="push", head_branch="main", head_sha=HEAD,
               path=".github/workflows/ci.yml", status="completed", conclusion="success",
               repository={"full_name": CI}, head_repository={"full_name": CI})
    matrix = (
        ("freeze", "ubuntu-24.04", ["Собрать комплект один раз"]),
        ("linux-3.12", "ubuntu-24.04", list(NATIVE) + [MENU]),
        ("windows-3.12", "windows-latest", list(NATIVE)),
        ("skill-3.8", "ubuntu-22.04", [SMOKE]),
        ("skill-3.14", "ubuntu-24.04", [SMOKE]),
    )
    rows = []
    for name, label, names in matrix:
        steps = [dict(name=s, status="completed", conclusion="success") for s in names]
        if name == "windows-3.12":
            steps.append(dict(name=MENU, status="completed", conclusion="skipped"))
        rows.append(dict(name=name, run_id=738, status="completed", conclusion="success",
                         labels=[label], steps=steps))
    rows.append(dict(name="protected-archive", run_id=738, status="completed", conclusion="skipped"))
    return run, dict(jobs=rows, total_count=len(rows))


def admit(run, jobs):
    return REL.check_run(run, jobs, CI, REL.ident(HEAD, "738", "1", BASE))


class ReleaseEvidence(unittest.TestCase):
    def test_complete_matrix_windows_may_skip_linux_only_menu(self):
        admit(*receipt())

    def test_job_display_name_does_not_attest_to_runner(self):
        for job_name, wrong in (("windows-3.12", "ubuntu-24.04"), ("linux-3.12", "windows-latest")):
            for labels in ([wrong], [], None):
                with self.subTest(job=job_name, labels=labels):
                    run, jobs = receipt()
                    row = next(r for r in jobs["jobs"] if r["name"] == job_name)
                    row["labels"] = labels
                    with self.assertRaises(ValueError):
                        admit(run, jobs)

    def test_job_success_does_not_replace_required_step(self):
        for job, required in (("windows-3.12", NATIVE[-1]), ("linux-3.12", MENU),
                              ("freeze", "Собрать комплект один раз"), ("skill-3.8", SMOKE)):
            for omission in ("skipped", "removed", "duplicate"):
                with self.subTest(job=job, omission=omission):
                    run, jobs = receipt()
                    steps = next(r["steps"] for r in jobs["jobs"] if r["name"] == job)
                    step = next(s for s in steps if s["name"] == required)
                    if omission == "skipped":
                        step["conclusion"] = "skipped"
                    elif omission == "removed":
                        steps.remove(step)
                    else:
                        steps.append(dict(step))
                    with self.assertRaises(ValueError):
                        admit(run, jobs)

    def test_good_matrix_does_not_excuse_wrong_source_or_rerun(self):
        for field, wrong in (("head_sha", "c" * 40), ("run_attempt", 2)):
            run, jobs = receipt()
            run[field] = wrong
            with self.subTest(field=field), self.assertRaises(ValueError):
                admit(run, jobs)


class VersionField(unittest.TestCase):
    def test_extension_and_planner_read_same_commented_release_field(self):
        for nl in ("\n", "\r\n"):
            for comment in ("", "  # previous 1.2.3"):
                header = nl.join(("---", "name: toy", "metadata:", '  version: "4.6.0"' + comment, "---", ""))
                with self.subTest(nl=repr(nl), comment=comment):
                    self.assertEqual(BUMP.skill_slots(header)[0].old, "4.6.0")
                    self.assertEqual(EXT.version(header.encode("utf-8")), "4.6.0")

    def test_commented_example_is_not_a_release_field(self):
        header = b'---\nmetadata:\n  # version: "4.6.0"\n---\n'
        with self.assertRaises(ValueError):
            EXT.version(header)


class IsolatedCorpus(unittest.TestCase):
    def test_fabricated_warning_and_id_remain_private_but_fail_gate(self):
        ident = ("toy-run", "h4_TOY_CANARY_SYSTEM", "TOY_CANARY_ID")
        warning = dict(kind="TOY_CANARY_KIND", what="TOY_CANARY_WHAT", detail="TOY_CANARY_DETAIL")
        before = SimpleNamespace(compare=lambda *_: dict(errors=[], checks=[]))
        after = SimpleNamespace(compare=lambda *_: dict(errors=[], checks=[warning]))
        cases = [(*ident, "TOY_CANARY_SOURCE", "TOY_CANARY_EDIT")]
        lines = []
        with patch.object(VERIFY, "_load_article_splitter", return_value=plain_article), \
                patch.object(VERIFY, "_baseline", return_value=before), \
                patch.object(VERIFY.inputs, "archive", side_effect=AssertionError("no archive I/O")):
            changed = VERIFY.report_changes(SimpleNamespace(against="fake", isolated=True), cases, after, (), lines.append)
        self.assertTrue(changed)
        self.assertNotIn("TOY_CANARY", "\n".join(lines))
        self.assertTrue(any("checks/other: +1 -0 ~0" in s for s in lines))

    def test_isolated_exception_hides_partial_output_and_errors(self):
        def interrupted(opts, emit):
            self.assertTrue(opts.isolated)
            emit("TOY_CANARY_PARTIAL")
            print("TOY_CANARY_STDOUT")
            print("TOY_CANARY_STDERR", file=sys.stderr)
            raise ValueError("TOY_CANARY_EXCEPTION")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = VERIFY.inputs.command(argparse.ArgumentParser(allow_abbrev=False), ["--isolated"], interrupted)
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn("TOY_CANARY", err.getvalue())
        self.assertTrue(err.getvalue().strip())


if __name__ == "__main__":
    unittest.main()
