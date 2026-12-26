# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Exercise interactions between fact extraction, local bindings and the source receipt.
# SCOPE: Public, self-contained rewrites through the Python and JavaScript entry points.
# DEPENDS: unittest; the offline test_facts_extended adapter for Node and check_facts.
# LINKS: M-CHECK-FACTS; M-SITE-FACTS; R-FACTS; R-SITE-FACTS; R-RECEIPT; V-M-CHECK-FACTS; V-M-SITE-FACTS.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# IntegrationTest: the evidence and severity of cross-rule changes, with safe controls.
# IntegrationParityTest: compare the whole report, render, receipt and receipt_hint.
# END_MODULE_MAP
import unittest

from test_facts_extended import _run_js_batch, cf


# START_BLOCK_PAIRS
OFFER = "Можно изменить текст.\n\nЕсли нужно, могу изменить текст."
PERMISSION = (OFFER, "Изменить текст разрешено.")
REQUIREMENT = (OFFER, "Нужно изменить текст.")
TAIL = ("Доставка пятого июля.\r\n\r\nЕсли нужно, могу изменить текст: вариантов 3.\r\n\r\n",
        "Доставка 05.07.")
SOURCE = "По словам Марии, поезд придёт в полдень."
COMMA = ("Он ответил: «Ждать, нельзя уходить».", "Он ответил:\u202f«Ждать нельзя, уходить».")
SPEECH = 'Она сказала: "' + 'проверила все адреса и ' * 30 + 'ушла домой".'
LONG = (SPEECH, SPEECH.replace('ушла', 'поехала').replace(' ', '\u202f'))
CALENDAR = (
    ("К девятому апреля.", "К 9.04."),
    ("С 1 по 3 марта.", "С 1.03 по 3.03."),
    ("Счёт № 314 от 5 июля.", "Счёт № 314 от 05.07."),
    ("Приём 7 марта с 14:00 до 16:00.", "Приём 07.03 с 14:00 до 16:00."),
    ("Запись 26 мая с 9 утра.", "Запись 26.05 с 9 утра."),
    ("Встреча 5 мая. Начало в 5:05.", "Начало в 05.05. Встреча 5.05."),
    ("Договор от 5 марта 2026г.", "Договор от 05.03.2026."),
    ("Срок до 29.02.2024г.", "Срок до двадцать девятого февраля 2024 года."),
)
NOT_DATES = ("Версия 7.03.", "Коэффициент 7.03.", "Встреча в 7.03.", "Таймер 7.03 с.")
REPEATED_DAY = ("Начнём 09.04. Повторю: 09.04.", "Начнём девятого апреля.")
PRICE = ("До 8 июня 1200 рублей.", "До восьмого июня 1200 долларов.")
FRACTION = ("На 8 июня 1200,10 руб.", "На 8 июня 1200,11 руб.")
DATES = "Иван — 5 мая 2024, Пётр — 6 мая 2025."
ORDER = (DATES, "Пётр — 06.05.2025, Иван — 05.05.2024.")
EXCHANGES = (
    (DATES, "Иван — 06.05.2025, Пётр — 05.05.2024."),
    (DATES, "Иван — 6 мая 2024, Пётр — 5 мая 2025."),
    ("Иван — 5 мая 2024, Пётр — 5 мая 2025.", "Иван — 05.05.25, Пётр — 05.05.24."),
)
WITH_PRICES = (DATES + " Иван получил 2024 рубля, Пётр 2025 рублей.",
               EXCHANGES[0][1] + " Иван получил 2025 рублей, Пётр 2024 рубля.")


def space_pairs():
    for mark in ("\u00a0", "\u202f"):
        for text in (SOURCE, OFFER, TAIL[0]):
            yield text, "\ufeff" + text.replace(" ", mark)
        yield OFFER.replace(" ", mark), "Можно изменить текст."
# END_BLOCK_PAIRS


class IntegrationTest(unittest.TestCase):
    def clean(self, pair):
        r = cf.compare(*pair)
        self.assertEqual((r["errors"], r["checks"], r["service"]), ([], [], []))
        return r

    def one_check(self, pair, kind, *fragments):
        r = cf.compare(*pair)
        self.assertEqual(r["errors"] + r["service"], [])
        self.assertEqual([c["kind"] for c in r["checks"]], [kind], r["checks"])
        detail = r["checks"][0]["detail"]
        for part in fragments:
            self.assertIn(part, detail)
        self.assertIn("проверить вручную — 1", cf.receipt(r).lower())
        self.assertNotIn("Сверка скриптом:", cf.receipt_hint(r))
        return detail

    def test_editing_offer_cannot_compete_for_the_same_action(self):
        self.clean(PERMISSION)
        detail = self.one_check(REQUIREMENT, "modality", "Можно изменить текст", "Нужно изменить текст")
        self.assertNotIn("могу", detail)

    def test_horizontal_spaces_do_not_remove_attribution_or_create_service(self):
        for pair in space_pairs():
            with self.subTest(pair=pair):
                self.clean(pair)

    def test_possible_loss_after_an_offer_with_trailing_blank_lines(self):
        for sep in (" ", "\u00a0", "\u202f"):
            with self.subTest(sep=sep):
                pair = TAIL[0].replace(" ", sep), TAIL[1]
                self.one_check(pair, "service_boundary", "служебн", "потер", "вариантов" + sep + "3")

    def test_narrow_space_beside_a_speech_cue(self):
        self.one_check(COMMA, "punctuation", "Ждать, нельзя", "Ждать нельзя,")
        r = cf.compare(*LONG)
        self.assertEqual([(e["kind"], e["what"]) for e in r["errors"]], [("lost", "цитата")])
        self.assertEqual([(c["kind"], c["what"]) for c in r["checks"]], [("added", "цитата")])
        report = cf.render(r)
        self.assertIn("ушла домой", report)
        self.assertIn("поехала\u202fдомой", report)
        self.assertNotIn("проверила все адреса и " * 5, report)

    def test_calendar_equivalents_and_competing_readings(self):
        for a, b in CALENDAR:
            for pair in ((a, b), (b, a)):
                with self.subTest(pair=pair):
                    r = self.clean(pair)
                    self.assertGreater(r["counts"]["date"], 0)
        for text in NOT_DATES:
            with self.subTest(text=text):
                r = cf.compare(text, "Седьмого марта.")
                self.assertEqual([(e["kind"], e["what"]) for e in r["errors"]],
                                 [("lost", "число"), ("added", "дата")])

    def test_repeated_calendar_day_is_rarer_not_lost(self):
        self.one_check(REPEATED_DAY, "fewer", "09.04", "2 → 1")

    def test_amount_after_month_is_not_a_year(self):
        r = cf.compare(*PRICE)
        self.assertEqual([(e["kind"], e["detail"]) for e in r["errors"]],
                         [("unit", "1200 рублей → 1200 долларов")])
        r = cf.compare(*FRACTION)
        self.assertEqual([(e["kind"], e["detail"]) for e in r["errors"]],
                         [("lost", "1200,10 руб."), ("added", "1200,11 руб.")])

    def test_years_belong_to_their_dates_not_to_amounts(self):
        self.clean(ORDER)
        for pair in EXCHANGES:
            with self.subTest(pair=pair):
                detail = self.one_check(pair, "date_binding", "Иван — 5 мая 2024 →", "Пётр —")
                self.assertEqual(detail.count("→"), 2)
                for item in pair[1].rstrip(".").split(", "):
                    self.assertIn("→ " + item.split(" — ")[1], detail)
        r = cf.compare(*WITH_PRICES)
        self.assertEqual([c["kind"] for c in r["checks"]], ["date_binding"])
        self.assertEqual([e["kind"] for e in r["errors"]], ["swap", "swap"])
        self.assertEqual({e["detail"].split(" в исходнике")[0] for e in r["errors"]}, {"2024 рубля", "2025 рублей"})
        self.assertEqual(cf.receipt(r), "")


class IntegrationParityTest(unittest.TestCase):
    def test_complete_results(self):
        pairs = [PERMISSION, REQUIREMENT, TAIL, COMMA, LONG, *space_pairs()]
        pairs.extend((TAIL[0].replace(" ", mark), TAIL[1]) for mark in ("\u00a0", "\u202f"))
        pairs.extend([*CALENDAR, REPEATED_DAY, PRICE, FRACTION, ORDER, *EXCHANGES, WITH_PRICES])
        pairs.extend((text, "Седьмого марта.") for text in NOT_DATES)
        pairs += [(b, a) for a, b in pairs]
        rows = _run_js_batch(self, pairs)["out"]
        self.assertEqual(len(rows), len(pairs))
        for pair, got in zip(pairs, rows):
            with self.subTest(source=pair[0][:48], edit=pair[1][:48]):
                r = cf.compare(*pair)
                self.assertEqual(got, dict(r=r, txt=cf.render(r), rec=cf.receipt(r), hint=cf.receipt_hint(r)))


if __name__ == "__main__":
    unittest.main()
