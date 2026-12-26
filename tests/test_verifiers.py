# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Prove that missing inputs, silent skips and plausible but wrong reports fail the
#          offline verifiers, without giving the public run access to the release archive.
# SCOPE: Public data, real Node adapter, synthetic unittest sources, Git replies and file tree.
#        No archive, Git history, temporary files, network or model required.
# DEPENDS: Python 3.8+ stdlib; Node; check_inputs.py, check_site_facts.py and check_scripts.py.
# LINKS: V-M-SITE-FACTS; V-M-CHECK-SCRIPTS; R-SITE-FACTS; R-RECEIPT; R-FACTS; R-PASTE; R-HOLDOUT.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# PublicInputsTest: require every authorized ID; reject partial unittest sources.
# ParityTest: real four-field parity; catch missing replies and single-field changes.
# ComparisonTest: transformation properties and per-pair, per-cause baseline changes.
# IsolationTest / ArchiveInventoryTest: virtual inventory, swapped reports, aggregate-only failures.
# END_MODULE_MAP
import copy
import io
import json
import subprocess
import sys
import unittest

from test_article_comparison import plain_article
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import check_inputs as inputs  # noqa: E402
import check_scripts as scripts  # noqa: E402
import check_site_facts as site  # noqa: E402
sys.path.pop(0)

PUBLIC = [("5", "Можно оплатить картой.", "Нужно оплатить картой.")]
UNIT = [("test:1", "На складе 12 мест.", "На складе 10 мест.")]
VIRTUAL = ROOT / "synthetic-tree"
TOKEN = "SYNTHETIC_PRIVATE"
PATH = "D:/" + TOKEN + "/h4_01.txt"


def invoke(module, *args):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = module.main(list(args))
    return status, out.getvalue(), err.getvalue()


def message(kind="lost", what="число", detail="12"):
    return {"kind": kind, "what": what, "detail": detail}


def report(errors=(), checks=()):
    return {"errors": list(errors), "checks": list(checks), "service": [], "counts": {}}


# START_BLOCK_PUBLIC
class PublicInputsTest(unittest.TestCase):
    def test_only_the_exact_approved_id_set_is_valid(self):
        data = json.loads((ROOT / "tests/data/acceptance.json").read_text(encoding="utf-8"))
        pairs, _ = inputs.public_cases(ROOT)
        self.assertEqual((len(pairs), len({b for _, b, _ in pairs})), (100, 65))
        self.assertEqual([r["id"] for r in data], [key for key, _, _ in pairs])
        bad = [None, {}, [], [False], data[:-1], data + data[:1], data[:-1] + data[:1]]
        for field, value in (("id", TOKEN), ("id", 1), ("before", None), ("after", " \n"), ("after", [])):
            bad.append([dict(data[0], **{field: value})] + data[1:])
        # Ordinary json.loads would quietly accept the last id in an otherwise valid file.
        duplicate_key = json.dumps(data).replace("{", '{"id": "other", ', 1)
        samples = [json.dumps(rows) for rows in bad] + ["[", duplicate_key]
        for index, sample in enumerate(samples):
            with self.subTest(index=index), mock.patch.object(Path, "read_text", return_value=sample), \
                    mock.patch.object(site, "test_pairs", return_value=UNIT):
                for module in (scripts, site):
                    status, out, err = invoke(module)
                    self.assertEqual(status, 2)
                    self.assertNotIn(TOKEN, out + err)
        with mock.patch.object(Path, "read_text", side_effect=FileNotFoundError(PATH)):
            status, out, err = invoke(scripts)
            self.assertEqual(status, 2)
            self.assertNotIn(TOKEN, out + err)

    def test_unittest_error_failure_skip_or_no_calls_never_supply_pairs(self):
        real = mock.Mock()
        cf = SimpleNamespace(compare=real)

        class Source(unittest.TestCase):
            def test_pair(self):
                if mode != "empty":
                    cf.compare("Было 1.", "Стало 2.")
                if mode == "skip":
                    self.skipTest("после сравнения")
                if mode == "failure":
                    self.fail(TOKEN)
                if mode == "error":
                    raise RuntimeError(TOKEN)

        for mode in ("ok", "empty", "skip", "failure", "error", "no-tests"):
            source = SimpleNamespace(cf=cf, Source=Source if mode != "no-tests" else None)
            with self.subTest(mode=mode), mock.patch.object(inputs, "load", return_value=source):
                if mode == "ok":
                    self.assertEqual(site.test_pairs(), [("test:1", "Было 1.", "Стало 2.")])
                else:
                    with self.assertRaises(inputs.VerificationError):
                        site.test_pairs()
                self.assertIs(cf.compare, real)

    def test_unittest_cannot_silently_run_only_part_of_the_suite(self):
        cf = SimpleNamespace(compare=mock.Mock())

        class Partial(unittest.TestSuite):
            def run(self, result, debug=False):
                # No unittest error or skip: the second case simply never starts.
                return unittest.TestSuite(list(self)[:1]).run(result, debug)

        def run_pair():
            cf.compare("Цена 1.", "Цена 2.")

        suite = Partial([unittest.FunctionTestCase(run_pair) for _ in range(2)])
        with mock.patch.object(inputs, "load", return_value=SimpleNamespace(cf=cf)), \
                mock.patch.object(unittest.defaultTestLoader, "loadTestsFromModule", return_value=suite), \
                mock.patch.object(site, "node_reports") as node:
            self.assertEqual(invoke(site)[0], 2)
            node.assert_not_called()
            cf.compare.assert_called_once()

    def test_public_commands_never_walk_or_read_the_virtual_archive(self):
        approved = ROOT / "tests/data/acceptance.json"
        rows = [{"id": key, "before": "Цена 1.", "after": "Цена 1."} for key in sorted(inputs.PUBLIC_IDS)]
        rows[0].update(after="Цена 2.")
        files = {approved: json.dumps(rows)}
        forbidden = []

        def read(path, *args, **kw):
            if path != approved:
                forbidden.append(path)
                raise AssertionError(TOKEN)
            return files[path]

        base = SimpleNamespace(compare=lambda a, b: report())
        with mock.patch.object(Path, "read_text", read), mock.patch.object(Path, "write_bytes", autospec=True) as write, \
                mock.patch.object(Path, "glob", side_effect=AssertionError(TOKEN)) as walk, \
                mock.patch.object(Path, "rglob", side_effect=AssertionError(TOKEN)) as recurse, \
                mock.patch.object(inputs, "archive", side_effect=AssertionError(TOKEN)) as archive, \
                mock.patch.object(scripts, "EVAL", VIRTUAL), mock.patch.object(site, "EVAL", VIRTUAL), \
                mock.patch.object(scripts, "_baseline", return_value=base), \
                mock.patch.object(site, "test_pairs", return_value=UNIT):
            for decoys in (False, True):
                if decoys:
                    for name in ("h4_01.txt", "h5_01.txt"):
                        files[VIRTUAL / "corpus/texts" / name] = TOKEN
                        files[VIRTUAL / "results/run/outputs/system" / name] = TOKEN
                status, out, err = invoke(site, "--every", "15")
                self.assertEqual(status, 0, out + err)
                self.assertIn("101", out)
                status, summary, errors = invoke(scripts, "--against", "base", "--audited", "1", "--rows", "out.json")
                self.assertEqual(status, 0, summary + errors)
                saved = write.call_args.args[1].decode("utf-8")
                self.assertEqual({row["id"] for row in json.loads(saved)}, {"1"})
                for text in (TOKEN, "h4_01", "h5_01"):
                    self.assertNotIn(text, out + err + summary + errors + saved)
            self.assertEqual(forbidden, [])
            walk.assert_not_called()
            recurse.assert_not_called()
            archive.assert_not_called()
# END_BLOCK_PUBLIC


# START_BLOCK_PARITY
class ParityTest(unittest.TestCase):
    def test_real_adapter_and_all_public_pairs(self):
        with mock.patch.object(site, "test_pairs", return_value=UNIT), \
                mock.patch.object(site, "eval_pairs", side_effect=AssertionError) as archive:
            status, out, err = invoke(site)
            self.assertEqual((status, err), (0, ""), out + err)
            self.assertIn("101", out)
            archive.assert_not_called()

    def test_no_mandatory_source_can_disappear(self):
        for cases, tests, saved, flags in (([], UNIT, [], []), (PUBLIC, [], [], []),
                                           (PUBLIC, [("h4_01.txt", TOKEN, TOKEN)], [], []),
                                           (PUBLIC, UNIT * 2, [], []), (PUBLIC, UNIT, [], ["--isolated"])):
            with mock.patch.object(inputs, "public_cases", return_value=(cases, set())), \
                    mock.patch.object(site, "test_pairs", return_value=tests), \
                    mock.patch.object(site, "eval_pairs", return_value=saved), \
                    mock.patch.object(site, "node_reports") as node:
                status, out, err = invoke(site, *flags)
                self.assertEqual(status, 2)
                self.assertNotIn(TOKEN, out + err)
                node.assert_not_called()

    def test_lost_extra_or_single_corrupt_js_result(self):
        good = site.node_reports(PUBLIC + UNIT)
        self.assertEqual(set(good[0]), {"result", "render", "receipt", "receipt_hint"})
        self.assertTrue(good[0]["result"]["checks"])
        with mock.patch.object(inputs, "public_cases", return_value=(PUBLIC, set())), \
                mock.patch.object(site, "test_pairs", return_value=UNIT):
            for bad in ([], good[:-1], good + good[:1]):
                with mock.patch.object(site, "node_reports", return_value=bad):
                    self.assertEqual(invoke(site)[0], 1)
            for field in good[0]:
                bad = copy.deepcopy(good)
                if field == "result":
                    bad[0][field]["checks"].pop()
                else:
                    bad[0][field] += "!"
                with self.subTest(field=field), mock.patch.object(site, "node_reports", return_value=bad):
                    status, out, _ = invoke(site)
                    self.assertEqual(status, 1)
                    self.assertIn("$." + field, out)
        self.assertTrue(site.first_diff(True, 1))
        self.assertTrue(site.first_diff(0, "0"))
        self.assertIsNone(site.first_diff(0, 0.0))

    def test_missing_node_and_tool_failures_are_not_a_pass(self):
        with mock.patch.object(site, "test_pairs", return_value=UNIT), \
                mock.patch.object(inputs, "public_cases", return_value=(PUBLIC, set())):
            with mock.patch.object(site.shutil, "which", return_value=None):
                self.assertEqual(invoke(site)[0], 2)
            for code, data in ((1, b"[]"), (0, b""), (0, b"{}"), (0, b"[NaN]")):
                proc = subprocess.CompletedProcess([], code, data, TOKEN.encode())
                with mock.patch.object(subprocess, "run", return_value=proc):
                    status, out, err = invoke(site)
                    self.assertEqual(status, 2)
                    self.assertNotIn(TOKEN, out + err)
            with mock.patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, PATH)):
                status, out, err = invoke(scripts, "--against", "base")
                self.assertEqual(status, 2)
                self.assertNotIn(TOKEN, out + err)
# END_BLOCK_PARITY


# START_BLOCK_COMPARISON
class ComparisonTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cleaner = scripts.load("clean_paste", scripts.SCRIPTS / "clean_paste.py")

    def test_checks_alone_break_each_paste_invariant(self):
        text = "Две строки.\nВторая строка."
        for label, marker in (("CRLF", "\r\n"), ("NBSP", "\u00a0"), ("BOM", "\ufeff")):
            engine = SimpleNamespace(compare=lambda b, a: report(checks=[message("hedge")] if marker in a else []))
            with self.subTest(variant=label):
                fails = scripts.properties({text: "case"}, engine, self.cleaner)
                self.assertEqual(set(fails), {label + " changes facts"})
        with self.assertRaises(inputs.VerificationError):
            scripts.properties({}, engine, self.cleaner)
        malformed = SimpleNamespace(compare=lambda b, a: {"errors": [], "checks": None})
        self.assertIn("crash", scripts.properties({text: "case"}, malformed, self.cleaner))

    def compare(self, old, new, *flags):
        _, source, edit = PUBLIC[0]
        previous = SimpleNamespace(compare=lambda b, a: old)
        current = SimpleNamespace(compare=lambda b, a: new if (b, a) == (source, edit) else report())
        with mock.patch.object(inputs, "public_cases", return_value=(PUBLIC, {"5"})), \
                mock.patch.object(scripts, "_baseline", return_value=previous), \
                mock.patch.object(scripts, "load", side_effect=[current, self.cleaner]), \
                mock.patch.object(Path, "write_bytes", autospec=True) as write:
            status, out, err = invoke(scripts, "--against", "base", "--rows", "out.json", *flags)
            rows = json.loads(write.call_args.args[1]) if write.called else None
            return status, out + err, rows

    def test_per_cause_removal_addition_and_wording_are_separate(self):
        warning = message("hedge", "оговорка", "минимум")
        old = report([message()], [warning, warning, message("scope")])
        new = report([message("swap")], [dict(warning, detail="не менее"), warning])
        status, out, rows = self.compare(old, new)
        self.assertEqual(status, 1, out)
        self.assertCountEqual([(r["channel"], r["change"], r["kind"], r["before"], r["after"]) for r in rows], [
            ("errors", "-", "lost", "12", None), ("errors", "+", "swap", None, "12"),
            ("checks", "-", "scope", "12", None), ("checks", "~", "hedge", "минимум", "не менее"),
        ])
        self.assertEqual(self.compare(new, report(new["errors"], reversed(new["checks"])))[0], 0)
        self.assertEqual(self.compare(report([message()]), report([message("unit")]))[0], 1)
        self.assertEqual(self.compare(report([message()]), report([message(what="дата")]))[0], 1)
        self.assertEqual(self.compare(report([message()]), report([message(detail="13")]))[0], 1)
        self.assertEqual(self.compare(report(), report(checks=[warning]))[0], 1)
        self.assertEqual(self.compare(report(checks=[warning, warning]), report(checks=[warning]))[0], 1)
        self.assertEqual(self.compare(report(), {"errors": []})[0], 2)

    def test_review_must_match_the_changed_public_ids_exactly(self):
        old, new = report(checks=[message("modality")]), report()
        status, out, _ = self.compare(old, new, "--show", "0")
        self.assertEqual(status, 1)
        self.assertIn("1 → 0 из 1", out)
        self.assertIn("5", out)
        status, out, rows = self.compare(old, new, "--audited", "5")
        self.assertEqual(status, 0, out)
        self.assertTrue(rows[0]["audited"])
        self.assertIn("modality", out)
        for flags in (("--audited", "6"), ("--audited", "5", "--audited", "6"),
                      ("--audited", "5", "--audited", "5")):
            self.assertNotEqual(self.compare(old, new, *flags)[0], 0)
        with mock.patch.object(scripts, "properties", return_value={"crash": [("5", "сбой")]}):
            self.assertEqual(self.compare(old, new, "--audited", "5")[0], 1)
        with mock.patch.object(scripts, "against", return_value=([], {}, {}, {}, 0, 0)):
            self.assertEqual(self.compare(new, new)[0], 1)
    def test_pinned_public_review_requires_exact_rows_not_just_ids(self):
        old, new = report(checks=[message("modality")]), report()
        _, _, proposed = self.compare(old, new)
        self.assertEqual(len(proposed), 1)
        with mock.patch.object(scripts, "_approved_public_rows", return_value=proposed):
            status, _, rows = self.compare(old, new)
            self.assertEqual(status, 0)
            self.assertTrue(rows[0]["audited"])
            self.assertEqual(self.compare(report(), report())[0], 0)
            self.assertEqual(self.compare(old, report(checks=[message("hedge")]))[0], 1)
            self.assertEqual(self.compare(report(checks=[message("modality")] * 2), new)[0], 1)
            # Manual --audited remains exact on IDs and cannot widen the CI automatic review.
            self.assertEqual(self.compare(old, new, "--audited", "5")[0], 0)
        with mock.patch.object(scripts, "_approved_public_rows", return_value=proposed * 2):
            self.assertEqual(self.compare(old, new)[0], 1)
        with mock.patch.object(scripts, "_approved_public_rows", return_value=[]):
            self.assertEqual(self.compare(old, new)[0], 2)
        actual = scripts._approved_public_rows()
        self.assertEqual(len(actual), 59)
        self.assertEqual(len({row["id"] for row in actual}), 41)
        self.assertEqual(len({scripts._row_key(row) for row in actual}), 59)
        ratio_rows = [scripts._row_key(row) for row in actual if row["id"] == "40"]
        self.assertEqual(ratio_rows, [("40", "+", "errors", "added", "число", None, "21:13")])
# END_BLOCK_COMPARISON


# START_BLOCK_ISOLATION
class IsolationTest(unittest.TestCase):
    def setUp(self):
        self.sources = {"h4_01": TOKEN + " 12.", "h5_01": TOKEN + " 15."}
        self.answers = [(TOKEN + "/outputs/system/" + name + ".txt", text, text if name == "h4_01" else TOKEN + " 16.")
                        for name, text in self.sources.items()]
        # Synthetic only: even an unexpected call to the archive loader cannot read real data.
        archive = mock.patch.object(inputs, "archive", return_value=(self.sources, self.answers))
        self.archive = archive.start()
        self.addCleanup(archive.stop)
        # These tests exercise fact parity and redaction using two saved answers.
        # The archived-note gate has its own 301-answer synthetic tests below.
        notes = mock.patch.object(site, "archive_notes", return_value=(301, 0))
        self.notes = notes.start()
        self.addCleanup(notes.stop)
        for patch in (mock.patch.object(site, "test_pairs", return_value=UNIT),
                      mock.patch.object(inputs, "public_cases", return_value=(PUBLIC, set()))):
            patch.start()
            self.addCleanup(patch.stop)

    def isolated(self, module, expected, *args):
        status, out, err = invoke(module, "--isolated", *args)
        self.assertEqual(status, expected, out + err)
        for text in (TOKEN, "h4_01", "h5_01", "system", "D:/", str(ROOT), "Traceback", "$.result"):
            self.assertNotIn(text, out + err)
        return out + err

    def test_swapped_js_reports_fail_even_when_totals_match(self):
        reports = site.node_reports(PUBLIC + UNIT + self.answers)
        with mock.patch.object(site, "node_reports", return_value=reports):
            self.isolated(site, 0)
            self.notes.assert_called_once_with(list(self.answers))
            reports[-2:] = reports[-2:][::-1]
            self.assertIn("Расхождений: 2", self.isolated(site, 1, "--show", "100"))

    def test_swapped_baseline_reports_and_property_errors_are_aggregate_only(self):
        # The broad loader also supplies the pre-join inventory. An archive mock that
        # only returns finished pairs cannot establish even an unchanged reference.
        names = {"h4_01"}
        original = self.sources.pop("h5_01")
        registered_run = "fixture-registered"
        src = registered_run + "/sources/h5_01.txt"
        ref = registered_run + "/outputs/system/h5_01.txt"
        self.sources[src] = original
        self.answers[-1] = (ref, original, self.answers[-1][2])
        wanted = {k for k, _, _ in self.answers}

        def snapshot(base, *, probes, inventory=None):
            if inventory is not None:
                self.assertTrue(probes)
                inventory.corpus.update(names)
                inventory.registered_h5[ref] = src
                inventory.history.update(wanted)
                inventory.joined.update(wanted)
            return self.sources, self.answers

        self.archive.side_effect = snapshot
        for stub in (mock.patch.object(scripts, "_load_article_splitter", return_value=plain_article),
                     mock.patch.object(inputs, "corpus_sets", return_value={"h4_01": "holdout4"}),
                     mock.patch.object(scripts, "H4_WITNESS", (1, 1)),
                     mock.patch.object(scripts, "H5_RUN", registered_run),
                     mock.patch.object(scripts, "LEAP_RUN", None),
                     mock.patch.object(scripts, "H5_WITNESS", (1, 1, 1))):
            stub.start()
            self.addCleanup(stub.stop)
        current = scripts.load("current", scripts.SCRIPTS / "check_facts.py")
        with mock.patch.object(scripts, "_baseline", return_value=current):
            self.isolated(scripts, 0, "--against", TOKEN)
        replies = [current.compare(b, a) for _, b, a in self.answers]
        old = SimpleNamespace(compare=mock.Mock(side_effect=replies[::-1]))
        with mock.patch.object(scripts, "_baseline", return_value=old):
            self.assertIn("Изменилось пар: 2", self.isolated(scripts, 1, "--against", TOKEN))
        with mock.patch.object(scripts, "properties", return_value={TOKEN: [(PATH, TOKEN)]}):
            self.isolated(scripts, 1)

    def test_errors_never_echo_arguments_paths_or_subprocess_output(self):
        with mock.patch.object(Path, "write_bytes") as write:
            self.isolated(scripts, 2, "--against", TOKEN, "--rows", PATH)
            self.isolated(scripts, 2, "--against", TOKEN, "--audited", "5")
            self.isolated(site, 2, "--show", PATH)
            write.assert_not_called()
            self.archive.assert_not_called()
        for code, stdout in ((1, TOKEN.encode()), (0, b"not JSON")):
            with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], code, stdout, PATH)):
                self.isolated(site, 2)

        def broken(*args, **kwargs):
            print(TOKEN)
            print(PATH, file=sys.stderr)
            raise OSError(PATH)

        self.archive.side_effect = broken
        for module in (site, scripts):
            self.isolated(module, 2)

    def test_archive_notes_failure_is_an_isolated_nonzero_verdict(self):
        self.notes.return_value = (301, 1)
        self.isolated(site, 1)
        self.notes.side_effect = inputs.VerificationError("Неполная сверка.")
        self.isolated(site, 2)

    def test_isolated_site_compares_the_verified_empty_pair(self):
        key, before, _ = self.answers[-1]
        self.answers[-1] = (key, before, "")
        with mock.patch.object(site, "node_reports", wraps=site.node_reports) as node:
            self.isolated(site, 0)
            self.assertEqual(node.call_args[0][0], PUBLIC + UNIT + self.answers)
            self.notes.assert_called_once_with(self.answers)

    def test_empty_archive_cannot_fall_back_to_public_cases(self):
        self.archive.return_value = self.sources, []
        for module in (site, scripts):
            self.isolated(module, 2)


def archive_fixture_pins(files, answer_names, orphan_names):
    # Independent encoder for this synthetic ledger: scoped names and LF-normalized
    # UTF-8 answer lengths. Not an enrolment path in the runtime verifier.
    import hashlib

    def digest(names, with_lengths=False):
        records = []
        for name in names:
            record = name.encode("utf-8") + b"\0"
            if with_lengths:
                record += str(len(files[name].encode("utf-8"))).encode("ascii") + b"\0"
            records.append(record)
        return {"count": len(records), "sha256": hashlib.sha256(b"".join(sorted(records))).hexdigest()}

    return {"orphans": digest(orphan_names), "empty_answers": digest(
        [name for name in answer_names if not files[name].strip()]),
        "answer_shape": digest(answer_names, with_lengths=True)}


class ArchiveInventoryTest(unittest.TestCase):
    def setUp(self):
        # These four independent fixtures model the original inventory only.
        # Registered-run fail-closed cases are mandatory in test_h45_archive.
        registration = mock.patch.object(inputs, "_H5_REGISTRATION", None)
        registration.start()
        self.addCleanup(registration.stop)

    def test_inventory_is_checked_before_deduplication(self):
        first, second = ("results/" + run + "/outputs/sys/h4_01.txt" for run in ("a", "b"))
        source = "corpus/texts/h4_01.txt"
        probe, saved = "corpus/probes.json", "results/a/probes/sys/p1.txt"
        files = {source: TOKEN, first: "Тот же ответ", second: "Тот же ответ", saved: "Ответ на пробу",
                 probe: json.dumps([{"id": "p1", "text": "Проба"}])}
        listing = b"\0".join(key.encode() for key in files if key != probe) + b"\0"

        def read(path, *args, **kwargs):
            key = path.relative_to(VIRTUAL).as_posix()
            if key not in files:
                raise FileNotFoundError(key)
            return files[key]

        index_reply = subprocess.CompletedProcess([], 0, listing)

        def git_reply(argv, **kwargs):
            if "ls-files" in argv:
                return index_reply
            if "diff" in argv:
                return subprocess.CompletedProcess([], 0, b"")
            raise AssertionError("unexpected Git call")

        with mock.patch.object(Path, "read_text", read), \
                mock.patch.object(inputs, "_scope_pins", side_effect={
                    False: archive_fixture_pins(files, [first, second], []),
                    True: archive_fixture_pins(files, [first, second, saved], [])}.__getitem__), \
                mock.patch.object(subprocess, "run", side_effect=git_reply):
            self.assertEqual(len(inputs.archive(VIRTUAL, probes=True)[1]), 3)
            snapshot = inputs.archive(VIRTUAL, probes=False)
            self.assertEqual(len(scripts.eval_texts(snapshot)), 2)
            self.assertEqual(len(list(scripts.eval_pairs(snapshot))), 2)
            for key in (source, second, saved):
                with mock.patch.dict(files):
                    del files[key]
                    with self.assertRaises((FileNotFoundError, inputs.VerificationError)):
                        inputs.archive(VIRTUAL, probes=True)
            for key, value in ((second, ""), (source, " "), (probe, "[]"),
                               (probe, json.dumps(json.loads(files[probe]) * 2))):
                with mock.patch.dict(files, {key: value}), self.assertRaises(inputs.VerificationError):
                    inputs.archive(VIRTUAL, probes=True)
            for raw in (b"", listing[:-1], listing.replace(source.encode() + b"\0", b""),
                        listing.replace(saved.encode() + b"\0", b"")):
                index_reply = subprocess.CompletedProcess([], 0, raw)
                with self.assertRaises(inputs.VerificationError):
                    inputs.archive(VIRTUAL, probes=True)
    def test_aggregate_enrolment_is_opt_in_and_rejects_incomplete_reads(self):
        compute = inputs.load("_synthetic_compute_pins", ROOT / "scripts/compute_pins.py")
        valid = {
            "outputs": archive_fixture_pins({"results/x": ""}, ["results/x"], []),
            "parity": archive_fixture_pins({"results/y": "Y"}, ["results/y"], [])}
        def emit(base, *, probes, for_enrolment):
            self.assertTrue(for_enrolment)
            return valid["parity" if probes else "outputs"], {}, [], set()
        with mock.patch.object(inputs, "_archive_snapshot", side_effect=emit) as capture:
            status, out, err = invoke(compute)
            self.assertEqual((status, out), (2, ""))
            capture.assert_not_called()
            status, out, err = invoke(compute, "--isolated")
            self.assertEqual((status, json.loads(out), err), (0, valid, ""))
            self.assertNotIn("results/", out)
            self.assertEqual([item[1]["probes"] for item in capture.call_args_list], [False, True])
            capture.side_effect = OSError(TOKEN)
            status, out, err = invoke(compute, "--isolated")
            self.assertEqual((status, out), (2, ""))
            self.assertNotIn(TOKEN, err)
        with mock.patch.object(Path, "read_text", return_value=json.dumps(valid)):
            for flag in (False, True):
                self.assertEqual(inputs._scope_pins(flag), valid["parity" if flag else "outputs"])
        for change in ({"count": True}, {"sha256": None}, {"sha256": "00"}):
            bad = copy.deepcopy(valid)
            bad["outputs"]["empty_answers"].update(change)
            with mock.patch.object(Path, "read_text", return_value=json.dumps(bad)), \
                    self.assertRaises(inputs.VerificationError):
                inputs._scope_pins(True)

    def test_pinned_empty_outputs_are_cases_not_skips(self):
        from pathlib import PurePosixPath as Rel

        source = "corpus/texts/one.txt"
        answer, other = ("results/%s/outputs/sys/one.txt" % n for n in ("a", "b"))
        lost = "results/a/outputs/sys/unjoined.txt"
        probe = "results/a/probes/sys/p1.txt"
        texts = {source: "Source", answer: "", other: "Answer", lost: "", probe: " \n"}
        scopes = {False: [answer, other, lost], True: [answer, other, lost, probe]}
        pins = {flag: archive_fixture_pins(texts, names, [lost]) for flag, names in scopes.items()}

        def layout(base, *, probes):
            return ({"p1": "Probe"} if probes else {}, [Rel(source)],
                    list(map(Rel, scopes[probes])), [Rel(lost)])

        def read(path, *args, **kwargs):
            try:
                return texts[path.relative_to(VIRTUAL).as_posix()]
            except KeyError:
                raise FileNotFoundError("synthetic")

        with mock.patch.object(inputs, "inventory_layout", side_effect=layout), \
                mock.patch.object(inputs, "_scope_pins", side_effect=pins.__getitem__), \
                mock.patch.object(Path, "read_text", read):
            for flag in (False, True):
                snapshot = inputs.archive(VIRTUAL, probes=flag)
                pairs = snapshot[1]
                self.assertEqual([a for _, _, a in pairs], ["", "Answer", " \n"] if flag else ["", "Answer"])
                self.assertIn(("a/outputs/sys/one.txt", "Source", ""), pairs)
                if not flag:
                    self.assertEqual(len(list(scripts.eval_pairs(snapshot))), 2)
                    self.assertIn("", scripts.eval_texts(snapshot))
                for edits in ({other: ""}, {other: "Ans"}, {answer: "x"}, {lost: "x"},
                              {answer: "Answer", other: ""}):
                    with self.subTest(flag=flag, edits=edits), mock.patch.dict(texts, edits), \
                            self.assertRaises(inputs.VerificationError):
                        inputs.archive(VIRTUAL, probes=flag)
                for removed in (answer, lost):
                    with mock.patch.dict(texts), self.assertRaises(FileNotFoundError):
                        del texts[removed]
                        inputs.archive(VIRTUAL, probes=flag)
                extra = "results/c/outputs/sys/one.txt"
                with mock.patch.dict(scopes, {flag: scopes[flag] + [extra]}), \
                        mock.patch.dict(texts, {extra: ""}), self.assertRaises(inputs.VerificationError):
                    inputs.archive(VIRTUAL, probes=flag)
            with mock.patch.dict(texts, {probe: ""}):
                self.assertEqual(len(inputs.archive(VIRTUAL, probes=False)[1]), 2)
                with self.assertRaises(inputs.VerificationError):
                    inputs.archive(VIRTUAL, probes=True)

    def test_exact_orphan_sets_and_staged_deletions(self):

        source = "corpus/texts/one.txt"
        joined = "results/a/outputs/sys/one.txt"
        orphan = "results/a/outputs/sys/old.txt"
        other = "results/a/probes/sys/old-probe.txt"
        probe_answer = "results/a/probes/sys/p1.txt"
        probe_meta = "corpus/probes.json"
        files = {source: "Исходник", joined: "Ответ", orphan: "Исторический ответ",
                 other: "Историческая проба", probe_answer: "Ответ на пробу",
                 probe_meta: json.dumps([{"id": "p1", "text": "Проба"}])}
        paths = [key for key in files if key != probe_meta]
        staged = b""
        expected = {
            False: archive_fixture_pins(files, [joined, orphan], [orphan]),
            True: archive_fixture_pins(files, [joined, orphan, other, probe_answer], [orphan, other]),
        }

        def read(path, *args, **kwargs):
            key = path.relative_to(VIRTUAL).as_posix()
            if key not in files:
                raise FileNotFoundError(key)
            return files[key]

        def reply(argv, **kwargs):
            if "diff" in argv:
                return subprocess.CompletedProcess([], 0, staged)
            if "ls-files" in argv:
                return subprocess.CompletedProcess([], 0, b"".join(k.encode() + b"\0" for k in paths))
            raise AssertionError("unexpected Git call")

        with mock.patch.object(Path, "read_text", read), \
                mock.patch.object(inputs, "_scope_pins", side_effect=expected.__getitem__), \
                mock.patch.object(subprocess, "run", side_effect=reply):
            self.assertEqual(len(inputs.archive(VIRTUAL, probes=False)[1]), 1)
            self.assertEqual(len(inputs.archive(VIRTUAL, probes=True)[1]), 2)
            # A missing/empty historical orphan is an error too, not just a skipped row.
            for path in (joined, orphan, other):
                with mock.patch.dict(files):
                    del files[path]
                    with self.assertRaises((FileNotFoundError, inputs.VerificationError)):
                        inputs.archive(VIRTUAL, probes=True)
                with mock.patch.dict(files, {path: " "}):
                    with self.assertRaises(inputs.VerificationError):
                        inputs.archive(VIRTUAL, probes=True)
            # Replacing one orphan by another at the same count cannot pass.
            index = paths.index(orphan)
            paths[index] = "results/a/outputs/sys/different.txt"
            with self.assertRaises(inputs.VerificationError):
                inputs.archive(VIRTUAL, probes=False)
            # A readable substitute of the same length must fail at the identity
            # boundary too, not later on a missing file or an answer-shape check.
            with mock.patch.dict(files, {paths[index]: files[orphan]}), \
                    mock.patch.object(Path, "read_text", side_effect=AssertionError("read before pin")), \
                    self.assertRaises(inputs.VerificationError):
                inputs.archive(VIRTUAL, probes=False)
            paths[index] = orphan
            paths.append(joined)
            with self.assertRaises(inputs.VerificationError):
                inputs.archive(VIRTUAL, probes=False)
            paths.pop()
            paths.remove(other)
            with self.assertRaises(inputs.VerificationError):
                inputs.archive(VIRTUAL, probes=True)
            paths.append(other)
            staged = joined.encode() + b"\0"
            with self.assertRaises(inputs.VerificationError):
                inputs.archive(VIRTUAL, probes=True)


class ArchivedNotesTest(unittest.TestCase):
    def test_notes_scope_and_length_mismatch_cannot_pass(self):
        saved = [("saved:%d" % i, "Исходник.", "Ответ.\n---\n- Убрал повтор.")
                 for i in range(301)]
        lib = SimpleNamespace(split_notes=lambda a, s: ("Ответ.", "- Убрал повтор."))
        expected = [["Ответ.", "- Убрал повтор."]] * 301
        with mock.patch.object(site.shutil, "which", return_value="node"), \
                mock.patch.object(inputs, "load", return_value=lib), \
                mock.patch.object(subprocess, "run") as run:
            for values, count in ((expected, 0), (expected[:-1], 1),
                                  (expected + expected[:1], 1),
                                  (expected[:-1] + [["wrong", "wrong"]], 1)):
                run.return_value = subprocess.CompletedProcess([], 0, json.dumps(values).encode())
                self.assertEqual(site.archive_notes(saved), (301, count))
            run.reset_mock()
            with self.assertRaises(inputs.VerificationError):
                site.archive_notes(saved[:-1] + [("plain", "Исходник.", "Без примечаний.")])
            run.assert_not_called()


# END_BLOCK_ISOLATION


if __name__ == "__main__":
    unittest.main()
