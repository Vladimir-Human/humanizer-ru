"""Public regressions for stage ordinals, alternatives, and removable step captions."""
import json
from pathlib import Path
import re
import runpy
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
FORMATS = ("render", "receipt", "receipt_hint")


def cases():
    # Each row runs in both directions. Empty evidence means zero findings;
    # other rows require specified witnesses in hard errors of the right kind.
    # The optional count pins a domain boundary even on identical input.
    tens = ((40, "сороковом"), (50, "пятидесятом"), (60, "шестидесятом"),
            (70, "семидесятом"), (80, "восьмидесятом"), (90, "девяностом"))
    for n, word in tens:
        base = "На {} этапе взяли 40 кг 17 мая."
        yield ("terminal-" + str(n), base.format(word), base.format(f"{n}-м"), (), None)
        yield ("renumber-" + str(n), base.format(word), base.format(f"{n+1}-м"),
               (("число", word), ("число", rf"(?<!\d){n+1}-м")), None)
    for name, a, b in (
        ("case", "После пятидесятого шага.", "После 50-го шага."),
        ("compound", "На сорок первом этапе.", "На 41-м этапе."),
        ("hundred-prefix", "На сто сорок первом этапе.", "На 141-м этапе."),
        ("old-exact-tens-prefix", "На сто двадцатом этапе.", "На 120-м этапе."),
        ("prefix-new-terminal", "На двести пятидесятом этапе.", "На 250-м этапе."),
        ("choice-spelling", "На втором либо четвёртом этапе.", "На втором или четвёртом этапе."),
        ("choice-notation", "На втором либо четвёртом этапе.", "На этапе 2 либо 4."),
        ("compound-shared", "На сорок втором либо сорок четвёртом этапе.",
         "На этапе 42 или 44."),
        ("choice-order", "На втором либо четвёртом этапе.", "На четвёртом либо втором этапе."),
        ("step-caption", "Шаг 4: повернуть колбу.", "Четвёртый шаг: повернуть колбу."),
        ("drop-marker", "Шаг 4: повернуть колбу.", "Повернуть колбу."),
        ("drop-list", "1. Повернуть колбу.\n2. Взять 4 г.", "- Повернуть колбу.\n- Взять 4 г."),
    ):
        yield name, a, b, (), None
    for name, a, b, witnesses in (
        ("drop-left", "На втором либо четвёртом этапе.", "На четвёртом этапе.", (("число", "втор"),)),
        ("drop-right", "На втором либо четвёртом этапе.", "На втором этапе.", (("число", "четв[её]рт"),)),
        ("choice-unit", "На этапе 2 либо 4 кг.", "На этапе 2 либо 5 кг.",
         (("число", "4 кг"), ("число", "5 кг"))),
        ("same-caption-renumber", "Шаг 4: повернуть колбу.", "Шаг 5: повернуть колбу.",
         (("label", "4"), ("label", "5"))),
        ("mixed-caption-renumber", "Шаг 4: повернуть колбу.", "Пятый шаг: повернуть колбу.",
         (("label", "пят|5"),)),
        ("different-noun", "Шаг 4: повернуть колбу.", "Четвёртый этап: повернуть колбу.",
         (("label", "четв[её]рт|4"),)),
        ("no-remote-credit", "Шаг 4: повернуть колбу. Затем отдохнуть.",
         "Повернуть колбу. Затем повторить четвёртый шаг.", (("число", "четв[её]ртый шаг"),)),
        ("only-unit", "На сороковом этапе взяли 40 кг 17 мая.", "На 40-м этапе взяли 41 кг 17 мая.",
         (("число", "40 кг"), ("число", "41 кг"))),
        ("only-day", "На сороковом этапе взяли 40 кг 17 мая.", "На 40-м этапе взяли 40 кг 18 мая.",
         (("дата", "17 мая"), ("дата", "18 мая"))),
        ("only-weight-in-caption", "Шаг 4: взвесить 4 кг.", "Четвёртый шаг: взвесить 5 кг.",
         (("число", "4 кг"), ("число", "5 кг"))),
    ):
        yield name, a, b, witnesses, None
    yield ("valid-day", "Пробу приняли тридцатого мая.", "Пробу приняли 30 мая.",
           (), ("date", 1))
    for name, line, count in (
        ("out-of-calendar", "Пробу приняли сорокового мая.", ("date", 0)),
        ("legacy-noun", "На сороковом туре.", ("number", 0)),
        ("ordinary", "На складе 4 кг, 15 м и 40 л.", ("number", 3)),
    ):
        yield name, line, line, (), count


class NumericBoundaries(unittest.TestCase):
    def test_public_oracles_and_complete_runtime_parity(self):
        api = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))
        rows = [(name + suffix, a, b, evidence, count)
                for name, x, y, evidence, count in cases()
                for suffix, a, b in (("/forward", x, y), ("/reverse", y, x))]
        pairs = [(a, b) for _, a, b, _, _ in rows]
        reply = subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                               input=json.dumps(pairs).encode("ascii"),
                               capture_output=True, check=True, timeout=90)
        web = json.loads(reply.stdout)
        self.assertEqual(len(rows), len(web))
        for (name, a, b, evidence, count), actual in zip(rows, web):
            with self.subTest(case=name):
                result = api["compare"](a, b)
                self.assertEqual(actual, {"result": result, **{key: api[key](result) for key in FORMATS}})
                self.assertEqual(result["service"], [])
                if count:
                    self.assertEqual(result["counts"][count[0]], count[1])
                if not evidence:
                    self.assertEqual((result["errors"], result["checks"]), ([], []))
                if name.startswith(("only-unit/", "only-day/", "only-weight-in-caption/")):
                    self.assertCountEqual([(e["what"], e["detail"]) for e in result["errors"]], evidence)
                    self.assertEqual(result["checks"], [])
                for what, witness in evidence:
                    allowed = {"число", "номер этапа", "номер шага"} if what == "label" else {what}
                    self.assertTrue(any(e["what"] in allowed and re.search(witness, e["detail"], re.I)
                                        for e in result["errors"]), (witness, result))


if __name__ == "__main__":
    unittest.main()
