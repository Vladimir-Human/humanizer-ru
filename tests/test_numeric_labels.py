"""RC5 public stage/step facts. No installation, network, generated fixtures or skips."""
import json
from pathlib import Path
import re
import runpy
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
FORMATTERS = ("render", "receipt", "receipt_hint")
FOUR = "На этапе 4 взяли 9 проб"
SEVEN = "на этапе 7 взяли 11 проб"


def pairs():
    # (name, source, revision, independent oracle, source number count on either side)
    yield "stage-word", "Этап IX завершён.", "Девятый этап завершён.", "clean", 1
    yield "step-word", "Шаг XIV завершён.", "Четырнадцатый шаг завершён.", "clean", 1
    yield "subtractive", "Проверили шаг XLIX вчера.", "Проверили шаг 49 вчера.", "clean", 1
    yield "stage-change", "Этап IX завершён.", "Десятый этап завершён.", "9to10", 1
    yield "step-change", "Шаг XIV завершён.", "Шаг XVI завершён.", "14to16", 1
    caption = "### Этап IX. Подготовка\n\n"
    header = "### Подготовка\n\n"
    yield "optional-caption", caption + "Отобрали 17 проб.", header + "Отобрали 17 проб.", "clean", 1
    yield "body-only-change", caption + "Отобрали 17 проб.", header + "Отобрали 19 проб.", "17to19", 1
    yield ("caption-change", "### Этап IX. Подготовка", "### Этап X. Подготовка",
           "9to10", 0)
    yield ("fact-in-title", "### Этап IX: отобрали 17 проб.",
           "### Этап IX: отобрали 19 проб.", "17to19", 1)
    blocks = ["### Этап 4\n\nВзяли 9 проб.", "### Этап 7\n\nВзяли 11 проб."]
    yield "move-blocks", "\n\n".join(blocks), "\n\n".join(reversed(blocks)), "clean", 2
    # Standalone Roman-looking strings do not become numbers even on identity comparisons.
    for name, line in [
        ("adjacent-initials", "Доклад об этапе V. I. Орлова приняли без правок."),
        ("fenced-literal", "Печатная форма:\n```text\nЭтап XIV завершён.\n```"),
        ("noncanonical", "На этапе IIX завершили отбор."),
        ("repeats", "На этапе IIII завершили отбор."),
        ("lower-case", "На этапе ix завершили отбор."),
        ("mixed-case", "На этапе Xi завершили отбор."),
        ("compound-code", "Этап IX-Q принят."),
        ("dotted-code", "В справке указан этап IX.Q для архивной линии."),
        ("embedded-code", "В справке указан этап AIXB для архивной линии."),
        ("non-label-heading", "### IX. Материалы\n\nМетки сняты.")]:
        yield name, line, line, "clean", 0
    yield "model-name", "Отложили модуль XIV.", "Отложили модуль XVI.", "names", 0

    yield ("label-and-real-name", "Шаг XIV завершён. Отложили модуль XIV.",
           "Четырнадцатый шаг завершён. Отложили модуль XVI.", "names", 1)

    original = FOUR + ", " + SEVEN + "."
    swap = "На этапе 4 взяли 11 проб, на этапе 7 взяли 9 проб."
    yield "host-exchange", original, swap, "relation", 4
    left = FOUR + "; " + SEVEN + "."
    right = SEVEN.capitalize() + "; " + FOUR.lower() + "."
    yield "move-clauses", left, right, "clean", 4
    yield ("exchange-and-move", left, "На этапе 7 взяли 9 проб; на этапе 4 взяли 11 проб.",
           "relation", 4)
    yield ("mixed-equivalent", "На этапе IV взяли 9 проб, на этапе VII взяли 11 проб.",
           "На седьмом этапе взяли 11 проб, на четвёртом этапе взяли 9 проб.", "clean", 4)
    yield ("mixed-exchange", "На этапе IV взяли 9 проб, на этапе VII взяли 11 проб.",
           "На седьмом этапе взяли 9 проб, на четвёртом этапе взяли 11 проб.", "relation", 4)
    yield ("equal-amounts", left.replace("11", "9"), right.replace("11", "9"), "clean", 4)
    yield ("repeated-stage", left.replace("этапе 7", "этапе 4"),
           right.replace("этапе 7", "этапе 4"), "clean", 4)
    total = "Всего взяли 20 проб."
    yield "stable-total", original + " " + total, total + " " + right, "clean", 5
    yield ("ambiguous-group", "На этапе 4 или 7 взяли 9 и 11 проб.",
           "На этапе 7 или 4 взяли 9 и 11 проб.", "clean", 4)
    yield ("no-implicit-link", "На этапе 4 взяли 9 проб. Затем отдельно сверили 11 проб.",
           "Отдельно сверили 11 проб. На этапе 4 взяли 9 проб.", "clean", 3)


def directions():
    for name, a, b, mode, count in pairs():
        yield name + "/forward", a, b, mode, count
        if a != b:
            yield name + "/reverse", b, a, mode, count


def token(text, pattern):
    return re.search(r"(?<!\w)(?:" + pattern + r")(?!\w)", text, re.I) is not None


class TestNumericLabels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(directions())
        api = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))
        cls.py = []
        for _, a, b, _, _ in cls.rows:
            result = api["compare"](a, b)
            cls.py.append({"result": result, **{k: api[k](result) for k in FORMATTERS}})
        # Node loads the actual browser engine. Batch I/O once, explicitly UTF-8.
        js = """
const fs = require('fs'), api = require(process.argv[1]);
const pairs = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(pairs.map(([a,b]) => {
  const result = api.compare(a,b);
  return {result, render:api.render(result), receipt:api.receipt(result),
          receipt_hint:api.receipt_hint(result)};
})));
"""
        reply = subprocess.run(
            ["node", "-e", js, str(ROOT / "site/check/facts.js")],
            input=json.dumps([(a, b) for _, a, b, _, _ in cls.rows]).encode("ascii"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=90)
        cls.js = json.loads(reply.stdout)

    def test_complete_parity(self):
        self.assertEqual(len(self.rows), len(self.js))
        for row, py, js in zip(self.rows, self.py, self.js):
            with self.subTest(case=row[0]):
                self.assertEqual(py, js)

    def check_reports(self, reports):
        self.assertEqual(len(self.rows), len(reports))
        for (case, a, b, mode, count), out in zip(self.rows, reports):
            with self.subTest(case=case):
                r = out["result"]
                errors, checks = r["errors"], r["checks"]
                self.assertEqual([], r["service"])
                if count is not None:
                    self.assertEqual(count, r["counts"]["number"], r)
                if case.split("/")[0] in {"stage-word", "step-word", "subtractive", "fact-in-title"}:
                    self.assertEqual(0, r["counts"]["name"], r)
                if mode == "clean":
                    self.assertEqual(([], []), (errors, checks))
                elif mode == "names":
                    # Check ownership of each reading, not just the two spellings.
                    old, new = [re.search(r"модуль (XIV|XVI)", s).group(1) for s in (a, b)]
                    self.assertCountEqual([("lost", "имя или название", old),
                                           ("added", "имя или название", new)],
                                          [(e["kind"], e["what"], e["detail"]) for e in errors + checks])
                elif mode == "17to19":
                    # Only the data changed; no lost/added title, spurious name, or review note.
                    self.assertEqual([], checks)
                    self.assertCountEqual([("число", "17"), ("число", "19")],
                                          [(e["what"], e["detail"]) for e in errors])
                elif mode in ("9to10", "14to16"):
                    # Spelling may be preserved, or a diagnostic may use canonical Arabic values.
                    self.assertFalse(any(e["what"] == "имя или название" for e in errors + checks))
                    ds = " ".join(e["detail"] for e in errors + checks
                                  if re.search("числ|этап|шаг|номер", e["what"], re.I))
                    pats = ((r"9|IX|девят\w*", r"10|X|десят\w*") if mode == "9to10" else
                            (r"14|XIV|четырнадцат\w*", r"16|XVI|шестнадцат\w*"))
                    for pat in pats:
                        self.assertTrue(token(ds, pat), (pat, r))
                elif mode == "relation":
                    # A generic change count, two name findings or an unrelated warning
                    # cannot pass. An actionable manual-check row is acceptable.
                    self.assertFalse(any(e["what"] == "имя или название" for e in errors + checks), r)
                    ds = [e["what"] + ": " + e["detail"] for e in errors + checks
                          if e["what"] != "имя или название"]
                    self.assertTrue(any(token(d, r"9|11") and
                                        token(d, r"4|7|IV|VII|четв[её]рт\w*|седьм\w*") and
                                        re.search(r"этап|привяз|связ", d, re.I)
                                        for d in ds), r)
                else:
                    self.fail("Undefined oracle " + mode)

    def test_python_semantics(self):
        self.check_reports(self.py)

    def test_javascript_semantics(self):
        self.check_reports(self.js)


if __name__ == "__main__":
    unittest.main()
