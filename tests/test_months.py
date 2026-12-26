#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Unit and mutation tests for scripts/check_months.py and the independent month oracle
#          tests/data/months.json (S6/T4). Proves that missing forms, extra forms, wrong month
#          numbers, duplicates, and identical synchronized mutations in both Python and JS are caught.
# SCOPE: offline unittest using tempfile.TemporaryDirectory() for mutated copies; Node check when available.
# DEPENDS: Python 3.8+ stdlib; scripts/check_months.py; tests/data/months.json; check_facts.py; facts.js.
# LINKS: M-CHECK-FACTS; M-SITE-FACTS; V-M-CHECK-FACTS; V-M-SITE-FACTS.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# MonthsOracleTest: verify real Python and JS month tables and end-to-end extraction against oracle.
# MonthsMutationTest: verify missing, extra, mismatch, duplicate, and synchronized Py+JS mutations fail.
# MonthsCliTest: verify CLI exit codes 0, 1, 2 and JSON output.
# END_MODULE_MAP
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ORACLE_PATH = ROOT / "tests" / "data" / "months.json"
PY_PATH = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
JS_PATH = ROOT / "site" / "check" / "facts.js"
NODE = shutil.which("node")

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import check_months as cm  # noqa: E402


def _load_check_facts():
    spec = importlib.util.spec_from_file_location("_test_months_cf", PY_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_test_months_cf"] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        sys.modules.pop("_test_months_cf", None)
    return mod


def _replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise AssertionError("Expected 1 occurrence of %r, found %d" % (old, text.count(old)))
    return text.replace(old, new, 1)


class MonthsOracleTest(unittest.TestCase):
    def test_real_python_and_js_match_oracle(self):
        report = cm.check_all(ORACLE_PATH, PY_PATH, JS_PATH)
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["python"]["ok"], report["python"])
        self.assertTrue(report["js"]["ok"], report["js"])
        self.assertEqual(report["oracle_counts"], {"standalone": 69, "named_date": 36, "stems": 14})

    def test_oracle_covers_all_twelve_months(self):
        oracle = cm.load_oracle(ORACLE_PATH)
        for sec in cm.SECTIONS:
            self.assertEqual(set(oracle[sec].values()), set(range(1, 13)), sec)

    def test_end_to_end_extraction_matches_oracle_python_and_js(self):
        oracle = cm.load_oracle(ORACLE_PATH)
        cf = _load_check_facts()

        # Verify every standalone form extracts the exact month number in Python.
        for form, num in oracle["standalone"].items():
            facts = cf.extract("Отчёт за %s готов." % form)
            months = [f.value for f in facts.of("month")]
            self.assertEqual(months, [str(num)], "standalone form %r" % form)

        # Verify every named_date form extracts the exact DD.MM date in Python.
        for form, num in oracle["named_date"].items():
            facts = cf.extract("Встреча 5 %s запланирована." % form)
            dates = [f.value for f in facts.of("date")]
            self.assertEqual(dates, ["05.%02d" % num], "named_date form %r" % form)

        if not NODE:
            if os.environ.get("REQUIRE_NODE") == "1":
                self.fail("node is missing while REQUIRE_NODE=1")
            return

        # Verify behavioral parity with site/check/facts.js for every oracle form.
        by_num_standalone = {}
        for form, num in sorted(oracle["standalone"].items()):
            by_num_standalone.setdefault(num, form)
        by_num_named = {}
        for form, num in sorted(oracle["named_date"].items()):
            by_num_named.setdefault(num, form)

        pairs = []
        for form, num in sorted(oracle["standalone"].items()):
            same_month_form = by_num_standalone[num]
            other_month_form = by_num_standalone[1 if num != 1 else 2]
            pairs.append(("Отчёт за %s готов." % form, "Отчёт за %s готов." % same_month_form, True))
            pairs.append(("Отчёт за %s готов." % form, "Отчёт за %s готов." % other_month_form, False))
        for form, num in sorted(oracle["named_date"].items()):
            same_month_form = by_num_named[num]
            other_month_form = by_num_named[1 if num != 1 else 2]
            pairs.append(("Встреча 5 %s." % form, "Встреча 5 %s." % same_month_form, True))
            pairs.append(("Встреча 5 %s." % form, "Встреча 5 %s." % other_month_form, False))

        js_code = (
            'const Facts = require(process.argv[1]);'
            'const pairs = JSON.parse(require("node:fs").readFileSync(0, "utf8"));'
            'const out = pairs.map(([b, a]) => Facts.compare(b, a).errors.length === 0);'
            'process.stdout.write(JSON.stringify(out));'
        )
        res = subprocess.run(
            [NODE, "-e", js_code, str(JS_PATH)],
            input=json.dumps([[b, a] for b, a, _ in pairs], ensure_ascii=False),
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        self.assertEqual(len(got), len(pairs))
        for (before, after, expect_clean), js_clean in zip(pairs, got):
            py_clean = len(cf.compare(before, after)["errors"]) == 0
            self.assertEqual(py_clean, expect_clean, (before, after))
            self.assertEqual(js_clean, expect_clean, (before, after))


class MonthsMutationTest(unittest.TestCase):
    def setUp(self):
        self.py_src = PY_PATH.read_text(encoding="utf-8")
        self.js_src = JS_PATH.read_text(encoding="utf-8")

    def _run_mutated(self, py_src: str, js_src: str):
        with tempfile.TemporaryDirectory() as td:
            py_tmp = Path(td) / "check_facts.py"
            js_tmp = Path(td) / "facts.js"
            py_tmp.write_text(py_src, encoding="utf-8", newline="\n")
            js_tmp.write_text(js_src, encoding="utf-8", newline="\n")
            return cm.check_all(ORACLE_PATH, py_tmp, js_tmp)

    def test_missing_form_in_python_only_detected(self):
        py_mut = _replace_once(self.py_src, "(?:ь|я|ю|ем|ём|е)", "(?:ь|я|ю|ем|е)")
        rep = self._run_mutated(py_mut, self.js_src)
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["python"]["ok"])
        self.assertTrue(rep["js"]["ok"])
        self.assertIn("январём", rep["python"]["sections"]["standalone"]["missing"])
        self.assertEqual(len(rep["python"]["sections"]["standalone"]["missing"]), 9)

    def test_missing_form_in_js_only_detected(self):
        js_mut = _replace_once(self.js_src, "января|февраля|марта", "января|марта")
        rep = self._run_mutated(self.py_src, js_mut)
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["python"]["ok"])
        self.assertFalse(rep["js"]["ok"])
        self.assertEqual(rep["js"]["sections"]["named_date"]["missing"], ["февраля"])

    def test_extra_form_in_python_only_detected(self):
        py_mut = _replace_once(self.py_src, "(март|август)(?:а|у|ом|е)?", "(март|август)(?:а|у|ом|е|ах)?")
        rep = self._run_mutated(py_mut, self.js_src)
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["python"]["ok"])
        self.assertTrue(rep["js"]["ok"])
        self.assertEqual(rep["python"]["sections"]["standalone"]["extra"], ["августах", "мартах"])

    def test_extra_form_in_js_only_detected(self):
        js_mut = _replace_once(self.js_src, "ноябрь|декабрь", "ноябрь|декабрь|мартом")
        rep = self._run_mutated(self.py_src, js_mut)
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["python"]["ok"])
        self.assertFalse(rep["js"]["ok"])
        self.assertEqual(rep["js"]["sections"]["named_date"]["extra"], ["мартом"])

    def test_synchronized_missing_mutation_in_both_engines_detected(self):
        py_mut = _replace_once(self.py_src, "(?:й|я|ю|ем|е)", "(?:й|я|ю|е)")
        js_mut = _replace_once(self.js_src, "(?:й|я|ю|ем|е)", "(?:й|я|ю|е)")
        rep = self._run_mutated(py_mut, js_mut)
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["python"]["ok"])
        self.assertFalse(rep["js"]["ok"])
        self.assertEqual(rep["python"]["sections"]["standalone"]["missing"], ["маем"])
        self.assertEqual(rep["js"]["sections"]["standalone"]["missing"], ["маем"])

    def test_synchronized_extra_mutation_in_both_engines_detected(self):
        py_mut = _replace_once(self.py_src, "ноябрь|декабрь", "ноябрь|декабрь|августом")
        js_mut = _replace_once(self.js_src, "ноябрь|декабрь", "ноябрь|декабрь|августом")
        rep = self._run_mutated(py_mut, js_mut)
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["python"]["ok"])
        self.assertFalse(rep["js"]["ok"])
        self.assertEqual(rep["python"]["sections"]["named_date"]["extra"], ["августом"])
        self.assertEqual(rep["js"]["sections"]["named_date"]["extra"], ["августом"])

    def test_synchronized_value_swap_in_both_engines_detected(self):
        py_mut = _replace_once(self.py_src, '"июн": 6, "июл": 7', '"июн": 7, "июл": 6')
        js_mut = _replace_once(self.js_src, '"июн": 6, "июл": 7', '"июн": 7, "июл": 6')
        rep = self._run_mutated(py_mut, js_mut)
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["python"]["ok"])
        self.assertFalse(rep["js"]["ok"])
        py_bad = {m["form"]: (m["expected"], m["actual"]) for m in rep["python"]["sections"]["standalone"]["mismatch"]}
        js_bad = {m["form"]: (m["expected"], m["actual"]) for m in rep["js"]["sections"]["standalone"]["mismatch"]}
        self.assertEqual(py_bad, js_bad)
        self.assertEqual(py_bad["июнь"], (6, 7))
        self.assertEqual(py_bad["июль"], (7, 6))
        self.assertEqual(len(py_bad), 12)

    def test_synchronized_stem_mutation_in_both_engines_detected(self):
        py_mut = _replace_once(self.py_src, 'MONTH_STEM["май"] = MONTH_STEM["мае"] = 5', 'MONTH_STEM["май"] = 5')
        js_mut = _replace_once(self.js_src, 'MONTH_STEM["мае"] = 5;', '')
        rep = self._run_mutated(py_mut, js_mut)
        self.assertFalse(rep["ok"])
        self.assertEqual(rep["python"]["sections"]["stems"]["missing"], ["мае"])
        self.assertEqual(rep["js"]["sections"]["stems"]["missing"], ["мае"])
        self.assertEqual(
            rep["python"]["sections"]["named_date"]["mismatch"],
            [{"form": "мае", "expected": 5, "actual": 0}],
        )
        self.assertEqual(
            rep["js"]["sections"]["named_date"]["mismatch"],
            [{"form": "мае", "expected": 5, "actual": 0}],
        )

    def test_duplicate_entry_in_months_detected(self):
        py_mut = _replace_once(self.py_src, "ноябрь|декабрь", "ноябрь|декабрь|декабрь")
        rep = self._run_mutated(py_mut, self.js_src)
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["python"]["ok"])
        self.assertTrue(any("Дубликат" in e for e in rep["python"]["parse_errors"]))


class MonthsCliTest(unittest.TestCase):
    def test_cli_clean_and_json(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cm.main(["--json"])
        self.assertEqual(rc, 0)
        data = json.loads(buf.getvalue())
        self.assertTrue(data["ok"])
        self.assertEqual(data["oracle_counts"]["standalone"], 69)

    def test_cli_exit_1_on_mismatch(self):
        py_src = PY_PATH.read_text(encoding="utf-8")
        py_mut = _replace_once(py_src, '"апрел": 4', '"апрел": 5')
        with tempfile.TemporaryDirectory() as td:
            py_tmp = Path(td) / "check_facts.py"
            py_tmp.write_text(py_mut, encoding="utf-8", newline="\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cm.main(["--python", str(py_tmp)])
            self.assertEqual(rc, 1)
            self.assertIn("неверный номер", buf.getvalue())

    def test_cli_exit_2_on_missing_file_or_bad_oracle(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "no_such_file.json"
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cm.main(["--oracle", str(missing)])
            self.assertEqual(rc, 2)

            bad = Path(td) / "bad.json"
            bad.write_text('{"standalone": {"май": 99}}', encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = cm.main(["--oracle", str(bad)])
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
