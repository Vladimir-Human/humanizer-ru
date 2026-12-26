"""Synthetic regression contract: contextual Russian stage IDs versus quantities."""
import json
import re
import runpy
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
# Empty witnesses: no finding expected. Nonempty: a hard numeric error must
# identify each witness. Patterns allow source wording, not arbitrary digits.
CASES = (
    ("qty-move", "На этом этапе 8 конвертов вскрыли.", "На этом этапе вскрыли 8 конвертов.", ()),
    ("fraction-move", "На данном этапе 17 из 31 бланка отклонили.",
     "На данном этапе отклонили 17 из 31 бланка.", ()),
    ("quantity-change", "На этом этапе 8 конвертов вскрыли.", "На этом этапе вскрыли 9 конвертов.", ("8", "9")),
    ("fraction-denominator", "На данном этапе 17 из 31 бланка отклонили.",
     "На данном этапе отклонили 17 из 32 бланков.", ("31", "32")),
    ("measure-move", "На данном этапе 2 кг муки просеяли.", "На данном этапе просеяли 2 кг муки.", ()),
    ("explicit-id", "На данном этапе № 23 поставьте отметку.", "На 23-м этапе поставьте отметку.", ()),
    ("explicit-id-renumber", "На данном этапе № 23 поставьте отметку.",
     "На 24-м этапе поставьте отметку.", ("23", "24")),
    ("same-digit-two-roles", "На этапе 25 выдали 25 ключей.", "На 25-м этапе выдали ключи.", ("25",)),
    ("swap-two-roles", "На этапе 31 приняли 41 заявку.", "На этапе 41 приняли 31 заявку.", ("31", "41")),
    ("explicit-step-edit", "Проверили шаг 31.", "Проверили шаг 32.", ("31", "32")),
    ("alt-either-order", "На этапе 33 или этапе 41 выполнили проверку.",
     "На этапе 41 или этапе 33 выполнили проверку.", ()),
    ("alt-step-stray", "Выполнили шаг 42 или шаг 47. Выдали 47 бланков.",
     "Выполнили шаг 42. Выдали 47 бланков.", ("47",)),
    ("alt-first-changed", "Выполнили шаг 42 или шаг 47.", "Выполнили шаг 48 или шаг 47.", ("42", "48")),
    ("alt-left-word", "На третьем или шестом этапе открыли сейф.",
     "На шестом этапе открыли сейф.", ("3|треть",)),
    ("alt-right-word", "На третьем или шестом этапе открыли сейф.",
     "На третьем этапе открыли сейф.", ("6|шест",)),
    ("alt-reorder-word", "На третьем или шестом этапе открыли сейф.",
     "На шестом или третьем этапе открыли сейф.", ()),
    ("compound-locative", "На сорок первом этапе проверили 41 бланк.", "На этапе 41 проверили 41 бланк.", ()),
    ("compound-oblique", "После сорок второго этапа закрыли цех.", "После 42-го этапа закрыли цех.", ()),
    ("compound-derivation", "После пятьдесят второго этапа закрыли цех.",
     "После этапа 52 закрыли цех.", ()),
    ("compound-change", "На сорок первом этапе проверили 41 бланк.",
     "На 42-м этапе проверили 41 бланк.", ("41|сорок первом", "42")),
    ("nearby-unit", "На сорок первом этапе проверили 8 кг сырья.",
     "На этапе 41 проверили 9 кг сырья.", ("8", "9")),
    ("date-neighbor", "На сорок втором этапе проверили 18.02.2025.",
     "На 42-м этапе проверили 18.02.2025.", ()),
    ("structural-inline", "Шаг 1. Упаковать. Шаг 2. Передать.", "Упаковать. Передать.", ()),
    ("structural-qty", "Шаг 1. Упаковать 8 кассет. Шаг 2. Передать.", "Упаковать 9 кассет. Передать.", ("8", "9")),
    # Follow-up: an omitted repeated stage noun is not a license to absorb units.
    ("shared-noun-cross-form", "На втором или шестом этапе.", "На этапе 2 или 6.", ()),
    ("one-stage-actual-quantity", "На одном этапе 13 заявок одобрили.",
     "На одном этапе одобрили 13 заявок.", ()),
    ("shared-noun-unit-boundary", "На этапе 2 или 4 кг.", "На этапе 2.", ("4 кг",)),
    ("emphasized-determiner", "На **этом** этапе 6 коробок вскрыли.",
     "На **этом** этапе вскрыли 6 коробок.", ()),
    ("ordinary-alternative", "Вернули 42 или 47 бланков.", "Вернули 47 бланков.", ("42",)),
)


def check(tc, witnesses, result):
    tc.assertEqual(result["service"], [])
    numeric = {"число", "сумма"}
    if not witnesses:
        tc.assertFalse(result["errors"], result["errors"])
        tc.assertFalse([e for e in result["checks"] if e["what"] in numeric], result["checks"])
        return
    findings = [e for e in result["errors"] if e["what"] in numeric]
    tc.assertTrue(findings, result)
    detail = " ".join(str(e["detail"]).lower() for e in findings)
    for pattern in witnesses:
        tc.assertRegex(detail, rf"(?<!\d)(?:{pattern})(?!\d)")


class NumericContext(unittest.TestCase):
    def test_both_directions_and_engine_outputs(self):
        api = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))
        cases = [(name + direction, x, y, keys) for name, a, b, keys in CASES
                 for direction, x, y in (("/forward", a, b), ("/reverse", b, a))]
        js = subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                            input=json.dumps([(a, b) for _, a, b, _ in cases]).encode("ascii"),
                            capture_output=True, check=True, timeout=90)
        out = json.loads(js.stdout)
        self.assertEqual(len(out), len(cases))
        for (name, a, b, keys), actual in zip(cases, out):
            with self.subTest(name=name):
                result = api["compare"](a, b)
                self.assertEqual(actual, {"result": result, **{
                    f: api[f](result) for f in ("render", "receipt", "receipt_hint")}})
                check(self, keys, result)


if __name__ == "__main__":
    unittest.main()
