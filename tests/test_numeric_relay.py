"""Public regression contract for stage references and removable heading labels."""
import json
from pathlib import Path
import re
import runpy
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


def rows():
    # Each oracle runs in both directions. "change" requires a hard error with
    # both witnesses, not a coincidental match in a date, fee, or check count.
    def pair(key, a, b, mode="clean", witnesses=()):
        return [(key + suffix, x, y, mode, witnesses) for suffix, x, y in
                (("/forward", a, b), ("/reverse", b, a))]

    matrix = []
    for key, form in (("plain", "Этап {}"), ("stop", "Этап {}."),
                      ("colon", "Этап {}: сверка."), ("bold", "**Этап {}**"),
                      ("fee", "Этап {}: сбор 50 рублей.")):
        matrix += pair(key, form.format(2), form.format(3), "change", ("2", "3"))
    matrix += pair("underscore-heading", "__Этап 2__", "__Этап 3__", "change", ("2", "3"))
    for key, a, b in (
        ("gap-before-stage", "На\t2\tэтапе шла сварка.", "На втором этапе шла сварка."),
        ("gap-after-stage", "Завершили этап\t4.", "Завершили четвёртый этап."),
        ("bare", "На 2 этапе идёт сверка.", "На втором этапе идёт сверка."),
        ("bare-spaces", "На  4  этапе закончили сверку.", "На четвёртом этапе закончили сверку."),
        ("suffix", "На 4-м этапе шла сверка.", "На четвёртом этапе шла сверка."),
        ("dative", "К 4-му этапу привезли бумагу.", "К четвёртому этапу привезли бумагу."),
        ("genitive", "После 5-го этапа приняли отчёт.", "После пятого этапа приняли отчёт."),
        ("number-sign", "Проверили этап № 4.", "Проверили четвёртый этап."),
        ("markup", "**Этап 4**: груз 56 кг.", "**Четвёртый этап**: груз 56 кг."),
        ("identical", "**Этап 4**: груз 4 кг.", "**Этап 4**: груз 4 кг."),
        ("standalone-removed", "Этап 4: сверили накладные.", "Сверили накладные."),
        ("dated-removed", "Этап 4: в 2018 году сверили накладные.", "В 2018 году сверили накладные."),
        ("references-moved", "Завершили этап 2. Проверили этап 3.", "Проверили третий этап. Завершили второй этап."),
        ("sections-moved", "Этап 2: резка.\nЭтап 3: обжиг.", "Этап 3: обжиг.\nЭтап 2: резка."),
    ):
        matrix += pair(key, a, b)
    for key, a, b, witnesses in (
        ("same-caption-one-renumber", "Этап 2: проверка.\nЭтап 4: проверка.",
         "Этап 3: проверка.\nЭтап 4: проверка.", ("2", "3")),
        ("reordered-with-renumber", "Этап 2: резка.\nЭтап 3: обжиг.",
         "Этап 4: обжиг.\nЭтап 2: резка.", ("3", "4")),
        ("stable-titles-renumbered", "Этап 2: резка.\nЭтап 3: обжиг.",
         "Этап 3: резка.\nЭтап 2: обжиг.", ("2", "3")),
        ("also-changing-weight", "Этап 2: взвесили 7 кг.", "Этап 3: взвесили 8 кг.", ("2", "3", "7 кг", "8 кг")),
        ("double-digit", "Этап 12: пуск.", "Этап 13: пуск.", ("12", "13")),
        ("number-sign-renumber", "Этап № 4. Проверка.", "Этап № 5. Проверка.", ("4", "5")),
        ("same-value-unit", "Этап 4: взяли 5 кг.", "Этап 5: взяли 5 кг.", ("4", "5")),
        ("stage-only", "На 4 этапе взяли 4 кг.", "На шестом этапе взяли 4 кг.", ("4", "шест")),
        ("unit-only", "На 4 этапе взяли 5 кг.", "На четвёртом этапе взяли 6 кг.", ("5 кг", "6 кг")),
        ("year-only", "Этап 4: в 2018 году начали ремонт.", "Этап 4: в 2019 году начали ремонт.", ("2018", "2019")),
    ):
        matrix += pair(key, a, b, "change", witnesses)
    matrix += pair("second-occurrence-is-a-reference", "Этап 2: завершили Этап 2.", "Этап 2: завершили.", "change", ("2",))
    matrix += pair("zero-padded-reference", "Выполнили этап 04.", "Выполнили четвёртый этап.", "error")
    matrix += pair("cardinal-not-ordinal", "На 2 этапа отвели 8 дней.", "На втором этапе отвели 8 дней.", "error")
    matrix += pair("remove-one-only", "Этап 2: сбор.\nЭтап 4: отделка.", "Сбор.\nЭтап 4: отделка.")
    matrix += pair("unit-not-stage", "Отвели на этап 4 дня.", "На четвёртом этапе шла сверка.", "error")
    return matrix


def check(tc, row, output):
    key, a, b, mode, witnesses = row
    errors = output["errors"]
    tc.assertEqual(output["service"], [], key)
    if mode == "clean":
        tc.assertEqual(errors, [], (key, a, b))
        # No false numerical delta hidden in the warnings either. A contextual
        # warning (e.g. fewer narrative markers) is not itself an invented fact.
        tc.assertFalse([e for e in output["checks"] if
                        e["kind"] in ("lost", "added", "changed") and
                        ("число" in e["what"] or "этап" in e["what"])], key)
        return
    tc.assertTrue(errors, (key, a, b))
    evidence = " ".join(e["detail"].lower() for e in errors)
    for witness in witnesses:
        # Match a complete decimal token, not one digit in a field such as 52.
        term = re.escape(witness)
        if witness[0].isdigit():
            term = r"(?<!\d)" + term
        if witness[-1].isdigit():
            term += r"(?!\d)"
        tc.assertRegex(evidence, term, key)


class NumericRelay(unittest.TestCase):
    def test_public_stage_relay(self):
        cases = rows()
        pairs = [(a, b) for _, a, b, _, _ in cases]
        api = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))
        js = subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                            input=json.dumps(pairs).encode("ascii"),
                            stdout=subprocess.PIPE, check=True, timeout=90)
        reports = json.loads(js.stdout)
        self.assertEqual(len(reports), len(cases))
        for row, (a, b), site in zip(cases, pairs, reports):
            with self.subTest(case=row[0]):
                result = api["compare"](a, b)
                expected = {"result": result, **{name: api[name](result)
                            for name in ("render", "receipt", "receipt_hint")}}
                self.assertEqual(site, expected)
                check(self, row, result)


if __name__ == "__main__":
    unittest.main()
