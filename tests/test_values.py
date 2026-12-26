# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Check the meaning and spelling of values through compare, not just report parity.
# SCOPE: Public examples and synthetic one-feature changes; no corpus or model calls.
# DEPENDS: unittest; check_facts.py; Node and facts-cli.js for browser-engine parity.
# LINKS: M-CHECK-FACTS; M-SITE-FACTS; R-FACTS; R-SITE-FACTS; V-M-CHECK-FACTS; V-M-SITE-FACTS.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# ValueTest: clean rewrites, specific warnings, changed values, extraction boundaries and counts.
# ValueParityTest: compare complete results and rendered reports on the same pairs in Node.
# END_MODULE_MAP
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_facts", ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py")
cf = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = cf
SPEC.loader.exec_module(cf)


# START_BLOCK_EXAMPLES
SAFE = (
    ("Приходите 5 марта.", "Приходите пятого марта."),
    ("Приходите 5 марта.", "Приходите 05.03."),
    ("Ждём 29 февраля 2024 года.", "Ждём двадцать девятого февраля 2024 года."),
    ("Встреча 29 февраля.", "Встреча 29.02."),
    ("Сдать до 04.05.", "Сдать до четвёртого мая."),
    ("Срок до 31 декабря.", "Срок до тридцать первого декабря."),
    ("Выставка с 5 по 7 марта.", "Выставка с пятого по седьмое марта."),
    ("5 марта и 5 марта.", "Пятого марта и 05.03."),
    ("Это второй этап.", "Это 2-й этап."),
    ("На третьем этапе.", "На 3-м этапе."),
    ("Встреча в 15:00.", "Встреча в три часа дня."),
    ("Встреча в 12:00.", "Встреча в полдень."),
    ("Закончим до 12:00.", "Закончим до полудня."),
    ("Урок в 16:00.", "Урок в 16 часов."),
    ("Назначили на 15:00.", "Назначили на 15 часов."),
    ("Перенёс созвон на 17:00.", "Перенёс созвон на 17 часов."),
    ("Встреча в 13:00 МСК.", "Встреча в час дня МСК."),
    ("Начало в полночь.", "Начало в 00:00."),
    ("Сеанс в 06:00.", "Сеанс в шесть утра."),
    ("Эфир в 21:00.", "Эфир в 9 часов вечера."),
    ("Встреча в 05.03.", "Встреча в 05:03."),
    ("Это три часа работы.", "Это 3 часа работы."),
    ("Смесь в отношении 13 к 21.", "Смесь в отношении 13:21."),
    ("Ждали 1,5 часа.", "Ждали полтора часа."),
    ("Сумма составила тысячу рублей.", "Сумма составила 1000 рублей."),
    ("До тысячи долларов.", "До 1 000 $."),
    ("Цена от 100 до 200 рублей.", "Цена 100–200 рублей."),
    ("От $15 до $30.", "15–30 долларов."),
    ("Срок от 3 до 5 дней.", "Срок 3–5 дней."),
    ("Сбор указан как ¥40", "Сбор указан как ¥40."),
    ("Не более 10 заявок в день.", "В день не более 10 заявок."),
    ("Не более 10 заявок в день.", "Не более 10 заявок ежедневно."),
    ("Доставка за 3 дня.", "За три дня доставим."),
    ("Доля 0,1234567890123.", "Доля 0,12345678901230."),
    ("Сумма −1,234567890123456789 млн ₽.", "Сумма -1234567,890123456789 руб."),
    ("Доля 0,8001234567123.", "Доля 0.80012345671230."),
    ("Сумма 1000000000000000 тыс. рублей.", "Сумма 1000000000000000000 рублей."),
    ("В 2025 100000 руб.", "В 2025 100 000 рублей."),
)

# Whole clauses can move; neither the nearer digit nor an unrelated period is the owner.
REORDER = (
    ("Цена тысяча рублей. Доля 0,001234567890123.", "Доля 0.0012345678901230. Цена 1000 руб."),
    ("Первый этап 5 мая. Второй этап 7 июня.", "2-й этап седьмого июня. 1-й этап пятого мая."),
    ("Встреча в 15:00. Ждали 15 часов.", "Ждали 15 часов. Встреча в три часа дня."),
    ("Обед в 12:00. Сеанс в 03:00.", "Сеанс в три часа ночи. Обед в полдень."),
    ("Билет от 20 до 50 рублей. Сбор ¥50.", "Сбор 50 ¥. Билет 20–50 рублей."),
    ("Сделаем за 3 дня. Ответ через 3 дня.", "Ответ через три дня. Сделаем за 3 дня."),
    ("Не более 10 заявок в день и не более 10 звонков в месяц.",
     "Не более 10 звонков в месяц и не более 10 заявок ежедневно."),
    ("Счёт 00702810400000001234. Сумма 75 ₽.", "Сумма 75 ₽. Счёт: 00702 810 4 0000 0001234."),
)

# The detail must name the actual change, not just some number in the sentence.
WARN = (
    ("Встреча в 15:00.", "Встреча в три.", ("15:00", "в три", "суток")),
    ("Начало в 13:00.", "Начало в один час.", ("13:00", "один час", "суток")),
    ("Урок в 19:00.", "Урок в семь часов.", ("19:00", "семь часов", "суток")),
    ("Старт в 15:00 мск.", "Старт в три часа дня.", ("мск", "три часа дня", "часовой пояс")),
    ("Встреча в 15:00.", "Встреча продлится 15 часов.", ("15:00", "15 часов", "длительност")),
    ("Назначили на 15 часов.", "Займёт 15 часов.", ("15 часов", "длительност")),
    ("Старт в 18:00.", "В течение 18 часов.", ("18:00", "18 часов", "длительност")),
    ("Доставка за 3 дня.", "Доставка через 3 дня.", ("за 3 дня", "через 3 дня")),
    ("Сделаем за две недели.", "Сделаем через 2 недели.", ("за две недели", "через 2 недели")),
    ("Сбор указан как ¥40", "Сбор указан как 40 юаней.", ("¥40", "40 юаней", "иен", "юан")),
    ("Цена 50 ¥.", "Цена 50 JPY.", ("50 ¥", "50 JPY", "иен", "юан")),
    ("Не более 10 заявок в день.", "Не более 10 заявок в месяц.", ("10 заявок", "день", "месяц")),
    ("До 8 звонков в день, до 5 писем в месяц.", "До 5 писем в неделю, до 8 звонков в день.",
     ("5 писем", "месяц", "недел")),
    ("До 5 писем в день, до 5 звонков в год.", "До 5 звонков в месяц, до 5 писем в день.",
     ("5 звонков", "год", "месяц")),
    ("Выдержка не менее 14 секунд.", "Выдержка больше 14 секунд.", ("не менее", "больше", "14 секунд", "границ")),
)


# Independent digit oracle: do not compute the expected inequality with either engine.
def changes():
    for prefix, a, b in (("Приходите", "5 марта", "шестого марта"), ("Срок", "29 февраля", "28 февраля"),
                         ("Встреча в", "15:00", "три часа ночи"), ("Встреча в", "15:00", "03:00"),
                         ("Старт в", "12:00", "13:00"), ("Это", "второй этап", "3-й этап"),
                         ("Заплатил", "тысячу рублей", "1001 рубль"),
                         ("Доля", "0,1234567890123", "0,1234567890124"),
                         ("Сумма", "9007199254740992 руб.", "9007199254740993 руб."),
                         ("Сдвиг", "0,0000000000000000000000001", "-0,0000000000000000000000001"),
                         ("Доля", "0,1234567890123456789012345", "0,1234567890123456789012346")):
        yield prefix + " " + a, prefix + " " + b, (a, b)
    for a, b in (("40702810400000001234", "40702810400000001235"),
                 ("00000000000000000001", "00000000000000000002"),
                 ("00702810400000001234", "0702810400000001234")):
        yield "Счёт " + a, "Счёт " + b, (a, b)
    for n in range(18, 31):
        a = "0," + ("1234567890" * 3)[:n]
        b = a[:-1] + ("8" if a[-1] != "8" else "7")
        yield "Доля " + a, "Доля " + b, (a, b)


def accounts():
    for digits in ("40702 810 4 0000 0001234", "00702 810 4 0000 0001234", "80000 00000 00000 00000"):
        for sep in (" ", "\u00a0", "\u202f"):
            yield "Счёт " + digits.replace(" ", ""), "Счет: " + digits.replace(" ", sep)


GUARDS = (
    ("Счёт 40702810400000001234", "Счёт 40702 810 4\r\n0000 0001234", "lost", "40702810400000001234"),
    ("Открытие 5 мая.", "Открытие 5 мая 2027 года.", "added", "2027"),
    ("Встреча в 15:00 МСК.", "Встреча в три часа дня.", "lost", "МСК"),
    ("Версия 05.03.", "Версия 05.04.", "lost", "05.03"),
    ("Версия 05.03.", "Срок 5 марта.", "lost", "05.03"),
    ("Коэффициент 05.03.", "Коэффициент 5 марта.", "lost", "05.03"),
    ("Цена от 100 до 200 рублей.", "Цена 100–201 рублей.", "added", "201"),
    ("Цена от 100 до 200 рублей.", "Цена 101–200 рублей.", "lost", "100"),
    ("Скидка до 20%.", "Скидка от 20%.", "inverted", "от 20%"),
    ("Срок до 5 мая.", "Срок после пятого мая.", "inverted", "после пятого мая"),
    ("Билет 20 JPY.", "Билет 20 CNY.", "unit", "20 CNY"),
    ("Сбор ¥20, билет 20 JPY.", "Билет 20 CNY, сбор ¥20.", "unit", "20 CNY"),
    ("Сумма тысяча рублей.", "Сумма 1000 долларов.", "unit", "1000 долларов"),
    ("До 12:00.", "После полудня.", "inverted", "полудня"),
)
# END_BLOCK_EXAMPLES


class ValueTest(unittest.TestCase):
    def test_equivalent_and_identical(self):
        for a, b in (*SAFE, *REORDER, *accounts()):
            for src, dst in ((a, b), (b, a), (a, a), (b, b)):
                with self.subTest(src=src, dst=dst):
                    report = cf.compare(src, dst)
                    self.assertEqual(report["errors"] + report["checks"] + report["service"], [])

    def test_specific_warning_in_both_directions(self):
        for a, b, clues in WARN:
            for src, dst in ((a, b), (b, a)):
                with self.subTest(src=src, dst=dst):
                    report = cf.compare(src, dst)
                    self.assertEqual(report["errors"] + report["service"], [])
                    self.assertEqual(len(report["checks"]), 1, report["checks"])
                    detail = report["checks"][0]["detail"]
                    for clue in clues:
                        self.assertIn(clue, detail)

    def test_changed_value_reports_both_spellings(self):
        for src, dst, (old, new) in changes():
            with self.subTest(src=src, dst=dst):
                report = cf.compare(src, dst)
                self.assertEqual([e["kind"] for e in report["errors"]], ["lost", "added"])
                self.assertIn(old, report["errors"][0]["detail"])
                self.assertIn(new, report["errors"][1]["detail"])
                self.assertEqual(report["checks"] + report["service"], [])

    def test_guards(self):
        for src, dst, kind, clue in GUARDS:
            with self.subTest(src=src, dst=dst):
                errors = cf.compare(src, dst)["errors"]
                self.assertTrue(any(e["kind"] == kind and clue in e["detail"] for e in errors), errors)

    def test_context_and_counts(self):
        for text in ("Тысячи людей.", "Тысяча тысяч."):
            self.assertEqual(cf.compare(text, text)["counts"]["number"], 0)
        for text in ("Версия 05.03.", "Коэффициент 05.03.", "В 05.03.", "31 апреля.",
                     "29 февраля 2023 года.", "Тридцать второго мая."):
            self.assertEqual(cf.extract(text).of("date"), [], text)
        for text in ("В день открытия не более 10 заявок.", "Не более 10 заявок в день открытия."):
            self.assertEqual(cf.compare(text, "Не более 10 заявок в месяц.")["checks"], [])
        for text, count in (("В 2025 100000 руб.", 2), ("\U0001f4c5 Двадцать первого мая в три часа дня.", 1),
                            ("Три часа работы.", 1), ("Счёт 40702 810 4 0000 0001234", 1)):
            self.assertEqual(cf.compare(text, text)["counts"]["number"], count, text)
        self.assertEqual(cf.compare("Пятого мая. Пятого мая.", "5 мая.")["checks"][0]["kind"], "fewer")


class ValueParityTest(unittest.TestCase):
    def test_reports_in_node(self):
        node = shutil.which("node")
        if not node and os.environ.get("REQUIRE_NODE") != "1":
            self.skipTest("Для проверки паритета нужен Node.js")
        self.assertIsNotNone(node)
        pairs = [*SAFE, *REORDER, *accounts()]
        pairs.extend((a, b) for a, b, *_ in (*WARN, *changes(), *GUARDS))
        pairs.append(("\U0001f4c5 Пятого мая в три часа дня.\r\nСбор ¥80.", "5 мая в 15:00.\r\nСбор 80 иен."))
        pairs += [(b, a) for a, b in pairs]
        res = subprocess.run([node, str(ROOT / "site" / "check" / "facts-cli.js")],
                             input=json.dumps(pairs).encode(), stdout=subprocess.PIPE, check=True)
        rows = json.loads(res.stdout)
        self.assertEqual(len(rows), len(pairs))
        for (src, dst), row in zip(pairs, rows):
            with self.subTest(src=src, dst=dst):
                result = cf.compare(src, dst)
                self.assertEqual(row, {"result": result, "text": cf.render(result)})


if __name__ == "__main__":
    unittest.main()
