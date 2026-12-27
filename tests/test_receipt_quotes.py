# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Check what the fact report can claim, what belongs to a chat wrapper and what was said verbatim.
# SCOPE: Public examples and counterexamples through compare, render, receipt, receipt_hint and the CLI.
# DEPENDS: unittest; the local Python/Node adapter in test_facts_extended.
# LINKS: M-CHECK-FACTS; M-SITE-FACTS; R-RECEIPT; R-FACTS; R-SITE-FACTS; V-M-CHECK-FACTS; V-M-SITE-FACTS.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# ReceiptTest: source counts, losses, manual review, hints and CLI schema.
# ServiceTest: removed assistant offers vs. author content and uncertain counts.
# SpeechTest / ParityTest: literal speech, punctuation, code boundaries and the four Python/JS results.
# END_MODULE_MAP
import contextlib
import io
import json
import unittest
from unittest.mock import patch

from test_facts_extended import _run_js_batch, cf


NEGATION = ("Предоплата не требуется.", "Предоплата обязательна.")
NAMES = ("По словам Анны, склад закрыт. По словам Ирины, касса открыта",
         "По словам Ирины, касса открыта. По словам Анны, склад закрыт.")
COMMAND = ("Запустите `npm run build`.", "Запустите `npm run dev`.")
MIXED = ("Вход только по билетам. Цена 100 рублей.", "Вход по билетам. Цена 200 рублей.")
OFFER = ("Приходите 5 марта.\n\nЕсли нужно, могу сократить текст.", "Приходите 5 марта.")
UNCERTAIN = ("Цена 100 рублей.\n\nЕсли нужно, могу изменить текст: вариантов 2.", "Цена 100 рублей.")
LENGTH = ("Готово, вот текст (120 слов):\n\nПриходите 5 марта.", "Приходите 5 марта.")
COMMA = ("Кассир сказал: «Нет, ждать нельзя»", "Кассир сказал: «Нет ждать, нельзя».")
SPEECH = 'Он сказал: "Мастер ' + 'проверил каждую запись и ' * 4 + 'ушёл".'
LONG = (SPEECH, SPEECH.replace("ушёл", "остался"))
LONG_QUOTED = SPEECH[len("Он сказал: "):-1]
OUTER_COMMA = (LONG_QUOTED + ", — сказал он.", LONG_QUOTED + " — сказал он.")
BY_CODE = ("Он сказал: «Запусти, `x` потом».", "Он сказал: «Запусти `x`, потом».")
COUNTER_PRICE = (LENGTH[0], LENGTH[1] + " Цена 120 рублей.")
SHARED_NUMBER = tuple(s.replace("100 рублей", "2 рубля") for s in UNCERTAIN)


def boundary_pair(size):
    text = 'Он сказал: "' + 'я' * (size - 5) + ' ушёл".'
    return text, text.replace("ушёл", "остался")


class ReceiptTest(unittest.TestCase):
    def test_clean_counts_are_not_an_endorsement(self):
        line = cf.receipt(cf.compare(*NAMES))
        self.assertEqual(line, "Сверка скриптом: в исходнике распознано 2 имени или названия. "
                               "Ошибок и предупреждений нет. Смысл и авторство сверьте по тексту.")
        for text, phrase in (("Приходите 5 мая.", "распознана 1 дата"),
                             ("Звоните +7 999 123-45-67.", "распознан 1 телефон"),
                             ("Ждём Анну, Ивана, Веру, Петра и Ольгу.", "5 имён или названий")):
            self.assertIn(phrase, cf.receipt(cf.compare(text, text)))

    def test_manual_review_even_without_counts(self):
        self.assertEqual(cf.receipt(cf.compare(*NEGATION)),
                         "Сверка скриптом: в исходнике 1 отрицание. Проверить вручную — 1.")
        for pair in (NEGATION, ("Возврат возможен только с чеком.", "Возврат возможен с чеком."),
                     ("Можно оплатить картой.", "Нужно оплатить картой."),
                     ("Мы публикуем ведомость", "Мы не публикуем ведомость."),
                     ("Выдержка не менее 14 секунд", "Выдержка больше 14 секунд"),
                     ("С 1 мая доставка бесплатна только в Москве.", "С 1 мая доставка бесплатна в Москве.")):
            r = cf.compare(*pair)
            self.assertFalse(r["errors"], pair)
            self.assertTrue(r["checks"], pair)
            line = cf.receipt(r).lower()
            self.assertIn("проверить вручную — %d" % len(r["checks"]), line)
            self.assertEqual("в исходнике" in line, any(r["counts"].values()))
            self.assertNotIn("на месте", line)
            self.assertNotIn("Сверка скриптом:", cf.receipt_hint(r))

    def test_all_displayed_checks_and_plural_forms(self):
        for n, noun in ((1, "место"), (2, "места"), (5, "мест"), (11, "мест"), (14, "мест"),
                        (21, "место"), (22, "места"), (112, "мест")):
            # Repeating an identical loss of formatting should not inflate the displayed count.
            text = " ".join("`cmd%d`" % i for i in list(range(n)) + [0])
            r = cf.compare(text, text.replace("`", ""))
            self.assertEqual(len(r["checks"]), n)
            self.assertEqual(cf.receipt(r), "Сверка скриптом: проверить вручную — %d." % n)
            self.assertEqual(cf.receipt_hint(r), "Строки для заметок нет: проверь вручную %d %s." % (n, noun))
            self.assertNotIn("строка для заметок:", cf.receipt_hint(r).lower())

    def test_losses_interleaved_with_checks_and_service(self):
        only = cf.compare(COMMAND[0], "Запустите.")
        self.assertEqual(cf.receipt(only), "Сверка скриптом: в правке нет: npm run build.")
        r = cf.compare(*COMMAND)
        self.assertFalse(any(r["counts"].values()))
        self.assertEqual(cf.receipt(r), "Сверка скриптом: в правке нет: npm run build. Проверить вручную — 1.")
        self.assertNotIn("Сверка скриптом:", cf.receipt_hint(r))
        both = cf.compare(LENGTH[0] + " Только с билетом за 500 рублей.", LENGTH[1])
        line = cf.receipt(both)
        self.assertIn("в правке нет: 500 рублей", line)
        self.assertIn("служебными строками чат-бота убрано: 120", line)
        self.assertIn("Проверить вручную — %d" % len(both["checks"]), line)
        several = cf.compare("Лимит 500 рублей. Проверьте `npm run build` 5 марта.", "Проверьте `npm run dev`.")
        self.assertIn("в правке нет: 500 рублей, 5 марта, npm run build. Проверить вручную — 1.", cf.receipt(several))
        interleaved = cf.compare(*(cmd + " " + body for cmd, body in zip(COMMAND, MIXED)))
        self.assertEqual([e["kind"] for e in interleaved["errors"]], ["lost", "added", "lost"])
        self.assertEqual(cf.receipt(interleaved), "")
        other = cf.compare(*MIXED)
        self.assertTrue(other["checks"])
        self.assertEqual(cf.receipt(other), "")
        self.assertNotIn("Сверка скриптом:", cf.receipt_hint(other))
        self.assertEqual(cf.receipt(only), "Сверка скриптом: в правке нет: npm run build.")

    def test_cli_json_and_exit_status(self):
        for pair, code in ((NEGATION, 0), (LENGTH, 0), (COMMAND, 1), (MIXED, 1)):
            out = io.StringIO()
            with patch.object(cf, "_read", side_effect=pair), contextlib.redirect_stdout(out):
                self.assertEqual(cf.main(["--json", "before", "after"]), code)
            r = cf.compare(*pair)
            self.assertEqual(json.loads(out.getvalue()), dict(r, receipt=cf.receipt(r), receipt_hint=cf.receipt_hint(r)))


class ServiceTest(unittest.TestCase):
    def test_dropped_offer_and_length_note(self):
        for before, after in (OFFER, LENGTH, (OFFER[0].replace("\n\n", "\r\n---\r\n"), OFFER[1])):
            r = cf.compare(before, after)
            self.assertEqual((r["errors"], r["checks"]), ([], []))
            self.assertEqual(r["counts"]["date"], 1)
            self.assertEqual(r["counts"]["number"], 0)
            self.assertEqual([s["detail"] for s in r["service"]], ["120"] if "120" in before else [])
            self.assertIn("Ошибок и предупреждений нет.", cf.receipt(r))

    def test_ambiguous_tail_names_the_possible_loss_once(self):
        for phrase in ("вариантов 2", "3 версии"):
            before = UNCERTAIN[0].replace("вариантов 2", phrase)
            r = cf.compare(before, UNCERTAIN[1])
            self.assertEqual((r["errors"], r["service"]), ([], []))
            self.assertEqual(r["counts"]["number"], 2)
            self.assertEqual(len(r["checks"]), 1)
            check = r["checks"][0]
            self.assertNotEqual(check["kind"], "modality")
            self.assertIn(phrase, check["detail"])
            self.assertIn("служебн", check["detail"])
            self.assertIn("потер", check["detail"])
            self.assertNotIn("Сверка скриптом:", cf.receipt_hint(r))

    def test_counter_in_separate_future_deliverable_needs_a_human(self):
        tail = "Если нужно, могу подготовить ещё один вариант на 240 знаков."
        for body in ("Цена 85 рублей.", "Цена 240 рублей."):
            with self.subTest(body=body):
                result = cf.compare(body + "\n\n" + tail, body)
                self.assertEqual((result["errors"], result["service"]), ([], []))
                self.assertEqual(result["counts"]["number"], 2)
                self.assertEqual([c["kind"] for c in result["checks"]], ["service_boundary"])
                self.assertIn("вариант на 240 знаков", result["checks"][0]["detail"])
        # With no author facts, stock already retains other uncertainty checks; do not suppress them.
        result = cf.compare("Текст.\n\n" + tail, "Текст.")
        self.assertEqual((result["errors"], result["service"]), ([], []))
        self.assertEqual([c["kind"] for c in result["checks"]], ["service_boundary", "modality", "modality"])
        self.assertEqual(result["counts"]["number"], 1)

    def test_length_does_not_compete_with_the_authors_number(self):
        body = "Цена 100 рублей. Приходите 5 марта."
        src = body + "\n\nЕсли нужно, могу сократить его до 100 слов."
        r = cf.compare(src, body)
        self.assertEqual((r["errors"], r["checks"]), ([], []))
        self.assertEqual(r["counts"]["number"], 1)
        self.assertEqual([s["detail"] for s in r["service"]], ["100"])
        lost = cf.compare(src, "Приходите 5 марта.")
        self.assertIn("100 рублей", [e["detail"] for e in lost["errors"]])

    def test_same_price_is_not_a_rarer_mention_of_the_tally(self):
        r = cf.compare(*SHARED_NUMBER)
        self.assertEqual(r["errors"], [])
        self.assertEqual([c["kind"] for c in r["checks"]], ["service_boundary"])
        self.assertIn("вариантов 2", r["checks"][0]["detail"])
        lost = cf.compare(SHARED_NUMBER[0], "Цена другая.")
        self.assertIn("2 рубля", [e["detail"] for e in lost["errors"]])

    def test_service_value_cannot_supply_an_invented_price(self):
        r = cf.compare(*COUNTER_PRICE)
        self.assertEqual(r["errors"], [{"kind": "added", "what": "число", "detail": "120 рублей"}])
        self.assertEqual([s["detail"] for s in r["service"]], ["120"])
        self.assertEqual(cf.receipt(r), "")
        empty = cf.compare("Готово, вот текст (120 слов):\n\nТекст.", "Текст.")
        self.assertFalse(any(empty["counts"].values()))
        self.assertIn("служебными строками чат-бота убрано: 120", cf.receipt(empty))
        self.assertNotIn("в исходнике", cf.receipt(empty))

    def test_count_in_a_clear_editing_offer_is_not_an_appended_tally(self):
        src = OFFER[0].replace("сократить текст", "сделать ещё 2 варианта текста")
        r = cf.compare(src, OFFER[1])
        self.assertEqual((r["errors"], r["checks"]), ([], []))
        self.assertEqual([s["detail"] for s in r["service"]], ["2"])

    def test_chatter_must_not_hide_author_facts(self):
        body = "Цена 100 рублей. Приходите 5 марта."
        for tail, lost in (("Если нужно, могу доставить письмо в Казань 8 марта.", {"Казань", "8 марта"}),
                           ("Если хотите, могу предложить вариант доставки в Казань.", {"Казань"}),
                           ("Если нужно, могу изменить текст пункта 35.", {"35"}),
                           ("Если нужно, могу изменить текст: встреча 7 мая в Казани.", {"7 мая", "Казани"}),
                           ("Если нужно, могу изменить текст: скидка 15%.", {"15%"}),
                           ("Если нужно, могу сократить текст. Тираж 50 экземпляров.", {"50"})):
            r = cf.compare(body + "\n\n" + tail, body)
            self.assertTrue(lost <= {e["detail"] for e in r["errors"] if e["kind"] == "lost"}, tail)
        r = cf.compare(UNCERTAIN[0], UNCERTAIN[0].replace("вариантов 2", "вариантов 3"))
        self.assertEqual({e["kind"] for e in r["errors"]}, {"lost", "added"})
        r = cf.compare("Если есть билет, вход свободный.\n\nЕсли нужно, могу сократить текст.", "Вход свободный.")
        self.assertEqual(len(r["checks"]), 1)
        self.assertIn("если", r["checks"][0]["detail"].lower())
        r = cf.compare(body + "\n\nЕсли нужно, могу изменить текст только с согласия автора.", body)
        self.assertTrue(any("только" in c["detail"] for c in r["checks"]))


class SpeechTest(unittest.TestCase):
    def test_internal_punctuation_shows_both_readings(self):
        for before, after in (("Нет, ждать нельзя", "Нет ждать, нельзя"),
                              ("Пора, пора домой", "Пора пора, домой"), ("Уходим?", "Уходим!")):
            r = cf.compare("Кассир сказал: «%s»" % before, 'Кассир сказал: "%s".' % after)
            self.assertEqual(r["errors"], [])
            self.assertEqual(len(r["checks"]), 1)
            check = r["checks"][0]
            self.assertEqual((check["kind"], check["what"]), ("punctuation", "цитата"))
            self.assertIn(before, check["detail"])
            self.assertIn(after, check["detail"])
        self.assertEqual(len(cf.compare(*COMMA)["checks"]), 1)
        self.assertEqual([c["kind"] for c in cf.compare(*BY_CODE)["checks"]], ["punctuation"])

    def test_outer_marks_repetition_nesting_and_non_speech(self):
        for pair in ((COMMA[0], COMMA[0] + "."), (COMMA[0], 'Кассир сказал: "Нет, ждать нельзя".'),
                     ("«Пора домой», — сказал он.", "«Пора домой» — сказал он."),
                     OUTER_COMMA, (SPEECH, SPEECH.replace(":", "")),
                     ("Он сказал: «Вижу «Север»». ", "Он сказал: «Вижу „Север“»."),
                     ("Он сказал: «Да, нет». Она сказала: «Да нет».", "Она сказала: «Да нет». Он сказал: «Да, нет»."),
                     ("Название «Да, нет» знакомо.", "Название «Да нет» знакомо.")):
            r = cf.compare(*pair)
            self.assertEqual((r["errors"], r["checks"]), ([], []), pair)
        r = cf.compare(SPEECH, SPEECH.replace('"', ''))
        self.assertEqual([c["kind"] for c in r["checks"]], ["unquoted"])

    def test_straight_speech_has_no_cliff_at_eighty(self):
        for pair in [LONG] + [boundary_pair(n) for n in (79, 80, 81, 500, 501)]:
            r = cf.compare(*pair)
            self.assertEqual(r["counts"]["quote"], 1)
            self.assertTrue(any(e["kind"] == "lost" and e["what"] == "цитата" and "ушёл" in e["detail"]
                                for e in r["errors"]))
            self.assertIn("остался", cf.render(r))
            self.assertNotIn("punctuation", {c["kind"] for c in r["checks"]})
            reverse = cf.compare(*reversed(pair))
            self.assertIn("цитата", {e["what"] for e in reverse["errors"]})
            typographic = pair[0].replace('"', '«', 1).replace('"', '»')
            self.assertEqual(cf.compare(pair[0], typographic)["checks"], [])

    def test_long_repeated_context_shows_the_changed_fragment(self):
        src = 'Он сказал: "' + 'шаг за шагом ' * 200 + 'ушёл ' + 'далеко ' * 200 + 'в лес".'
        r = cf.compare(src, src.replace("ушёл", "остался"))
        self.assertEqual([e["what"] for e in r["errors"]], ["цитата"])
        report = cf.render(r)
        self.assertIn("шагом ушёл далеко", report)
        self.assertIn("шагом остался далеко", report)
        self.assertNotIn("шаг за шагом " * 10, report)

    def test_long_unclosed_and_code_are_not_speech(self):
        for text in ('Он сказал: "' + 'а' * 20000, SPEECH.replace("ушёл", "\nушёл"),
                     "`" + SPEECH + "`", "```js\nconst msg = '" + SPEECH + "';\n```"):
            self.assertEqual(cf.compare(text, text)["counts"]["quote"], 0, text[:32])
        prose = "```markdown\n" + SPEECH + "\n```"
        self.assertEqual(cf.compare(prose, prose)["counts"]["quote"], 1)
        r = cf.compare("`" + COMMA[0] + "`", "`" + COMMA[1] + "`")
        self.assertIn("код", {e["what"] for e in r["errors"]})
        self.assertNotIn("цитата", {e["what"] for e in r["checks"] + r["errors"]})


class DatedStageTest(unittest.TestCase):
    def test_dated_labels_are_not_an_unconditional_number_exception(self):
        titles = ("На первом этапе", "На втором этапе", "На третьем этапе")
        rows = ("в 2017 году склад принял 17 коробок.",
                "в 2018 году склад принял 28 коробок.",
                "в 2019 году склад принял 39 коробок.")
        src = "\n\n".join(a + " " + b for a, b in zip(titles, rows))
        dst = "\n\n".join(row[0].upper() + row[1:] for row in rows)
        partial = dst.replace("В 2018", "На втором этапе в 2018")
        cases = [
            (src, dst, "review"),
            # The retained label still belongs to its year; omissions need review, not a fact error.
            (src, partial, "review"),
            (src, dst.replace("39 коробок", "93 коробки"), "hard"),
            (src, dst.replace("28 коробок", "39 коробок").replace("2019 году склад принял 39", "2019 году склад принял 28"), "hard"),
            (src, dst.replace("2018", "2017"), "hard"),
            (src.replace("третьем", "четвёртом"), dst, "hard"),
            ("На втором этапе в 2018 году склад принял 28 коробок.", rows[1], "hard"),
            ("Это второй этап.", "Это 3-й этап.", "hard"),
            ("Это второй этап.", "Это 2-й этап.", "same"),
        ]
        out = _run_js_batch(self, [(a, b) for a, b, _ in cases])["out"]
        self.assertEqual(len(out), len(cases))
        for (before, after, outcome), js in zip(cases, out):
            with self.subTest(before=before, after=after):
                result = cf.compare(before, after)
                self.assertEqual(js["r"], result)
                marks = [c for c in result["checks"] if c["what"] == "нумерация этапов"]
                if outcome == "review":
                    self.assertFalse(result["errors"])
                    self.assertEqual([c["kind"] for c in marks], ["fewer"])
                    self.assertEqual(result["counts"], cf.compare(before, before)["counts"])
                    self.assertNotIn("Строка для заметок:", cf.receipt_hint(result))
                elif outcome == "hard":
                    self.assertTrue(result["errors"])
                    self.assertFalse(marks)
                else:
                    self.assertFalse(result["errors"])
                    self.assertFalse(marks)


class ParityTest(unittest.TestCase):
    def test_report_render_receipt_and_hint(self):
        pairs = [NEGATION, NAMES, COMMAND, MIXED, OFFER, UNCERTAIN, LENGTH, COMMA, LONG, OUTER_COMMA,
                 BY_CODE, COUNTER_PRICE, SHARED_NUMBER,
                 (COMMA[0], COMMA[0] + "."), ("`" + COMMA[0] + "`", "`" + COMMA[1] + "`"),
                 ("Хорошо.", "Хорошо."), (COMMAND[0], "Запустите."),
                 ("Он сказал: «за\u0301мок».", "Он сказал: «замо\u0301к»."),
                 ("🙂 " + UNCERTAIN[0], "🙂 " + UNCERTAIN[1])]
        pairs.extend(boundary_pair(n) for n in (79, 80, 81, 501))
        out = _run_js_batch(self, pairs)["out"]
        self.assertEqual(len(out), len(pairs))
        for pair, got in zip(pairs, out):
            r = cf.compare(*pair)
            self.assertEqual(got, dict(r=r, txt=cf.render(r), rec=cf.receipt(r), hint=cf.receipt_hint(r)), pair)


if __name__ == "__main__":
    unittest.main()
