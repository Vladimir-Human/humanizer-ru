#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Focused regression tests for Neon cross-lab engine review fixes (Python + JS parity)."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "_review_neon_facts", ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py")
cf = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = cf
SPEC.loader.exec_module(cf)

STAGE_SRC = (
    "На первом этапе в 2022 году проверили 11 деталей.\n\n"
    "Второй этап в 2023 году проверили 12 деталей.\n\n"
    "Третий этап в 2024 году проверили 13 деталей."
)
STAGE_EDIT = (
    "В 2022 году проверили 11 деталей.\n\n"
    "В 2023 году проверили 12 деталей.\n\n"
    "В 2024 году проверили 13 деталей."
)


class ReviewNeonRegressionTest(unittest.TestCase):
    def test_short_dates_do_not_hijack_decimals_or_clock_times(self):
        # Clock times alongside the same calendar day stay clock times, not duplicate dates.
        for before, after in (
            ("Встреча 5 марта, звонок с 05.03 до 06.00.", "Встреча 5 марта, звонок с 05:03 до 06:00."),
            ("5 марта к 05.03 утра.", "5 марта к 05:03 утра."),
            ("5 марта после 05.03 вечера.", "5 марта после 05:03 вечера."),
            ("Срок 5 марта. Звонок с 05.03 до 06.00.", "Срок 05.03. Звонок с 05:03 до 06:00."),
        ):
            for src, dst in ((before, after), (after, before)):
                with self.subTest(src=src, dst=dst):
                    r = cf.compare(src, dst)
                    self.assertEqual((r["errors"], r["checks"], r["service"]), ([], [], []), r)

        # Decimal 5.03 alongside "5 марта" must not trigger a false added-number error.
        for before, after in (
            ("Отчёт 5 марта. Итог 5.03.", "Отчёт 5 марта. Итог 5,03."),
            ("Срок 5 марта. Балл 5.03.", "Срок 05.03. Балл 5,03."),
        ):
            with self.subTest(before=before, after=after):
                r = cf.compare(before, after)
                self.assertEqual(r["errors"], [], r)
                self.assertEqual([(c["kind"], c["what"]) for c in r["checks"]], [("unit", "число")], r)

        # Negative control: genuinely changing the clock time after "5 марта" still reports lost + added.
        r = cf.compare("5 марта к 05.03 утра.", "5 марта к 05.04 утра.")
        self.assertEqual([e["kind"] for e in r["errors"]], ["lost", "added"], r)

        # Negative control: dropping one of two real date mentions still produces a fewer check.
        r = cf.compare("5 марта и 05.03.", "5 марта.")
        self.assertEqual(r["errors"], [], r)
        self.assertEqual([c["kind"] for c in r["checks"]], ["fewer"], r)

    def test_bare_v_odin_is_not_clock_time(self):
        for before, after in (
            ("Слили два файла в один.", "Объединили два файла в единый."),
            ("Свели три отчёта в один.", "Свели 3 отчёта воедино."),
        ):
            with self.subTest(before=before):
                r = cf.compare(before, after)
                self.assertEqual((r["errors"], r["checks"]), ([], []), r)
        # Explicit "один час" remains a clock-time warning against 13:00.
        r = cf.compare("Начало в 13:00.", "Начало в один час.")
        self.assertEqual(r["errors"], [], r)
        self.assertEqual([(c["kind"], c["what"]) for c in r["checks"]], [("unit", "время")], r)

    def test_named_date_does_not_absorb_non_year_or_money_range(self):
        # Leading-zero 4-digit quantity after a date is not a year.
        r = cf.compare("Отчёт 5 мая 0042 заявки.", "Заявки 0042 к 5 мая.")
        self.assertEqual((r["errors"], r["checks"]), ([], []), r)

        # Non-year 4-digit quantities swapped between owners remain a numeric swap error, not date_binding.
        r = cf.compare(
            "Иван сдал к 5 мая 1500 бланков, Пётр сдал к 6 мая 1600 бланков.",
            "Иван сдал к 5 мая 1600 бланков, Пётр сдал к 6 мая 1500 бланков.",
        )
        self.assertTrue(any(e["kind"] == "swap" for e in r["errors"]), r)
        self.assertFalse(any(c["kind"] == "date_binding" for c in r["checks"]), r)

        # Money range starting with 2025 after a date is not a calendar year.
        r = cf.compare(
            "Иван 5 мая 2025–2500 руб., Пётр 6 мая 2026–2600 руб.",
            "Иван 5 мая 2026–2500 руб., Пётр 6 мая 2025–2600 руб.",
        )
        self.assertTrue(any(e["kind"] == "swap" for e in r["errors"]), r)
        self.assertFalse(any(c["kind"] == "date_binding" for c in r["checks"]), r)

        # Historical dates with explicit "года" remain calendar dates.
        r = cf.compare("Основание 27 мая 1703 года.", "Основание 27.05.1703.")
        self.assertEqual((r["errors"], r["checks"]), ([], []), r)

    def test_stage_markers_survive_removed_service_wrappers_and_render_gender(self):
        for wrapped in ("Готово (120 слов):\n\n" + STAGE_SRC, STAGE_SRC + "\n\n---\nГотово, 2 абзаца."):
            with self.subTest(wrapped=wrapped[:24]):
                r = cf.compare(wrapped, STAGE_EDIT)
                self.assertEqual(r["errors"], [], r)
                self.assertEqual([(c["kind"], c["what"]) for c in r["checks"]], [("fewer", "нумерация этапов")], r)
                self.assertTrue(r["service"], r)

        # Render agreement for masculine "номер этапа".
        r = cf.compare(STAGE_SRC, STAGE_SRC.replace("Второй этап", "Девятый этап"))
        self.assertIn("изменён номер этапа: 2023: Второй этап → Девятый этап", cf.render(r))

    def test_case_inflected_person_date_binding_and_multi_person_identity_change(self):
        # Case change (dative -> nominative) must not hide swapped dates.
        for before, after in (
            ("Ивану назначили 5 мая 2027 года. Петру назначили 6 мая 2028 года.",
             "Иван придёт 6 мая 2027 года. Пётр придёт 5 мая 2028 года."),
            ("Ивану Петрову назначили встречу 5 мая, а Сергею Смирнову — 6 мая.",
             "Иван Петров придёт 6 мая, а Сергей Смирнов — 5 мая."),
        ):
            with self.subTest(before=before[:25]):
                r = cf.compare(before, after)
                self.assertEqual(r["errors"], [], r)
                self.assertEqual([c["kind"] for c in r["checks"]], ["date_binding"], r)

        # Safe case change without swapping stays clean.
        r = cf.compare(
            "Ивану назначили 5 мая 2027 года. Петру назначили 6 мая 2028 года.",
            "Иван придёт 5 мая 2027 года. Пётр придёт 6 мая 2028 года.",
        )
        self.assertEqual((r["errors"], r["checks"]), ([], []), r)

        # Multi-person texts: intact person cancels so a changed second identity (incl. initials) is caught.
        for before, after, old_anchor, new_anchor in (
            ("Иван Петров и Анна Смирнова.", "Пётр Иванов и Анна Смирнова.", "Иван Петров", "Пётр Иванов"),
            ("А. С. Пушкин и М. Ю. Лермонтов.", "А. С. Пушкин и М. И. Лермонтов.", "М. Ю. Лермонтов", "М. И. Лермонтов"),
        ):
            with self.subTest(before=before):
                r = cf.compare(before, after)
                self.assertTrue(any(
                    e["kind"] == "changed" and e["what"] == "имя"
                    and old_anchor in e["detail"] and new_anchor in e["detail"]
                    for e in r["errors"]
                ), r)

        # Negative control: expanding initials alongside another intact person is not a changed-person error.
        r = cf.compare("А. С. Пушкин и Анна Смирнова.", "Александр Сергеевич Пушкин и Анна Смирнова.")
        self.assertEqual(r["errors"], [], r)

    def test_additive_ne_tolko_with_plural_verb_and_extra_edits(self):
        for before, after in (
            ("Не только Иван, но и Пётр пришёл.", "Иван и Пётр пришли."),
            ("Он не только работает, но и учится. График гибкий.", "Он работает и учится. График свободный."),
        ):
            with self.subTest(before=before):
                r = cf.compare(before, after)
                self.assertEqual((r["errors"], r["checks"]), ([], []), r)

        # Negative control: dropping the second conjunct still triggers errors and modality check.
        r = cf.compare("Не только Иван, но и Пётр пришёл.", "Иван пришёл.")
        self.assertTrue(any(e["kind"] == "lost" and "Пётр" in e["detail"] for e in r["errors"]), r)
        self.assertTrue(any(c["kind"] == "modality" for c in r["checks"]), r)

        # Real restriction in another sentence still emits only the scope check, not a duplicate count warning.
        r = cf.compare("Не только Иван, но и Пётр пришёл. Оплата только картой.", "Иван и Пётр пришли. Оплата картой.")
        self.assertEqual(r["errors"], [], r)
        self.assertEqual([(c["kind"], c["what"]) for c in r["checks"]], [("modality", "ограничение")], r)

    def test_spaced_hyphen_to_emdash_in_quote_is_punctuation_not_lost_error(self):
        r = cf.compare("Он сказал: «Товар - в наличии».", "Он сказал: «Товар — в наличии».")
        self.assertEqual(r["errors"], [], r)
        self.assertEqual([(c["kind"], c["what"]) for c in r["checks"]], [("punctuation", "цитата")], r)

        # Negative control: hyphenated compound word change stays a lost-quote error.
        r = cf.compare("Он сказал: «Это онлайн-курс».", "Он сказал: «Это офлайн-курс».")
        self.assertTrue(any(e["kind"] == "lost" and e["what"] == "цитата" for e in r["errors"]), r)

    def test_and_split_no_quadratic_backtracking_on_spaces(self):
        txt = "ООО «Альфа»" + " " * 20000 + "ИНН 7701234567"
        t0 = time.perf_counter()
        r = cf.compare(txt, txt + " ")
        dt = time.perf_counter() - t0
        self.assertEqual((r["errors"], r["checks"]), ([], []), r)
        self.assertLess(dt, 0.5, f"compare took {dt:.3f}s on 20k spaces")

    def test_python_js_full_parity_on_review_cases(self):
        node = shutil.which("node")
        if not node:
            if os.environ.get("REQUIRE_NODE") == "1":
                self.fail("Node required")
            self.skipTest("Node unavailable")
        pairs = [
            ("Встреча 5 марта, звонок с 05.03 до 06.00.", "Встреча 5 марта, звонок с 05:03 до 06:00."),
            ("5 марта к 05.03 утра.", "5 марта к 05:03 утра."),
            ("Отчёт 5 марта. Итог 5.03.", "Отчёт 5 марта. Итог 5,03."),
            ("5 марта к 05.03 утра.", "5 марта к 05.04 утра."),
            ("Слили два файла в один.", "Объединили два файла в единый."),
            ("Отчёт 5 мая 0042 заявки.", "Заявки 0042 к 5 мая."),
            ("Иван сдал к 5 мая 1500 бланков, Пётр сдал к 6 мая 1600 бланков.",
             "Иван сдал к 5 мая 1600 бланков, Пётр сдал к 6 мая 1500 бланков."),
            ("Иван 5 мая 2025–2500 руб., Пётр 6 мая 2026–2600 руб.",
             "Иван 5 мая 2026–2500 руб., Пётр 6 мая 2025–2600 руб."),
            ("Готово (120 слов):\n\n" + STAGE_SRC, STAGE_EDIT),
            (STAGE_SRC + "\n\n---\nГотово, 2 абзаца.", STAGE_EDIT),
            (STAGE_SRC, STAGE_SRC.replace("Второй этап", "Девятый этап")),
            ("Ивану назначили 5 мая 2027 года. Петру назначили 6 мая 2028 года.",
             "Иван придёт 6 мая 2027 года. Пётр придёт 5 мая 2028 года."),
            ("Ивану Петрову назначили встречу 5 мая, а Сергею Смирнову — 6 мая.",
             "Иван Петров придёт 6 мая, а Сергей Смирнов — 5 мая."),
            ("Иван Петров и Анна Смирнова.", "Пётр Иванов и Анна Смирнова."),
            ("А. С. Пушкин и М. Ю. Лермонтов.", "А. С. Пушкин и М. И. Лермонтов."),
            ("Не только Иван, но и Пётр пришёл.", "Иван и Пётр пришли."),
            ("Не только Иван, но и Пётр пришёл. Оплата только картой.", "Иван и Пётр пришли. Оплата картой."),
            ("Он сказал: «Товар - в наличии».", "Он сказал: «Товар — в наличии»."),
        ]
        proc = subprocess.run(
            [node, str(ROOT / "scripts" / "facts_adapter.js")],
            input=json.dumps(pairs, ensure_ascii=False).encode("utf-8"),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=60,
        )
        js_rows = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(len(js_rows), len(pairs))
        for (before, after), js_row in zip(pairs, js_rows):
            with self.subTest(before=before[:40]):
                py = cf.compare(before, after)
                py_row = {
                    "result": py,
                    "render": cf.render(py),
                    "receipt": cf.receipt(py),
                    "receipt_hint": cf.receipt_hint(py),
                }
                self.assertEqual(py_row, js_row)


if __name__ == "__main__":
    unittest.main()
