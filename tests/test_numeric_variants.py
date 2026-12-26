"""Public synthetic acceptance for numbered stages. Rebuild the standalone before running."""
import json
from pathlib import Path
import runpy
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
PYTHON_ENGINE = ROOT / "skills/humanizer-ru/scripts/check_facts.py"
JS_ADAPTER = ROOT / "scripts/facts_adapter.js"
FORMATTERS = ("render", "receipt", "receipt_hint")


def cases():
    # Each tuple is (label, source, edit, oracle, expected). Unless a policy is
    # explicitly directional, exercise BOTH directions with an independent oracle.
    def both(label, a, b, oracle, ab=(), ba=None):
        yield label, a, b, oracle, ab
        yield label + "/reverse", b, a, oracle, ab if ba is None else ba

    for name, a, b in (
        ("reported", "Выполнить этап 3.", "Выполнить третий этап."),
        ("preposed-digit", "Выполнить этап 3.", "Выполнить 3-й этап."),
        ("case-genitive", "Дождаться этапа 3.", "Дождаться третьего этапа."),
        ("case-dative", "Перейти к этапу 3.", "Перейти к третьему этапу."),
        ("case-prepositional", "На этапе 3 обсудили бюджет.", "На третьем этапе обсудили бюджет."),
        ("case-instrumental", "Перед этапом 3 сверили даты.", "Перед третьим этапом сверили даты."),
        ("number-sign", "Утвердить этап № 3.", "Утвердить третий этап."),
        ("number-sign-spelling", "Утвердить этап №3.", "Утвердить этап № 3."),
        ("position", "Сначала этап 3, потом упаковка.", "Сначала третий этап, потом упаковка."),
        ("list-with-real-stage", "1. Выполнить этап 3.", "1. Выполнить третий этап."),
        ("repeated-pair", "Начать этап 3. Закончить этап 3.", "Начать третий этап. Закончить третий этап."),
        ("same-value-amount", "Провести этап 3, отвесить 3 кг.", "Провести третий этап, отвесить 3 кг."),
        ("named-owners", "Анна прошла этап 3. Ирина прошла этап 4.",
         "Анна прошла третий этап. Ирина прошла четвёртый этап."),
        ("mixed-date-amount", "Выполнить этап 3. Приём 5 марта в 15:00. Бюджет 2 400 ₽.",
         "Выполнить третий этап. Приём пятого марта в три часа дня. Бюджет 2400 рублей."),
        ("bare-reference-stable", "См. этап 3. Оплатить 19 рублей.", "См. этап 3. Оплатить 19 руб."),
        ("structural-numbers-stable", "Шаг 1. Упаковать. Шаг 2. Передать.", "Упаковать. Передать."),
        ("list-not-facts", "1. Упаковать 18 деталей.\n2. Передать 21 деталь.",
         "Упаковать 18 деталей.\nПередать 21 деталь."),
        ("grouping", "Приняли 125 000,25 ₽.", "Приняли 125000.25 рубля."),
        ("large-integer", "Цена 9 007 199 254 740 993 рубля.", "Цена 9007199254740993 рубля."),
        ("signed-precision", "Норма −0,1234567890123401.", "Норма -0.1234567890123401."),
        ("date-time", "Пришли 5 марта в 15:00.", "Пришли пятого марта в три часа дня."),
        ("unchanged-ref", "См. пункт № 003.", "См. пункт № 003."),
    ):
        yield from both(name, a, b, "clean")

    # Exact lost/added surface spans prevent a new stage heuristic from swallowing
    # a price, year or unit, hiding an omission, or reporting only the unchanged stage.
    for name, a, b, old, new in (
        ("weight-next-to-stage", "Провести этап 3, 3 кг.", "Провести третий этап, 4 кг.", "3 кг", "4 кг"),
        ("date-next-to-stage", "Выполнить этап 3. Созвон 5 марта в 15:00.",
         "Выполнить третий этап. Созвон 5 марта в 15:01.", "15:00", "15:01"),
        ("sign", "Сбор −12,5%.", "Сбор 12,5%.", "−12,5%", "12,5%"),
        ("integer-precision", "Заплатили 9007199254740992 рубля.", "Заплатили 9007199254740993 рубля.",
         "9007199254740992 рубля", "9007199254740993 рубля"),
        ("fraction-precision", "Порог 0,00123456789012341.", "Порог 0,00123456789012342.",
         "0,00123456789012341", "0,00123456789012342"),
        ("percent", "Выход 18%.", "Выход 19%.", "18%", "19%"),
        ("ratio", "Распределение 5 к 7.", "Распределение 7 к 5.", "5 к 7", "7 к 5"),
        ("range", "Диапазон от 8 до 11 дней.", "Диапазон 8–12 дней.", "11 дней", "12 дней"),
        ("opaque-id", "Счёт 00702810400000001234.", "Счёт 0702810400000001234.",
         "00702810400000001234", "0702810400000001234"),
        ("reference-number", "См. пункт № 3.", "См. пункт № 4.", "3", "4"),
        ("list-body", "1. Передать 18 деталей.", "2. Передать 21 деталь.", "18", "21"),
    ):
        yield from both(name, a, b, "delta", (old, new), (new, old))

    # Recognition of a matching stage must not license a new independent stage.
    for name, a, b, span in (
        ("stage-specified", "Перейти к этапу.", "Перейти к третьему этапу.", "третьему этапу"),
        ("explicit-id", "Перейти к этапу.", "Перейти к 3-му этапу.", "3-му этапу"),
        ("ordinary-fact", "Проверили ящики.", "Проверили 24 ящика.", "24"),
    ):
        yield from both(name, a, b, "event", ("added", span), ("lost", span))

    for name, a, b in (
        ("distinct-stage", "Провести этап 3.", "Провести четвёртый этап."),
        ("different-stage-same-weight", "Выполнить этап 4, 3 кг.", "Выполнить третий этап, 3 кг."),
        ("leading-zero-bare", "Выполнить этап 03.", "Выполнить третий этап."),
        ("distinct-noun", "Провести этап 3.", "Провести третий шаг."),
        ("distinct-unit", "Провести этап 3.", "Измерить 3 кг."),
        ("date-is-not-stage", "Обсудить этап 3 мая.", "Обсудить третий этап."),
        ("range-is-not-stage", "Выполнить этап 3–5.", "Выполнить третий этап."),
        ("ratio-is-not-stage", "Выполнить этап 3:4.", "Выполнить третий этап."),
        ("decimal-is-not-stage", "Выполнить этап 3.1.", "Выполнить третий этап."),
        ("attached-id", "Выполнить этап 3-А.", "Выполнить третий этап."),
        ("unit-is-not-stage", "Выполнить этап 3 кг.", "Выполнить третий этап."),
        ("percent-is-not-stage", "Выполнить этап 3%.", "Выполнить третий этап."),
    ):
        yield from both(name, a, b, "error")

    yield from both("named-owner-swap", "Анна прошла этап 3. Ирина прошла этап 4.",
                    "Анна прошла четвёртый этап. Ирина прошла третий этап.", "owners")

    # Independently added after freezing the first 102 rows. Unrelated ordinals
    # and unchanged references cannot license new matches elsewhere in a pair.
    yield from both("unrelated-ordinal-no-bridge", "Открыть третий шаг. Этап 3. Загрузить файл.",
                    "Открыть третий шаг. Загрузить файл.", "clean")
    yield from both("anchored-ref-no-credit", "См. этап 3. Проверить заявку.",
                    "См. этап 3. Проверить третий этап.", "event",
                    ("added", "третий этап"), ("lost", "третий этап"))
    for suffix in ("‐А", "‑А", "+а", "−5"):
        # U+2010, U+2011, an operator, and U+2212 must not be stripped to digit 3.
        # A residual lost 5 alone would miss the independently invented stage 3.
        yield from both("token-boundary-" + suffix, f"Выполнить этап 3{suffix}.",
                        "Выполнить третий этап.", "event",
                        ("added", "третий этап"), ("lost", "третий этап"))

    # Counts and a manual warning, not an invented hard error, are the existing
    # policy for an omitted repeat of the same fact.
    yield ("one-repeat-removed", "Начать третий этап. Закончить третий этап.", "Начать третий этап.",
           "fewer", "число")

    def timeline(labels):
        return "\n\n".join((label + " в " if label else "В ") + f"{year} году приняли {qty} кг."
                           for label, year, qty in zip(labels, (1996, 2002, 2008), (18, 26, 34)))
    src = timeline(("На первом этапе", "Второй этап", "Третий этап"))
    yield "narrative-words", src, timeline(("", "", "")), "fewer", "нумерация этапов"
    yield ("narrative-wrong-year", src, timeline(("", "", "Второй этап")),
           "rebound", ("2008", "третий", "второй"))
    yield ("narrative-explicit-number", timeline(("На первом этапе", "2-й этап", "Третий этап")),
           timeline(("На первом этапе", "", "Третий этап")), "event", ("lost", "2-й этап"))


class NumericVariantTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.matrix = list(cases())
        labels = [entry[0] for entry in cls.matrix]
        if len(set(labels)) != len(labels):
            raise AssertionError("Duplicate numeric-test label")
        pairs = [[a, b] for _, a, b, _, _ in cls.matrix]
        api = runpy.run_path(str(PYTHON_ENGINE))
        cls.python_rows = []
        for a, b in pairs:
            result = api["compare"](a, b)
            cls.python_rows.append(dict(result=result, **{key: api[key](result) for key in FORMATTERS}))
        # Browser-engine adapter: Node, local code only. A missing Node or a
        # broken adapter fails this gate rather than silently skipping half of it.
        proc = subprocess.run(["node", str(JS_ADAPTER)], input=json.dumps(pairs).encode("ascii"),
                              stdout=subprocess.PIPE, check=True, timeout=90)
        cls.site_rows = json.loads(proc.stdout)

    def test_dual_runtime(self):
        self.assertEqual(len(self.matrix), len(self.site_rows))
        for i, (label, _, _, _, _) in enumerate(self.matrix):
            with self.subTest(case=label):
                self.assertEqual(self.python_rows[i], self.site_rows[i])

    def test_public_oracles(self):
        for i, (label, _, _, oracle, expected) in enumerate(self.matrix):
            with self.subTest(case=label):
                r = self.python_rows[i]["result"]
                errors = [(e["kind"], e["what"], e["detail"]) for e in r["errors"]]
                flags = [(e["kind"], e["what"]) for e in r["checks"]]
                self.assertEqual([], r["service"])
                if oracle == "clean":
                    self.assertEqual((errors, flags), ([], []))
                elif oracle == "delta":
                    old, new = expected
                    self.assertCountEqual(errors, [("lost", "число", old), ("added", "число", new)])
                    self.assertEqual([], flags)
                elif oracle == "event":
                    kind, span = expected
                    self.assertIn((kind, "число", span), errors)
                elif oracle == "error":
                    self.assertTrue(errors, r)
                elif oracle == "fewer":
                    self.assertEqual((errors, flags), ([], [("fewer", expected)]))
                elif oracle == "owners":
                    self.assertCountEqual([(kind, what) for kind, what, _ in errors],
                                          [("swap", "привязка")] * 2)
                    self.assertTrue(all("анна" in d.lower() and "ирина" in d.lower() for _, _, d in errors))
                elif oracle == "rebound":
                    self.assertTrue(any(k == "changed" and what == "номер этапа"
                                        and all(part in detail.lower() for part in expected)
                                        for k, what, detail in errors), r)
                else:
                    self.fail("Unknown oracle " + repr(oracle))


if __name__ == "__main__":
    unittest.main()
