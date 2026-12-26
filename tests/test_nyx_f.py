"""Synthetic archive verification. Run from any cwd: python tests/test_nyx_f.py."""
import collections
import hashlib
import importlib.util
import io
import json
import sys
import unittest

from test_article_comparison import plain_article
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
CANARY = "SYNTHETIC-ONLY-DO-NOT-EMIT"
RUN = "made-up-run"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ArchiveCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            cls.inputs = load_script("check_inputs")
            with patch.dict(sys.modules, {"check_inputs": cls.inputs}):
                cls.scripts = load_script("check_scripts")

    def setUp(self):
        self.stack = self.enter_stack()
        # These are invented path labels and strings, not copies of archive examples.
        self.flat = RUN + "/outputs/lane/base.txt"
        self.probe = RUN + "/outputs/lane/probe-id.txt"
        self.other_lane = RUN + "/probes/lane/base.txt"
        # Neither path reveals a protected set. Only index.json assigns these stems.
        self.h4 = RUN + "/stage/review/outputs/lane/case-four.txt"
        self.h5 = RUN + "/stage/review/outputs/lane/case-five.txt"
        self.index_rows = [{"id": "base", "set": "test"}, {"id": "case-four", "set": "holdout4"},
                           {"id": "case-five", "set": "holdout5"}]
        self.corpus_ids = {"base", "case-four", "case-five"}
        self.orphans = set()
        self.index_present = True
        self.extra_report = None
        self.answers = {self.flat: "ordinary edit", self.probe: "probe edit",
                        self.other_lane: "same leaf, other lane", self.h4: "first invented edit",
                        self.h5: "second invented edit"}
        self.old_bad, self.new_bad, self.new_warn = set(), set(), set()
        self.seen_old, self.seen_new = [], []
        self.properties_seen = []
        self.script = self.scripts

    def enter_stack(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        return stack

    def mount(self):
        # Pre-enrol pins from the independent declared fixture, not the selector under test.
        first = {self.flat, self.probe}
        broad = set(self.answers)
        def pin(names, *, shape=False):
            chunks = []
            for key in names:
                blob = ("results/" + key).encode("utf-8") + b"\0"
                if shape:
                    blob += str(len(self.answers[key].encode("utf-8"))).encode("ascii") + b"\0"
                chunks.append(blob)
            return {"count": len(chunks), "sha256": hashlib.sha256(b"".join(sorted(chunks))).hexdigest()}

        def pins(probes):
            keys = broad if probes else first
            orphans = self.orphans if probes else {self.probe}
            return {"orphans": pin(orphans), "empty_answers": pin(set()),
                    "answer_shape": pin(keys, shape=True)}

        memory = {"corpus/texts/" + key + ".txt": CANARY + ":source" for key in self.corpus_ids}
        memory["corpus/probes.json"] = json.dumps([{"id": "probe-id", "text": CANARY + ":probe"}])
        if self.index_present:
            memory["corpus/index.json"] = json.dumps(self.index_rows)
        memory.update({"results/" + k: v for k, v in self.answers.items()})
        inv = [PurePosixPath(k) for k in memory if k.endswith(".txt")]
        def open_synthetic(_base, path):
            if path.as_posix() not in memory:
                raise FileNotFoundError(CANARY)
            text = memory[path.as_posix()]
            return SimpleNamespace(read_text=lambda *, encoding: text)
        stack = self.stack
        # The production aggregate witness belongs to the real release; the independent
        # declared fixture has one H4 member and one historical path.
        stack.enter_context(patch.object(self.script, "H4_WITNESS", (1, 1)))
        # These pre-registry tests keep exercising the original in-memory inventory.
        # Supply a separate known-good registered pair at its consumer boundary.
        # test_h45_archive tests the actual registration, pins and bytes underneath.
        stack.enter_context(patch.object(self.inputs, "_H5_REGISTRATION", None))
        registered_run = "fixture-registered"
        self.registered_src = registered_run + "/sources/case-local.txt"
        self.registered_key = registered_run + "/outputs/lane/case-local.txt"
        self.registered_pair = (CANARY + ":registered-source", CANARY + ":registered-answer")
        stack.enter_context(patch.object(self.script, "H5_RUN", registered_run))
        stack.enter_context(patch.object(self.script, "LEAP_RUN", None))
        stack.enter_context(patch.object(self.script, "H5_WITNESS", (1, 1, 1)))
        original_archive = self.inputs.archive

        def with_registration(base, *, probes, inventory=None):
            sources, pairs = original_archive(base, probes=probes, inventory=inventory)
            sources = dict(sources)
            sources[self.registered_src] = self.registered_pair[0]
            if inventory is not None:
                inventory.registered_h5[self.registered_key] = self.registered_src
                inventory.history.add(self.registered_key)
                inventory.joined.add(self.registered_key)
            return sources, list(pairs) + [(self.registered_key, *self.registered_pair)]

        stack.enter_context(patch.object(self.inputs, "archive", side_effect=with_registration))
        stack.enter_context(patch.object(self.inputs, "_scope_pins", side_effect=pins))
        stack.enter_context(patch.object(self.inputs, "_inventory", return_value=inv))
        stack.enter_context(patch.object(self.inputs, "_archive_file", side_effect=open_synthetic))

        def engine(bad, visits, warn=()):
            def compare(src, answer):
                visits.append((src, answer))
                issue = {"kind": "lost", "what": CANARY, "detail": CANARY + ":detail"}
                value = {"errors": [issue] if answer in bad else [], "checks": [issue] if answer in warn else []}
                if visits is self.seen_new and self.extra_report is not None and answer == self.answers[self.flat]:
                    value.update(self.extra_report)
                return value
            return SimpleNamespace(compare=compare)

        stack.enter_context(patch.object(self.script, "_load_article_splitter", return_value=plain_article))
        stack.enter_context(patch.object(self.script, "_baseline",
                                         return_value=engine(self.old_bad, self.seen_old)))
        stack.enter_context(patch.object(self.script, "load", return_value=engine(self.new_bad, self.seen_new, self.new_warn)))
        def properties(texts, *_):
            self.properties_seen.extend(texts)
            return {}
        stack.enter_context(patch.object(self.script, "properties", side_effect=properties))

    def invoke(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = self.script.main(["--isolated", "--against", "invented-base"])
        log = out.getvalue() + err.getvalue()
        for hidden in list(self.answers.values()) + [CANARY, RUN, "case-four", "case-five", "probe-id"]:
            self.assertNotIn(hidden, log)
        return status, log

    def test_includes_every_joined_lane_once_and_keeps_legacy(self):
        self.mount()
        status, log = self.invoke()
        self.assertEqual(0, status, log)
        want = collections.Counter((CANARY + (":probe" if key == self.probe else ":source"), answer)
                                   for key, answer in self.answers.items())
        want[self.registered_pair] += 1
        self.assertEqual(want, collections.Counter(self.seen_old))
        self.assertEqual(want, collections.Counter(self.seen_new))
        self.assertTrue(set(self.answers.values()).issubset(self.properties_seen))
        for group, count in [("all", 6), ("h4", 1), ("h5", 1), ("h5-index", 1), ("protected-nested-outputs", 2)]:
            self.assertIn("[%s]: ожидается %d; сравнено %d" % (group, count, count), log)

    def test_nested_error_swap_still_fails_with_equal_marginals(self):
        self.old_bad.add(self.answers[self.h4])
        self.new_bad.add(self.answers[self.h5])
        self.mount()
        status, log = self.invoke()
        self.assertEqual(1, status, log)
        self.assertIn("Появились ошибки в парах: 1. Исчезли все ошибки в парах: 1.", log)
        self.assertIn("защищённые: пар 3; с изменениями 2", log)

    def test_warning_only_delta_stays_red_without_error_flip(self):
        self.new_warn.add(self.answers[self.other_lane])
        self.mount()
        status, log = self.invoke()
        self.assertEqual(1, status, log)
        self.assertIn("Появились ошибки в парах: 0. Исчезли все ошибки в парах: 0.", log)

    def test_same_counts_substituted_identity_is_incomplete(self):
        self.mount()
        real = self.script.eval_pairs
        def wrong(snapshot):
            for run, group, name, before, after in real(snapshot):
                yield ("invented-replacement" if after == self.answers[self.h5] else run,
                       group, name, before, after)
        with patch.object(self.script, "eval_pairs", side_effect=wrong):
            status, log = self.invoke()
        self.assertEqual(2, status, log)
        self.assertIn("[all]: ожидается 6; сравнено 6", log)

    def test_joined_pair_lost_after_pin_calculation_is_not_ignored(self):
        self.mount()
        real = self.inputs._archive_snapshot
        def lose_pair(*args, **kwargs):
            pins, sources, rows, empty = real(*args, **kwargs)
            if kwargs["probes"]:
                rows = [row for row in rows if row[0] != self.h4]
            return pins, sources, rows, empty
        with patch.object(self.inputs, "_archive_snapshot", side_effect=lose_pair):
            status, log = self.invoke()
        self.assertEqual(2, status, log)
        self.assertEqual([], self.seen_old)

    def test_pinned_but_absent_required_group_is_not_a_zero_delta_pass(self):
        del self.answers[self.h4]
        self.mount()
        status, log = self.invoke()
        self.assertEqual(2, status, log)
        self.assertIn("[h4]: ожидается 0; сравнено 0", log)
        self.assertIn("Источники [h4]: в индексе 1; в корпусе 1; с парой 0; подтверждено 0", log)

    def test_unindexed_h5_history_is_not_evidence_of_a_comparison(self):
        # Historical output remains; no matching membership or source exists.
        self.index_rows.pop()
        self.corpus_ids.remove("case-five")
        historical = RUN + "/stage/h5_synthetic/outputs/lane/case-five.txt"
        self.answers[historical] = self.answers.pop(self.h5)
        self.orphans.add(historical)
        self.new_warn.add(self.answers[self.flat])  # nonzero delta must still be reported on status 2
        self.mount()
        status, log = self.invoke()
        self.assertEqual(2, status, log)
        self.assertIn("[all]: ожидается 5; сравнено 5", log)
        self.assertIn("Сопоставлены все доступные пары: 1", log)
        self.assertIn("Исторических ответов без пары: 1", log)
        self.assertIn("Исторические признаки [h5]: ответов 1; без пары 1; исходников с префиксом 0", log)
        self.assertNotIn("Источники [h5-index]", log)  # no global H5 members remain
        self.assertIn("Источники [h5]: в реестре 1; линий 1; ответов 1; подтверждено 1", log)
        self.assertIn("Защищённая база не подтверждена: 1", log)
        self.assertIn("Изменилось пар: 1", log)
        self.assertNotIn("h5_synthetic", log)
        self.assertEqual(5, len(self.seen_old))
        self.assertEqual(5, len(self.seen_new))

    def test_partial_prior_source_loss_cannot_pass_on_a_nonempty_set(self):
        self.index_rows.append({"id": "absent-source", "set": "holdout5"})
        key = RUN + "/stage/review/outputs/lane/absent-source.txt"
        self.answers[key] = CANARY + ":unpaired"
        self.orphans.add(key)
        self.mount()
        status, log = self.invoke()
        self.assertEqual(2, status, log)
        self.assertIn("[all]: ожидается 6; сравнено 6", log)
        self.assertIn("[h5-index]: ожидается 2; сравнено 1", log)
        self.assertIn("Источники [h5-index]: в индексе 2; в корпусе 1; с парой 1; подтверждено 0", log)
        self.assertNotIn("absent-source", log)

    def test_missing_index_does_not_discard_present_pair_deltas(self):
        self.index_present = False
        self.new_warn.add(self.answers[self.h4])
        self.mount()
        status, log = self.invoke()
        self.assertEqual(2, status, log)
        self.assertIn("Изменилось пар: 1", log)
        self.assertIn("Сопоставлены все доступные пары: 1", log)
        self.assertIn("Индекс корпуса не подтверждён: 1", log)
        self.assertNotIn("незащищённые: пар", log)

    def test_duplicate_or_malformed_index_does_not_grant_membership(self):
        self.mount()
        for rows in ([], {}, [{}], [{"id": "a", "set": 7}],
                     [{"id": "a", "set": "holdout4"}, {"id": "a", "set": "holdout5"}]):
            reader = SimpleNamespace(read_text=lambda *, encoding: json.dumps(rows))
            with self.subTest(row_count=len(rows)), patch.object(self.inputs, "_archive_file", return_value=reader):
                with self.assertRaises(self.inputs.VerificationError):
                    self.inputs.corpus_sets(Path("."))

    def test_release_aggregate_mismatch_fails_even_with_locally_complete_pairs(self):
        self.mount()
        with patch.object(self.script, "H4_WITNESS", (1, 2)):
            status, log = self.invoke()
        self.assertEqual(2, status, log)
        self.assertIn("Источники [h4]: в индексе 1; в корпусе 1; с парой 1; подтверждено 0", log)

    def test_extra_report_field_missing_from_one_side_is_not_equality(self):
        self.extra_report = {"receipt_hint": CANARY}
        self.mount()
        status, log = self.invoke()
        self.assertEqual(1, status, log)
        self.assertIn("Пар с изменениями только прочих полей отчёта: 1", log)


if __name__ == "__main__":
    unittest.main()
