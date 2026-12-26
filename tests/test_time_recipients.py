"""Public regressions for explicit time, rates, and paired recipients.

All examples are synthetic. Exercise both directions and the actual public
Python/JS comparison plus all three formatters, without an archive.
"""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
FORMATTERS = ("render", "receipt", "receipt_hint")
# The oracle is a semantic category (and, when relevant, the changed literal
# or period/recipient), not an arbitrary snapshot of the rendered report.
SEEDS = (
    # Clock: equivalent 12/24-hour forms, changed time and ambiguous context.
    ("evening", "Автобус отходит в 9:42 вечера.", "Автобус отходит в 21:42.", "clean", ()),
    ("midnight", "Звонок в 12:05 ночи.", "Звонок в 00:05.", "clean", ()),
    ("range-and-date", "Встреча 8 апреля. Звонок с 8:15 вечера до 9:05 вечера.",
     "Встреча 8 апреля. Звонок с 20:15 до 21:05.", "clean", ()),
    ("changed-part", "Начнём в 6:35 утра.", "Начнём в 6:35 вечера.",
     "number-change", ("6:35 утра", "6:35 вечера")),
    ("changed-minute", "Урок начнётся в 5:28 вечера.", "Урок начнётся в 17:29.",
     "number-change", ("5:28 вечера", "17:29")),
    ("removed-part", "Приеду в 9:42 вечера.", "Приеду в 9:42.",
     "number-change", ("9:42 вечера", "9:42")),
    ("same-hour", "Начало в 16:00.", "Начало в 16 часов.", "clean", ()),
    ("clock-duration", "Встреча в 15:00.", "Встреча продлится 15 часов.", "time-signal", ()),
    ("code", "Параметр `52 карточки в минуту`.", "Параметр `52 карточки в секунду`.",
     "code-change", ()),
    # Recurrence must not be normalised as a clock or one-off duration.
    ("interval", "Смену проверяют раз в шестнадцать часов.", "Смену проверяют с интервалом 16 часов.",
     "clean", ()),
    ("interval-clock", "Флаги меняют раз в 8 часов.", "Флаги меняют в 08:00.", "time-signal", ()),
    ("interval-once", "Флаги меняют раз в 8 часов.", "Флаги меняют через 8 часов.", "time-signal", ()),
    ("interval-competing", "Флаги меняют раз в 8 часов. Флаги меняют раз в 8 часов.",
     "Флаги меняют с интервалом 8 часов. Флаги меняют в 8 часов.", "time-signal", ()),
    ("this-time", "В этот раз в 16 часов встретимся.", "В этот раз в 16:00 встретимся.", "clean", ()),
    # Rate: the same numerator can have a changed denominator. Check which one.
    ("hour-day", "Станок режет 24 листа в час.", "Станок режет 24 листа в сутки.",
     "period", ("24 листа", "час", "день")),
    ("money", "Оплата 500 руб. в месяц.", "Оплата 500 руб. в неделю.",
     "period", ("500", "месяц", "неделя")),
    ("minute-hour", "Почтовый сервер принимает 52 письма в минуту.", "Почтовый сервер принимает 52 письма в час.",
     "period", ("52 письма", "минуту", "час")),
    ("second-minute", "Принтер наносит 18 меток в секунду.", "Принтер наносит 18 меток в минуту.",
     "period", ("18 меток", "секунду", "минуту")),
    ("day-adverb", "Печатают 7 страниц в день.", "Печатают 7 страниц ежедневно.", "clean", ()),
    ("minute-equivalent", "Насос перекачивает 30 л за минуту.", "Насос перекачивает 30 л в минуту.",
     "clean", ()),
    ("reorder-rates", "Сканер читает 24 кода в секунду и 24 строки в минуту.",
     "Сканер читает 24 строки в минуту и 24 кода в секунду.", "clean", ()),
    ("rate-object", "Сканер читает 24 кода в секунду и 24 строки в минуту.",
     "Сканер читает 24 строки в час и 24 кода в секунду.",
     "period", ("24 строки", "минуту", "час")),
    # These are descriptions of time of an event, not throughput. Do not
    # assert semantic equivalence or require new NLP to recognise the event.
    ("event-not-rate", "Записали 24 имени в минуту тишины.", "Записали 24 имени в секунду падения.",
     "no-period", ()),
    ("duration-unit", "Тест занял 2 минуты.", "Тест занял 2 секунды.", "unit-change", ()),
    # Named and nominal recipients are different from arbitrary word order.
    ("short-names", "Лене выдали 17 бирок, а Мише 43.", "Лене выдали 43 бирки, а Мише 17.",
     "binding-swap", ("17", "43", "лене", "мише")),
    ("nominal-recipients", "Отправителю выдали 7 листов, получателю 9.",
     "Отправителю выдали 9 листов, получателю 7.",
     "binding-swap", ("7", "9", "отправителю", "получателю")),
    ("recipient-reorder", "Лене выдали 17 бирок, а Мише 43.", "Мише выдали 43 бирки, а Лене 17.",
     "clean", ()),
    ("same-amount", "Лене выдали 17 бирок, а Мише 17.", "Мише выдали 17 бирок, а Лене 17.",
     "clean", ()),
    ("item-prices", "Чай 180 ₽, какао 220 ₽.", "Чай 220 ₽, какао 180 ₽.",
     "binding-swap", ("180", "220", "чай", "какао")),
    ("competing-recipients", "Ване и Оле выдали 23 медали, а Кате и Пете 31.",
     "Кате и Пете выдали 31 медаль, а Ване и Оле 23.", "clean", ()),
)


def cases():
    for name, before, after, mode, clues in SEEDS:
        yield name, before, after, mode, clues
        reverse = (clues[1], clues[0]) if mode == "number-change" else (
            (clues[0], clues[2], clues[1]) if mode == "period" else clues)
        yield name + "-reverse", after, before, mode, reverse


def python_reports(pairs):
    cf = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))
    rows = []
    for before, after in pairs:
        result = cf["compare"](before, after)
        rows.append(dict(result=result, **{k: cf[k](result) for k in FORMATTERS}))
    return rows


def javascript_reports(pairs):
    node = shutil.which("node")
    if not node:
        raise AssertionError("Node is required to verify site/check/facts.js")
    proc = subprocess.run([node, str(ROOT / "scripts/facts_adapter.js")],
                          input=json.dumps(pairs).encode("ascii"),
                          stdout=subprocess.PIPE, check=True, timeout=45)
    return json.loads(proc.stdout)


class TimeRecipientsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = list(cases())
        pairs = [(a, b) for _, a, b, _, _ in cls.cases]
        cls.py = python_reports(pairs)
        cls.js = javascript_reports(pairs)

    def test_public_reports(self):
        self.assertEqual(len(self.py), len(self.cases))
        for (name, _, _, mode, clues), report in zip(self.cases, self.py):
            with self.subTest(case=name):
                r = report["result"]
                errors, checks, service = (r[k] for k in ("errors", "checks", "service"))
                findings = errors + checks
                labels = [(x["kind"], x["what"]) for x in findings]
                self.assertEqual(service, [], r)
                if mode == "clean":
                    self.assertEqual(findings, [], r)
                elif mode == "number-change":
                    self.assertEqual(checks, [], r)
                    self.assertEqual([(x["kind"], x["what"], x["detail"]) for x in errors],
                                     [("lost", "число", clues[0]), ("added", "число", clues[1])], r)
                elif mode == "period":
                    self.assertEqual(errors, [], r)
                    self.assertEqual(labels, [("hedge", "период")], r)
                    self.assertIn(clues[0], checks[0]["detail"])
                    self.assertIn(clues[1] + " → " + clues[2], checks[0]["detail"])
                elif mode == "time-signal":
                    self.assertTrue(any(kind in ("lost", "added", "unit", "hedge")
                                        and what in ("время", "число", "единица", "срок")
                                        for kind, what in labels), r)
                elif mode == "unit-change":
                    self.assertIn(("unit", "единица"), labels, r)
                elif mode == "code-change":
                    self.assertTrue(any(kind == "lost" and what == "код" for kind, what in labels), r)
                    self.assertFalse(any(what in ("период", "период лимита") for _, what in labels), r)
                elif mode == "no-period":
                    self.assertFalse(any(what in ("период", "период лимита") for _, what in labels), r)
                elif mode == "binding-swap":
                    self.assertEqual(checks, [], r)
                    self.assertEqual(labels, [("swap", "привязка")] * 2, r)
                    for number in clues[:2]:
                        matched = [x["detail"] for x in errors if number in x["detail"]]
                        self.assertEqual(len(matched), 1, r)
                        for owner in clues[2:]:
                            self.assertIn(owner, matched[0])
                else:
                    self.fail("Unknown semantic oracle: " + mode)

    def test_python_js_parity(self):
        self.assertEqual(len(self.py), len(self.cases))
        self.assertEqual(len(self.js), len(self.cases))
        for (name, *_), py, js in zip(self.cases, self.py, self.js):
            with self.subTest(case=name):
                self.assertEqual(py, js)


if __name__ == "__main__":
    unittest.main()
