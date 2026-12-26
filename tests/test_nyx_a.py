"""Public synthetic contracts for standalone facts, optionally mirrored in Node."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
JS = ROOT / "site" / "check" / "facts.js"

# Expected relations are independent of either implementation. A replacement
# cannot pass because the engines agree, or because some unrelated error fires.
def cases():
    def add(label, a, b, mode, *clues):
        return (label, a, b, mode, clues)

    yield add("leap-century", "приём 29 февраля 2000 года.", "приём 29.02.2000.", "clean-date")
    for year in (1900, 2100):
        a = "приём 29 февраля %s года." % year
        yield add("invalid-leap-" + str(year), a, a, "not-a-date")
    yield add("date-next-to-fee", "за 17 октября 2037 рублей.", "за семнадцатое октября 2 037 рублей.", "clean-date")
    yield add("date-next-to-fee-unit", "за 17 октября 2037 рублей.", "за 17 октября 2037 евро.",
              "unit", "2037 рублей", "2037 евро")
    yield add("year-remains-separate", "срок 12 ноября 2036 года. сбор 2036 евро.",
              "срок 12 ноября 2035 года. сбор 2036 евро.", "number-change",
              "2035")
    yield add("ordinal-form", "на двадцать шестом этапе в 2033 году сверили план.",
              "на 26-м этапе в 2033 году сверили план.", "clean")
    yield add("ordinal-change", "на двадцать шестом этапе в 2033 году сверили план.",
              "на 27-м этапе в 2033 году сверили план.", "lost-added", "двадцать шестом", "27-м")
    yield add("tail-zero", "сбор 123,450000000000000006 евро.", "сбор 123.4500000000000000060 €.", "clean")
    yield add("tail-digit", "сбор 123,450000000000000006 евро.", "сбор 123.450000000000000007 €.",
              "lost-added", "123,450000000000000006", "123.450000000000000007")
    for symbol, unit in (("$", "долларов"), ("€", "евро")):
        for sign in ("-", "−"):
            minus = "остаток %s%s37,45." % (symbol, sign)
            for a, b in ((minus, "остаток −37,45 %s." % unit), ("остаток −37,45 %s." % unit, minus)):
                yield add("signed-spelling-%s%s" % (symbol, sign), a, b, "clean")
            yield add("signed-to-positive-%s%s" % (symbol, sign), minus, "остаток %s37,45." % symbol,
                      "lost-added", "%s%s37,45" % (symbol, sign), "%s37,45" % symbol)
    yield add("suffix-range-not-a-debt", "тариф 47₽-53₽.", "тариф 47–53 рубля.", "clean")
    yield add("bare-yen-is-ambiguous", "пошлина ¥64.", "пошлина 64 юаня.", "review", "unit", "валюта")
    # Cancel the retained dollars by multiplicity, not by position. The
    # remaining yen symbol still cannot identify either concrete currency.
    for unit in ("иены", "юаня"):
        yield add("residual-yen-" + unit, "взнос 64 доллара. пошлина ¥64.",
                  "пошлина 64 %s. взнос 64 USD." % unit, "review", "unit", "валюта")
    a = "взнос 47 ₽. взнос 47 $. взнос 47 €."
    yield add("recurring-amount", a, "взнос 47 ₽. взнос 47 $. взнос 47 $.", "unit", "47 €", "47 $")
    yield add("reorder-amounts", a, "взнос 47 €. взнос 47 ₽. взнос 47 $.", "clean")
    yield add("same-currency-set", "взнос 47 €. взнос 47 €. взнос 47 $.",
              "взнос 47 €. взнос 47 $. взнос 47 $.", "unit", "47 €", "47 $")
    yield add("weight-not-years", "указано 2000 граммов.", "указано 2000 лет.",
              "unit", "2000 граммов", "2000 лет")
    yield add("existing-year-abbreviation", "в 2000 г. завершили учёт.", "в 2000 году завершили учёт.", "clean")
    yield add("quote-outer-marks", "ответ: «рейс согласован».", 'ответ: "рейс согласован".', "clean-quote")
    yield add("quote-pause", "ответ: «печатать, нельзя ждать».", "ответ: «печатать нельзя, ждать».",
              "review", "punctuation", "цитата")
    yield add("quote-verb", "ответ: «доставку подтвердили».", "ответ: «доставку отменили».",
              "quote-lost", "подтвердили")


def evaluate(api, a, b):
    report = api["compare"](a, b)
    return [report, api["receipt"](report), api["receipt_hint"](report)]


class NyxATest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = runpy.run_path(str(PY))

    def verify(self, row, mode, clues):
        r, line, hint = row
        errors, checks = r["errors"], r["checks"]
        if mode.startswith("clean") or mode == "not-a-date":
            self.assertEqual((errors, checks, r["service"]), ([], [], []))
            if mode == "clean-date":
                self.assertEqual(r["counts"]["date"], 1)
                self.assertEqual(r["counts"]["number"], 1)
            elif mode == "not-a-date":
                self.assertEqual(r["counts"]["date"], 0)
            elif mode == "clean-quote":
                self.assertEqual(r["counts"]["quote"], 1)
            self.assertTrue(line)
            self.assertIn(line, hint)
            self.assertNotIn("на месте", line.lower())
        elif mode == "unit":
            self.assertTrue(any(e["kind"] == "unit" and e["what"] == "единица"
                                and all(part in e["detail"] for part in clues) for e in errors), errors)
        elif mode == "lost-added":
            for kind, clue in zip(("lost", "added"), clues):
                self.assertTrue(any(e["kind"] == kind and e["what"] == "число" and clue in e["detail"]
                                    for e in errors), errors)
        elif mode == "number-change":
            self.assertTrue(any(e["kind"] == "added" and e["what"] == "число" and clues[0] in e["detail"]
                                for e in errors), errors)
            self.assertTrue(any(e["kind"] == "fewer" for e in checks) or
                            any(e["kind"] == "lost" for e in errors), (errors, checks))
        elif mode == "review":
            self.assertFalse(errors, errors)
            self.assertEqual([(c["kind"], c["what"]) for c in checks], [clues])
            self.assertRegex(line.lower(), r"проверить вручную\s*[—–-]\s*%d\b" % len(checks))
            self.assertNotIn(line, hint)
        elif mode == "quote-lost":
            self.assertTrue(any(e["kind"] == "lost" and e["what"] == "цитата" and clues[0] in e["detail"]
                                for e in errors), errors)
        else:
            self.fail("unknown expectation: " + mode)
        if any(e["kind"] != "lost" for e in errors):
            self.assertEqual(line, "")
        if checks or not line:
            self.assertNotIn("Сверка скриптом:", hint)

    def test_standalone(self):
        for label, a, b, mode, clues in cases():
            with self.subTest(case=label, before=a, after=b):
                self.verify(evaluate(self.api, a, b), mode, clues)

    def test_javascript_contract_and_parity(self):
        node = shutil.which("node")
        if not node:
            if os.environ.get("REQUIRE_NODE") == "1":
                self.fail("Node required but unavailable")
            self.skipTest("Node unavailable; Python is tested separately")
        rows = list(cases())
        runner = (
            'const f=require(process.argv[1]);'
            'const rows=JSON.parse(require("fs").readFileSync(0,"utf8"));'
            'process.stdout.write(JSON.stringify(rows.map(([a,b])=>{'
            'const r=f.compare(a,b);return [r,f.receipt(r),f.receipt_hint(r)];})));'
        )
        run = subprocess.run([node, "-e", runner, str(JS)], cwd=str(ROOT),
                             input=json.dumps([[a, b] for _, a, b, _, _ in rows]).encode("ascii"),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr.decode("utf-8", "replace"))
        actual = json.loads(run.stdout)
        self.assertEqual(len(rows), len(actual))
        for (label, a, b, mode, clues), js in zip(rows, actual):
            with self.subTest(case=label, before=a, after=b):
                self.verify(js, mode, clues)
                self.assertEqual(js, evaluate(self.api, a, b))


if __name__ == "__main__":
    unittest.main()
