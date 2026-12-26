#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Compare the complete Python and site reports, including both receipt strings.
# SCOPE: Public acceptance IDs and every call from test_scripts.py. Only --isolated adds
#        every saved corpus and probe answer, plus all "---" saved notes comparisons; no details leave that process.
# DEPENDS: check_inputs.py; node on PATH; facts_adapter.js; check_facts.py; site/check/facts.js.
# LINKS: M-SITE-FACTS; V-M-SITE-FACTS; R-SITE-FACTS; R-RECEIPT; R-HOLDOUT.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# test_pairs: collect inputs only from a complete, successful run of tests/test_scripts.py.
# eval_pairs: explicit archive accessor, including probes; never called by the public CLI.
# python_report / node_reports: ordered result, render, receipt and receipt_hint comparisons.
# first_diff: the path and both values of the first place where two JSON values differ.
# main: CLI [--isolated] [--show K]; 0 equal, 1 differences, 2 missing inputs or tool failure.
# END_MODULE_MAP
"""Сверить отчёты, квитанции и подсказки Python и JavaScript на открытых примерах."""
from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "eval"
CLI = ROOT / "scripts" / "facts_adapter.js"
sys.path.insert(0, str(ROOT / "scripts"))
import check_inputs as inputs  # noqa: E402
sys.path.pop(0)

is_holdout5 = inputs.is_holdout5


# START_BLOCK_INPUTS
def test_pairs() -> list:
    ts = inputs.load("_public_script_tests", ROOT / "tests/test_scripts.py")
    seen, real = [], ts.cf.compare

    def rec(before, after):
        seen.append(("test:%d" % (len(seen) + 1), before, after))
        return real(before, after)

    ts.cf.compare = rec
    try:
        suite = unittest.defaultTestLoader.loadTestsFromModule(ts)
        expected = suite.countTestCases()
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    finally:
        ts.cf.compare = real
    if (not expected or result.testsRun != expected or not result.wasSuccessful()
            or result.skipped or result.expectedFailures):
        raise inputs.VerificationError("Не все тесты источника пар прошли. Проверьте test_scripts.py.")
    return inputs.checked_pairs(seen)


def eval_pairs() -> list:
    return inputs.archive(EVAL, probes=True)[1]


ARCHIVE_NOTES_MINIMUM = 301
SPLIT_JS = """
const {splitNotes} = require(process.argv[1]);
const cases = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(cases.map(([a, s]) => splitNotes(a, s))));
"""


def archive_notes(saved):
    # The same saved-answer scope and delimiter criterion as the original site test.
    cases = [(after, before) for _, before, after in saved if "---" in after]
    if len(cases) < ARCHIVE_NOTES_MINIMUM:
        raise inputs.VerificationError("Недостаточно сохранённых ответов для проверки примечаний.")
    node = shutil.which("node")
    if not node:
        raise inputs.VerificationError("Для сверки примечаний нужен Node.js.")
    proc = subprocess.run([node, "-e", SPLIT_JS, str(ROOT / "site/sverka/notes.js")],
                          input=json.dumps(cases, ensure_ascii=False).encode("utf-8"), capture_output=True)
    if proc.returncode:
        raise inputs.VerificationError("Не удалось получить результаты сверки примечаний.")
    got = inputs.parse_json(proc.stdout)
    if not isinstance(got, list):
        raise inputs.VerificationError("Неверный формат результата сверки примечаний.")
    sys.path.insert(0, str(ROOT / "eval"))
    try:
        lib = inputs.load("_isolated_notes_reference", ROOT / "eval/evallib.py")
        want = [list(lib.split_notes(after, before)) for after, before in cases]
    finally:
        sys.path.pop(0)
    # No truncation by zip: both missing and additional results count as discrepancies.
    bad = abs(len(want) - len(got)) + sum(w != g for w, g in zip(want, got))
    return len(cases), bad
# END_BLOCK_INPUTS


# START_BLOCK_PARITY
def python_report(cf, before, after):
    result = cf.compare(before, after)
    texts = {"render": cf.render(result), "receipt": cf.receipt(result), "receipt_hint": cf.receipt_hint(result)}
    if not isinstance(result, dict) or not all(isinstance(s, str) for s in texts.values()):
        raise inputs.VerificationError("Неверный формат отчёта Python.")
    return {"result": result, **texts}


def node_reports(pairs):
    node = shutil.which("node")
    if not node or not CLI.is_file():
        raise inputs.VerificationError("Для сверки нужны Node.js и тестовый адаптер.")
    data = json.dumps([[b, a] for _, b, a in pairs], ensure_ascii=False)
    proc = subprocess.run([node, str(CLI)], input=data.encode("utf-8"), capture_output=True)
    if proc.returncode:
        raise inputs.VerificationError("Не удалось получить отчёты JavaScript.")
    try:
        reports = inputs.parse_json(proc.stdout)
    except ValueError as exc:
        raise inputs.VerificationError("Ответ JavaScript не удалось прочитать как JSON.") from exc
    if not isinstance(reports, list):
        raise inputs.VerificationError("Вместо массива отчётов JavaScript вернул другой результат.")
    return reports


def first_diff(a, b, path="$"):
    # JSON has one numeric type. In particular, true is not 1, but 0.0 and 0 agree.
    if type(a) is not type(b) and not (type(a) in (int, float) and type(b) in (int, float)):
        return path, a, b
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s.%s" % (path, k), a.get(k, "<нет>"), b.get(k, "<нет>")
            d = first_diff(a[k], b[k], "%s.%s" % (path, k))
            if d:
                return d
        return None
    if isinstance(a, list):
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, "%s[%d]" % (path, i))
            if d:
                return d
        return None if len(a) == len(b) else ("%s.length" % path, len(a), len(b))
    return None if a == b else (path, a, b)
# END_BLOCK_PARITY


def _verify(args, emit):
    if args.show < 0 or args.every < 1 or (args.isolated and args.every != 1):
        raise inputs.VerificationError("Проверьте значения --show и --every.")
    public, _ = inputs.public_cases(ROOT)
    tests = test_pairs()
    saved = eval_pairs() if args.isolated else []
    if not public or not tests or (args.isolated and not saved):
        raise inputs.VerificationError("Отсутствует обязательный набор пар.")
    if not args.isolated and any(inputs.protected_label(key) for key, _, _ in tests):
        raise inputs.VerificationError("В открытых тестах обнаружен закрытый пример.")
    # Public and unittest cases retain their strict nonempty policy. The archive loader
    # has already verified its exact scoped empty-path set: preserve those IDs on merge.
    saved_empty = {key for key, _, after in saved if isinstance(after, str) and not after.strip()}
    pairs = inputs.checked_pairs(public + tests + saved, empty_after_ids=saved_empty)
    cf = inputs.load("check_facts", ROOT / "skills/humanizer-ru/scripts/check_facts.py")
    got = node_reports(pairs)
    if len(got) != len(pairs):
        emit("Пар: %d. Ответов JavaScript: %d. Число ответов не совпало." % (len(pairs), len(got)))
        return 1
    differences = 0
    for (key, before, after), actual in zip(pairs, got):
        diff = first_diff(python_report(cf, before, after), actual)
        if diff:
            differences += 1
            if not args.isolated and differences <= args.show:
                path, want, found = diff
                emit("- %s: %s\n    Python: %s\n    JS:     %s" % (
                    key, path, json.dumps(want, ensure_ascii=False)[:300], json.dumps(found, ensure_ascii=False)[:300]))
    emit("Пар: %d (приёмочных %d, из тестов %d, из архива %d). Разных исходников: %d. Расхождений: %d."
         % (len(pairs), len(public), len(tests), len(saved), len({b for _, b, _ in pairs}), differences))
    if args.isolated:
        notes_total, notes_bad = archive_notes(saved)
        emit("Разделение примечаний: %d. Расхождений: %d." % (notes_total, notes_bad))
        differences += notes_bad
    return int(bool(differences))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("--every", type=int, default=1, metavar="N",
                    help="для совместимости: проверяем все открытые пары; с --isolated укажите 1")
    ap.add_argument("--show", type=int, default=5, metavar="N", help="сколько открытых расхождений показать")
    return inputs.command(ap, argv, _verify)


if __name__ == "__main__":
    sys.exit(main())
