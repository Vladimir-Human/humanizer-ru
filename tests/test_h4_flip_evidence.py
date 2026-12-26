"""Synthetic CLI contracts. No actual archive, model, git, or network calls."""
import io
import sys
import unittest

from test_article_comparison import plain_article
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import check_scripts as gate
finally:
    sys.path.pop(0)


NUMBER = "\u0447\u0438\u0441\u043b\u043e"
CALENDAR = "\u0434\u0430\u0442\u0430"
LINK = "\u0441\u0441\u044b\u043b\u043a\u0430"
SECRET = "NEVER_REPORT_THIS_MARKER"


def row(what, detail, kind="added"):
    return dict(kind=kind, what=what, detail=detail)


def report(errors=(), checks=()):
    return dict(errors=list(errors), checks=list(checks))


class H4FlipDiagnostic(unittest.TestCase):
    def invoke(self, cases, *, h4_witness=None, index=True, crash=False):
        snapshot = ({}, [])
        groups, old, new = {}, [], []
        for i, (group, source, edit, a, b) in enumerate(cases):
            name = "%s_%d" % (SECRET, i)
            # Deliberately misleading run prefix: never assign group by path.
            run = "fixture-registered" if group == "holdout5" else "holdout4_" + SECRET
            key = run + "/outputs/test/" + name + ".txt"
            groups[name] = group
            source_key = run + "/sources/" + name + ".txt" if group == "holdout5" else name
            snapshot[0][source_key] = source
            snapshot[1].append((key, source, edit))
            old.append(a)
            new.append(b)
        paths = {p[0] for p in snapshot[1]}
        n4 = sum(g == "holdout4" for g in groups.values())

        def archive(_base, *, probes, inventory=None):
            if inventory is not None:
                inventory.joined.update(paths)
                inventory.history.update(paths)
                inventory.corpus.update(n for n, g in groups.items() if g != "holdout5")
                for k in paths:
                    stem = Path(k).stem
                    if groups[stem] == "holdout5":
                        inventory.registered_h5[k] = "fixture-registered/sources/" + stem + ".txt"
            return snapshot

        # Precisely one call per pair per engine. Unplanned additional calls fail.
        old_compare = mock.Mock(side_effect=old)
        new_compare = mock.Mock(side_effect=new)
        output, errors = io.StringIO(), io.StringIO()
        with ExitStack() as st:
            st.enter_context(mock.patch.object(gate.inputs, "archive", side_effect=archive))
            st.enter_context(mock.patch.object(gate.inputs, "corpus_sets",
                             side_effect=None if index else ValueError(SECRET), return_value={n: g for n, g in groups.items() if g != 'holdout5'}))
            st.enter_context(mock.patch.object(gate, "H4_WITNESS",
                             (n4, n4) if h4_witness is None else h4_witness))
            st.enter_context(mock.patch.object(gate, "H5_RUN", "fixture-registered"))
            st.enter_context(mock.patch.object(gate, "H5_WITNESS", (1, 1, 1)))
            st.enter_context(mock.patch.object(gate, "LEAP_RUN", None))
            st.enter_context(mock.patch.object(gate, "_baseline", return_value=SimpleNamespace(compare=old_compare)))
            st.enter_context(mock.patch.object(gate, "load", return_value=SimpleNamespace(compare=new_compare)))
            st.enter_context(mock.patch.object(gate, "_load_article_splitter", return_value=plain_article))
            st.enter_context(mock.patch.object(gate, "properties", return_value={}))
            if crash:
                st.enter_context(mock.patch.object(gate, "_h4_flip", side_effect=RuntimeError(SECRET)))
            with redirect_stdout(output), redirect_stderr(errors):
                code = gate.main(["--isolated", "--against", "test-base"])
        if not crash:
            self.assertEqual(old_compare.call_count, len(cases))
            self.assertEqual(new_compare.call_count, len(cases))
        all_output = output.getvalue() + errors.getvalue()
        self.assertNotIn(SECRET, all_output)
        return code, [s.strip() for s in all_output.splitlines() if s.strip().startswith("h4_flip ")]

    def test_multiplicity_near_miss_unknown_and_index_scope(self):
        n = row(NUMBER, "17")
        d = row(CALENDAR, SECRET)
        # One identical removed check, not two: consuming it cannot waive even
        # the first error. A same-detail, different-kind check is not a match.
        cases = [
            ("holdout4", "no digits", "put 17 here",
             report(checks=[n, n, row(NUMBER, "17", "hedge")]), report([n, n, n], [n])),
            ("holdout4", "keep 31 here", "move 31 here",
             report(), report([row(NUMBER, "31"), d, row(SECRET, SECRET)])),
            ("holdout4", "no digits", "never insert",
             report(), report([row(SECRET, SECRET, "future")])),
            ("holdout4", "already had an error", "again 23 here",
             report([d]), report([d, row(NUMBER, "23")])),
            ("holdout4", "checks remain", "just checks",
             report(checks=[n]), report(checks=[d])),
            ("holdout5", "no digits", "put 29 here",
             report(), report([row(NUMBER, "29")])),
            ("open", "no digits", "put 41 here", report(), report([row(NUMBER, "41")])),
        ]
        status, lines = self.invoke(cases)
        self.assertEqual(1, status)
        self.assertEqual(lines, [
            "h4_flip available=1 flip_pairs=3 pairs_with_added=2 added_findings=6",
            "h4_flip number prior_check_removed=1 edit_only_integer=2 both_integer=1 unknown=0",
            "h4_flip calendar prior_check_removed=0 edit_only_integer=0 both_integer=0 unknown=1",
            "h4_flip contact_link prior_check_removed=0 edit_only_integer=0 both_integer=0 unknown=0",
            "h4_flip other prior_check_removed=0 edit_only_integer=0 both_integer=0 unknown=1",
        ])

    def test_literal_witness_is_not_semantic_validation(self):
        n = row(NUMBER, "17")
        # The first scenario invents a quantity; the second merely renders the
        # same quantity in digits. Both must get the same literal-only outcome.
        cases = [
            ("holdout4", "boxes arrived", "we received 17 boxes", report(), report([n])),
            ("holdout4", "we received seventeen boxes", "we received 17 boxes", report(), report([n])),
            ("holdout4", "we received 117 boxes", "we received 17 boxes", report(), report([n])),
            ("holdout4", "we received none", "suffix X17 or decimal 17.5", report(), report([n])),
            ("holdout4", "no digits", "there are 17 or 17 boxes", report(), report([n])),
            ("holdout4", "not signed", "field -17 now", report(), report([row(NUMBER, "-17")])),
            ("holdout4", "left", "right", report(), report([row(NUMBER, "")])),
            ("holdout4", "left", "right", report(), report([row(LINK, SECRET)])),
            ("holdout5", "same", "same", report(), report()),
        ]
        status, lines = self.invoke(cases)
        self.assertEqual(status, 1)
        self.assertIn("h4_flip number prior_check_removed=0 edit_only_integer=2 both_integer=0 unknown=5", lines)
        self.assertIn("h4_flip contact_link prior_check_removed=0 edit_only_integer=0 both_integer=0 unknown=1", lines)

    def test_coverage_failure_and_unknown_are_not_clean(self):
        n = row(NUMBER, "17")
        pair = ("holdout4", "left", "right", report(), report([n]))
        h5 = ("holdout5", "same", "same", report(), report())
        status, lines = self.invoke([pair])
        self.assertEqual(status, 2)  # H4 can be described while H5 is missing.
        self.assertIn("h4_flip number prior_check_removed=0 edit_only_integer=0 both_integer=0 unknown=1", lines)
        for extra in ({"h4_witness": (1, 2)}, {"index": False}):
            self.assertEqual((2, ["h4_flip available=0"]), self.invoke([pair, h5], **extra))
        # Failed diagnostic must not leak the exception or produce partial results.
        self.assertEqual((2, []), self.invoke([pair, h5], crash=True))
        # No-delta run still has the pre-existing semantics with complete coverage.
        clean = ("holdout4", "left", "right", report([n]), report([n]))
        self.assertEqual(0, self.invoke([clean, h5])[0])

    def test_public_cli_never_runs_or_prints_h4_diagnostic(self):
        output, errors = io.StringIO(), io.StringIO()
        cf = SimpleNamespace(compare=lambda *_: report())
        with ExitStack() as st:
            for obj, key in [(gate, "_h4_flip"), (gate, "_emit_h4_flip"), (gate.inputs, "archive")]:
                st.enter_context(mock.patch.object(obj, key, side_effect=AssertionError(SECRET)))
            st.enter_context(mock.patch.object(gate, "public_edits",
                             return_value=({"a": "a"}, [("public", "test", "1", "a", "b")], set())))
            st.enter_context(mock.patch.object(gate, "_baseline", return_value=cf))
            st.enter_context(mock.patch.object(gate, "load", return_value=cf))
            st.enter_context(mock.patch.object(gate, "properties", return_value={}))
            with redirect_stdout(output), redirect_stderr(errors):
                status = gate.main(["--against", "public-base"])
        self.assertEqual(0, status)
        self.assertNotIn("h4_flip", output.getvalue() + errors.getvalue())


if __name__ == "__main__":
    unittest.main()
