"""Fresh public fixtures for the raw compatibility lane and the ARTICLE decision.

No archive, Git revision, or model is opened. A lookup table supplies the known
splitter answers to the sparse Python tests; the shipped JS mirror checks that
table separately. Neither table nor JS is a fallback for the sealed Python CLI.
"""
import io
import json
import subprocess
import sys
import unittest
from collections import Counter
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
try:
    import check_scripts as gate
finally:
    sys.path.pop(0)


BODY = "Пришла Тамара. Получено 83 письма."
LOST = "Пришла коллега. Получены письма."
NOTE = "Уточнить для редактора: Тамара, 83."
EXTRA = "Уточнить для редактора: Нина, 96."
PLAIN = "Открыта мастерская."
SERVICE = PLAIN + "\r\n---\r\nАвторская помета: Тамара."
SECTION = "Тропа ведёт к реке.\n---\nКто проверил метку на тропе?"
INLINE = "Камень --- метка у переправы."
SECRET = "NOT_FOR_OUTPUT_7K"
SERVICE_NOTE = "Уточнить для редактора: Тамара."
# (source, full answer, expected answer body, expected notes); the same
# question can be an author's section or a note, depending on the source.
CASES = (
    (BODY, LOST + "\r\n---\r\n" + NOTE, LOST, NOTE),
    (BODY, BODY + "\n---\n" + EXTRA, BODY, EXTRA),
    (SERVICE, PLAIN + "\n---\n" + SERVICE_NOTE, PLAIN, SERVICE_NOTE),
    (SECTION, SECTION, SECTION, ""),
    (PLAIN, SECTION, SECTION.split("\n")[0], SECTION.split("\n")[-1]),
    (INLINE, INLINE, INLINE, ""),
    (PLAIN, "  " + PLAIN + "\r\n" + INLINE + "  ", PLAIN + "\n" + INLINE, ""),
)


def plain_article(answer, source):
    """Explicit dependency double for older tests using already-normalized prose."""
    if answer != answer.strip() or "\r" in answer or "---" in answer:
        raise AssertionError("not a plain synthetic answer")
    return answer, ""


def empty():
    return {"errors": [], "checks": []}


def finding():
    return {"kind": SECRET, "what": SECRET, "detail": SECRET}


def by_arguments(cases=CASES):
    # Locked test answers; reject extra calls with invented source slices.
    table = {(raw, src): (article, notes) for src, raw, article, notes in cases}
    return mock.Mock(side_effect=lambda answer, source: table[answer, source])


def body_of(group):
    return SECRET + " body " + group


def note_of(group):
    return "" if group == "leap" else SECRET + " Уточнить у редактора?"


def full(group):
    return body_of(group) + ("\n---\n" + note_of(group) if note_of(group) else "\r\n")


def observed(fn):
    return SimpleNamespace(compare=mock.Mock(side_effect=fn))


class ArticleComparisonTest(unittest.TestCase):
    def test_split_expectations_match_shipped_public_mirror(self):
        js = """const split = require(process.argv[1]).splitNotes;
        const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
        process.stdout.write(JSON.stringify(input.map(([source, answer]) => split(answer, source))));"""
        proc = subprocess.run(["node", "-e", js, str(ROOT / "site/sverka/notes.js")],
                              input=json.dumps([row[:2] for row in CASES]).encode(),
                              stdout=subprocess.PIPE, check=True, timeout=15)
        self.assertEqual(json.loads(proc.stdout.decode("utf-8")), [list(row[2:]) for row in CASES])

    def test_both_engines_receive_identical_inputs_and_actual_findings(self):
        compare = gate.load("article_fixture_facts", gate.SCRIPTS / "check_facts.py").compare
        findings = {}

        def run(source, answer):
            report = compare(source, answer)
            findings[source, answer] = {(ch, r["kind"], r["detail"]) for ch in ("errors", "checks")
                                        for r in report[ch]}
            return report

        old, new, split = observed(run), observed(run), by_arguments()
        edits = [("r", "lane", str(i), src, raw) for i, (src, raw, _, _) in enumerate(CASES)]
        with mock.patch.object(gate, "_baseline", return_value=old), \
                mock.patch.object(gate, "_load_article_splitter", return_value=split):
            self.assertFalse(gate.report_changes(SimpleNamespace(against="test", isolated=True),
                                                edits, new, (), lambda line: None))
        calls = Counter((src, raw) for src, raw, _, _ in CASES)
        calls.update((src, body) for src, raw, body, _ in CASES if raw != body)
        for engine in (old, new):
            self.assertEqual(Counter(c.args for c in engine.compare.call_args_list), calls)
        self.assertEqual(Counter(c.args for c in split.call_args_list),
                         Counter((raw, src) for src, raw, _, _ in CASES))

        src, raw, body, _ = CASES[0]
        self.assertFalse(findings[src, raw])
        self.assertTrue({("errors", "lost", "Тамара"), ("errors", "lost", "83")} <= findings[src, body])
        src, raw, body, _ = CASES[1]
        self.assertTrue({("checks", "added", "Нина"), ("errors", "added", "96")} <= findings[src, raw])
        self.assertFalse(findings[src, body])
        src, raw, body, _ = CASES[2]
        # A full-source alarm must survive even if a human can attribute it to
        # the source afterword. A separate authoritative body is a different input.
        self.assertIn(("errors", "lost", "Тамара"), findings[src, body])
        self.assertFalse(compare(PLAIN, body)["errors"])

    def exercise(self, groups=("h4", "h5", "leap"), *, old=None, new=None,
                 index=True, missing=False, drift=False, loader=None, import_code=None):
        # Authenticated joins are replaced only at the data boundary. Real
        # coverage witnesses, reporting, CLI exit codes and buffering still run.
        cases = [(SECRET + " source " + g, full(g), body_of(g), note_of(g))
                 for g in groups]
        paths, ids, narrow, wide = {}, {}, ({}, []), ({}, [])
        run5, leap = "fixture-five", "fixture-leap"
        for g, (source, raw, _, _) in zip(groups, cases):
            stem = SECRET + g
            run = {"h4": "ordinary", "h5": run5, "leap": leap}[g]
            lane = "arm/sys" if g == "leap" else "sys"
            key = run + "/outputs/" + lane + "/" + stem + ".txt"
            sid = stem if g == "h4" else run + ("/texts/" if g == "leap" else "/sources/") + stem + ".txt"
            paths[g] = key, sid
            if g == "h4":
                ids[stem] = "holdout4"
            for snapshot in ([wide] if g == "leap" else [wide, narrow]):
                snapshot[0][sid] = source
                snapshot[1].append((key, source, raw))

        def archive(_path, *, probes, inventory=None):
            if not probes:
                return narrow
            inventory.joined.update(p for p, _ in paths.values())
            inventory.history.update(inventory.joined)
            inventory.corpus.update(ids)
            if drift:
                # Equal size, wrong identities. A count cannot certify the same pairs.
                class WrongKeys(set):
                    def add(self, key):
                        super().add(key + SECRET)
                inventory.article_compared = WrongKeys()
            if missing:
                inventory.history.add(SECRET + "/outputs/sys/other.txt")
            for g, records in (("h5", inventory.registered_h5), ("leap", inventory.registered_leap)):
                if g in paths:
                    key, sid = paths[g]
                    records[key] = sid
            return wide

        old = observed(old or (lambda s, e: empty()))
        new = observed(new or (lambda s, e: empty()))
        output, err = io.StringIO(), io.StringIO()
        with ExitStack() as ctx:
            ctx.enter_context(mock.patch.object(gate.inputs, "archive", side_effect=archive))
            ctx.enter_context(mock.patch.object(gate.inputs, "corpus_sets", return_value=ids,
                                               side_effect=None if index else ValueError(SECRET)))
            for name, value in (("H4_WITNESS", (1, 1)), ("H5_RUN", run5), ("H5_WITNESS", (1, 1, 1)),
                                ("LEAP_RUN", leap), ("LEAP_WITNESS", (1, 1, 1, 1))):
                ctx.enter_context(mock.patch.object(gate, name, value))
            ctx.enter_context(mock.patch.object(gate, "_baseline", return_value=old))
            ctx.enter_context(mock.patch.object(gate, "load", return_value=new))
            ctx.enter_context(mock.patch.object(gate, "properties", return_value={}))
            if import_code is None:
                ctx.enter_context(mock.patch.object(gate, "_load_article_splitter",
                                                   side_effect=loader or (lambda: by_arguments(cases))))
            else:
                ctx.enter_context(mock.patch.object(gate.inputs, "load", import_code))
            with redirect_stdout(output), redirect_stderr(err):
                status = gate.main(["--isolated", "--against", SECRET])
        log = output.getvalue() + err.getvalue()
        self.assertNotIn(SECRET, log)
        return status, log

    def metrics(self, log, group):
        rows = [s for s in log.splitlines() if "ARTICLE [" + group + "]" in s]
        self.assertEqual(len(rows), 1, log)
        return {k: int(v) for item in rows[0].split() if "=" in item for k, v in [item.split("=", 1)]}

    def test_article_only_changes_gate_with_opposing_flips_and_warning_drift(self):
        def version(candidate):
            def check(_source, answer):
                report = empty()
                if answer == body_of("h4" if candidate else "h5"):
                    report["errors"].append(finding())
                if answer == body_of("leap"):
                    report["checks"] = [finding()] * (1 + int(candidate))
                return report
            return check

        status, log = self.exercise(old=version(False), new=version(True))
        self.assertEqual(status, 1)
        self.assertIn("Изменилось пар: 0.", log)  # RAW: both versions agree on every complete answer.
        for group, want in (("all", (3, 2, 3, 1, 1)), ("h4", (1, 1, 1, 1, 0)),
                            ("h5", (1, 1, 1, 0, 1)), ("leap", (1, 0, 1, 0, 0))):
            row = self.metrics(log, group)
            self.assertEqual(tuple(row[k] for k in ("pairs", "split_notes", "changed", "clean_error",
                                                    "error_clean")), want)

    def test_raw_only_failure_and_article_only_other_field_drift(self):
        def raw_only(_source, answer):
            return {"errors": [finding()], "checks": []} if answer == full("h4") else empty()

        status, log = self.exercise(new=raw_only)
        self.assertEqual(status, 1)
        self.assertIn("Изменилось пар: 1.", log)
        self.assertEqual(self.metrics(log, "all")["changed"], 0)

        def details_only(_source, answer):
            report = empty()
            if answer == body_of("h5"):
                report["extra"] = SECRET
            return report

        status, log = self.exercise(new=details_only)
        self.assertEqual(status, 1)
        self.assertIn("Изменилось пар: 0.", log)
        self.assertEqual(self.metrics(log, "h5")["changed"], 1)
        self.assertEqual(self.exercise()[0], 0)

    def test_incomplete_inventory_index_or_split_cannot_pass_or_leak(self):
        for options in (dict(index=False), dict(missing=True), dict(drift=True), dict(groups=("h4", "h5"))):
            with self.subTest(options=options):
                status, log = self.exercise(**options)
                self.assertEqual(status, 2)
                self.assertIn("ARTICLE available=0", log)
                self.assertNotIn("ARTICLE [", log)
        for loader in (mock.Mock(side_effect=FileNotFoundError(SECRET)),
                       lambda: lambda raw, src: (raw, None)):
            with self.subTest(loader=loader):
                status, log = self.exercise(loader=loader)
                self.assertEqual(status, 2)
                self.assertNotIn("ARTICLE [", log)

    def test_real_isolated_loader_has_no_fallback(self):
        for fake in (mock.Mock(side_effect=FileNotFoundError(SECRET)),
                     mock.Mock(return_value=SimpleNamespace()),
                     mock.Mock(return_value=SimpleNamespace(split_notes=None))):
            status, log = self.exercise(import_code=fake)
            self.assertEqual(status, 2)
            self.assertNotIn("ARTICLE [", log)
            fake.assert_called_once()
            self.assertEqual(fake.call_args.args[1], ROOT / "eval/evallib.py")

    def test_public_cli_compares_explicit_pair_without_any_archive_or_splitter(self):
        src, raw, _, _ = CASES[0]
        old, new = observed(lambda *_: empty()), observed(lambda *_: empty())
        pairs = [("public", "acceptance", "1", src, raw)]
        with ExitStack() as stack:
            forbidden = [stack.enter_context(mock.patch.object(owner, name, side_effect=AssertionError(name)))
                         for owner, name in ((gate.inputs, "archive"), (gate.inputs, "corpus_sets"),
                                             (gate, "_load_article_splitter"))]
            stack.enter_context(mock.patch.object(gate, "public_edits", return_value=({src: "s", raw: "a"},
                                                                                      pairs, set())))
            stack.enter_context(mock.patch.object(gate, "properties", return_value={}))
            stack.enter_context(mock.patch.object(gate, "_baseline", return_value=old))
            stack.enter_context(mock.patch.object(gate, "load", return_value=new))
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(gate.main(["--against", "test"]), 0)
            for probe in forbidden:
                probe.assert_not_called()
        for engine in (old, new):
            engine.compare.assert_called_once_with(src, raw)
