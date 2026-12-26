"""Synthetic isolated-verifier contracts; no Git, archive, engines or subprocesses."""
import sys
import unittest

from test_article_comparison import plain_article
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import check_scripts as verifier
finally:
    sys.path.pop(0)


def item(kind, detail):
    return {"kind": kind, "what": "NEVER_PRINT_WHAT", "detail": detail}


def result(errors=(), checks=()):
    return {"errors": list(errors), "checks": list(checks)}


class IsolatedDeltaCountsTest(unittest.TestCase):
    def compare(self, cases):
        # Only the third-party report fields are variable; the output vocabulary
        # must be fixed independently of identity, text and what/detail/kind.
        edits = []
        old_by_edit, new_by_edit = {}, {}
        for i, (run, system, name, old, new) in enumerate(cases):
            edit = "NEVER_PRINT_EDIT_%d" % i
            edits.append((run, system, name, "NEVER_PRINT_SOURCE", edit))
            old_by_edit[edit], new_by_edit[edit] = old, new
        previous = SimpleNamespace(compare=lambda source, edit: old_by_edit[edit])
        current = SimpleNamespace(compare=lambda source, edit: new_by_edit[edit])
        lines = []
        with mock.patch.object(verifier, "_load_article_splitter", return_value=plain_article), \
                mock.patch.object(verifier, "_baseline", return_value=previous), \
                mock.patch.object(verifier, "_approved_public_rows",
                                  side_effect=AssertionError("no isolated allowlist")):
            failed = verifier.report_changes(
                SimpleNamespace(against="synthetic", isolated=True), edits, current, (), lines.append)
        self.assertNotIn("NEVER_PRINT", "\n".join(lines))
        return failed, lines

    def test_equal_channel_totals_still_fail_with_disjoint_group_and_kind_counts(self):
        # Protected solely through system; exercise the full identity classifier.
        secret = "NEVER_PRINT_DETAIL"
        repeated = item("lost", secret)
        changes = [
            ("run", "HOLDOUT4_NEVER_PRINT_SYS", "NEVER_PRINT_A",
             result(checks=[item("hedge", secret)]), result(errors=[repeated, repeated])),
            ("ordinary", "system", "NEVER_PRINT_B",
             result(errors=[repeated, repeated]), result(checks=[item("hedge", secret)])),
            ("ordinary", "system", "NEVER_PRINT_C",
             result(checks=[item("NEVER_PRINT_KIND", secret)]),
             result(checks=[item("NEVER_PRINT_KIND", secret + " changed")])),
        ]
        failed, lines = self.compare(changes)
        self.assertTrue(failed)
        protected = "  защищённые: пар 1; с изменениями 1; без ошибок → с ошибками 1; с ошибками → без ошибок 0."
        ordinary = "  незащищённые: пар 2; с изменениями 2; без ошибок → с ошибками 0; с ошибками → без ошибок 1."
        self.assertEqual(lines[lines.index(protected):], [
            protected,
            "    errors/lost: +2 -0 ~0; новых сообщений на переходах к ошибкам: 2",
            "    checks/hedge: +0 -1 ~0",
            ordinary,
            "    errors/lost: +0 -2 ~0; новых сообщений на переходах к ошибкам: 0",
            "    checks/hedge: +1 -0 ~0",
            "    checks/other: +0 -0 ~1",
        ])

    def test_scope_labels_do_not_waive_any_difference(self):
        for name in ("h4_NEVER_PRINT", "h5_NEVER_PRINT", "NEVER_PRINT_ORDINARY"):
            for before, after in ((result(), result(errors=[item("lost", "NEVER_PRINT_ERROR")])),
                                  (result(), result(checks=[item("modality", "NEVER_PRINT_CHECK")])),
                                  (result(errors=[item("lost", "NEVER_PRINT_OLD")]), result())):
                with self.subTest(name=name):
                    self.assertTrue(self.compare([("run", "system", name, before, after)])[0])

    def test_identical_warning_multisets_are_not_changes(self):
        x, y = item("hedge", "NEVER_PRINT_X"), item("hedge", "NEVER_PRINT_Y")
        same = [("run", "system", "h5_NEVER_PRINT", result(checks=[x, y, x]), result(checks=[x, x, y]))]
        failed, lines = self.compare(same)
        self.assertFalse(failed)
        self.assertIn("  защищённые: пар 1; с изменениями 0; без ошибок → с ошибками 0; с ошибками → без ошибок 0.",
                      lines)
        self.assertFalse(any("checks/" in line or "errors/" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
