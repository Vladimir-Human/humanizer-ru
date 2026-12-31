#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Verify local fact links, their direction, and safe Russian rewrites through compare().
# SCOPE: Public examples and synthetic controls only; no archive, generated oracle or checkout paths.
# DEPENDS: Python 3.8+ stdlib; Node for the browser engine.
# LINKS: M-CHECK-FACTS; M-SITE-FACTS; R-FACTS; R-SITE-FACTS; V-M-CHECK-FACTS; V-M-SITE-FACTS.
# KEYWORDS: изменение, итог, проценты, баллы, единицы.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# WARNINGS / ERRORS / CLEAN: acceptance cases with ordered, independently specified evidence.
# CONTRASTS / CONTROLS / CHANGES: vocabulary guards, scope and ownership controls.
# LinkTest: check both the facts and the full Python / JavaScript reports.
# END_MODULE_MAP
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "_link_facts", ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py")
cf = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = cf
SPEC.loader.exec_module(cf)


# START_BLOCK_ACCEPTANCE
PERMISSION = "Можно оплатить картой."
TWO_ACTIONS = "Можно оплатить картой, нужно сохранить чек."
TWO_OBJECTS = "Можно вернуть билет, нужно вернуть пропуск."
LIMIT = "Только редактор утверждает заявку. Стажёр читает замечания"
MOSCOW = "С 1 мая доставка бесплатна только в Москве."
TRAVEL = "Иван приедет 5 мая, Пётр — 6 мая."
TAX = "ООО «Альфа»\nИНН 7701234567\n\nООО «Бета»\nИНН 7809876543"

# ID, source, edit, kind, subject, evidence in source-owner order. Each is ONE warning.
WARNINGS = (
    ("1", "Цена выросла на 10%.", "Цена упала на 10%.", "direction", "направление изменения",
     ("Цена выросла на 10%", "→", "Цена упала на 10%")),
    ("2", "Мы открываем точку 2 ноября.", "Мы закрываем точку 2 ноября.", "direction", "открытие или закрытие",
     ("открываем точку 2 ноября", "→", "закрываем точку 2 ноября")),
    ("4", "Возврат возможен только с чеком.", "Возврат возможен с чеком.", "modality", "ограничение",
     ("только с чеком", "→", "Возврат возможен с чеком")),
    ("5", PERMISSION, "Нужно оплатить картой.", "modality", "степень обязательности",
     ("Можно оплатить картой", "→", "Нужно оплатить картой")),
    ("17", "Цена выросла с 10 до 15 рублей.", "Цена упала с 10 до 15 рублей.", "direction", "направление изменения",
     ("Цена выросла с 10 до 15 рублей", "→", "Цена упала с 10 до 15 рублей")),
    ("23", TRAVEL, "Иван приедет 6 мая, Пётр — 5 мая.", "date_binding", "привязка дат",
     ("Иван — 5 мая → 6 мая", "Пётр — 6 мая → 5 мая")),
    ("24", "Оплатите картой.", "Обязательно оплатите картой.", "modality", "усиление повелительной формы",
     ("Оплатите картой", "→", "Обязательно оплатите картой")),
    ("25", "Рекомендуем оплатить картой.", "Нужно оплатить картой.", "modality", "степень обязательности",
     ("Рекомендуем оплатить картой", "→", "Нужно оплатить картой")),
    ("31", "Оплата по желанию.", "Оплата обязательна.", "modality", "степень обязательности",
     ("Оплата по желанию", "→", "Оплата обязательна")),
    ("46", "Мы публикуем ведомость", "Мы не публикуем ведомость.", "inverted", "отрицание",
     ("не публикуем", "с отрицанием")),
    ("50", LIMIT, "Редактор утверждает заявку. Только стажёр читает замечания.", "modality", "ограничение",
     ("Только редактор утверждает заявку", "→", "Редактор утверждает заявку",
      "Стажёр читает замечания", "→", "Только стажёр читает замечания")),
    ("R1", TWO_ACTIONS, "Нужно оплатить картой, можно сохранить чек.", "modality", "степень обязательности",
     ("Можно оплатить картой", "→", "Нужно оплатить картой", "нужно сохранить чек", "→", "можно сохранить чек")),
    ("R3", "Поставщик обязан доставить груз.", "Поставщик вправе доставить груз.", "modality", "степень обязательности",
     ("Поставщик обязан доставить груз", "→", "Поставщик вправе доставить груз")),
    ("R5", "Если бюджет согласуют, маршруты оптимизируют.", "Маршруты оптимизируют.", "modality", "условие",
     ("Если бюджет согласуют",)),
    ("R10", MOSCOW, "С 1 мая доставка бесплатна в Москве.", "modality", "ограничение",
     ("только в Москве", "→", "бесплатна в Москве")),
    ("K25-inn", TAX, "ООО «Альфа»\nИНН 7809876543\n\nООО «Бета»\nИНН 7701234567", "tax_binding", "привязка ИНН",
     ("ООО «Альфа»", "7701234567 → 7809876543", "ООО «Бета»", "7809876543 → 7701234567")),
    ("A63-swap", TWO_OBJECTS, "Нужно вернуть билет, можно вернуть пропуск.", "modality", "степень обязательности",
     ("Можно вернуть билет", "→", "Нужно вернуть билет", "нужно вернуть пропуск", "→", "можно вернуть пропуск")),
)
ERRORS = (
    ("10", "Иван получил 100 рублей, Пётр 200 рублей.", "Пётр получил 100 рублей, Иван 200 рублей.",
     (("swap", "привязка", "100 рублей", "иван", "петр"), ("swap", "привязка", "200 рублей", "петр", "иван"))),
    ("D2", "А. С. Пушкин написал это.", "Автор написал это.", (("lost", "имя или название", "А. С. Пушкин"),)),
    ("D9", "Он не ел суп.", "Он ел суп.", (("inverted", "отрицание", "не ел", "без отрицания"),)),
    ("D9-control", "Он не пил.", "Он пил.", (("inverted", "отрицание", "не пил", "без отрицания"),)),
    ("D13", "Иван Петров приехал.", "Пётр Иванов приехал.", (("changed", "имя", "Иван Петров", "→", "Пётр Иванов"),)),
)
CLEAN = (
    ("12", "Цена выросла на 10%.", "Цена подросла на 10%."),
    ("16", "Цена не выросла на 10%.", "Цена не выросла на 10%."),
    ("18", "Цена выросла на 10%, спрос упал на 5%.", "Спрос упал на 5%, цена выросла на 10%."),
    ("30", "Директор уволил менеджера.", "Менеджер уволен директором."),
    ("47", "Мы публикуем ведомость", "Мы публикуем ведомость."),
    ("51", LIMIT, LIMIT + "."),
    ("53", "[Правила](https://example.org/r); [Тарифы](https://example.org/t)",
     "[Тарифы](https://example.org/t); [Правила](https://example.org/r)"),
    ("55", "По словам Анны, склад закрыт. По словам Ирины, касса открыта",
     "По словам Ирины, касса открыта. По словам Анны, склад закрыт."),
    ("59", "Напишите, пожалуйста, можно ли отложить выпуск", "Пожалуйста, напишите, можно ли отложить выпуск"),
    ("R1-safe", TWO_ACTIONS, "Нужно сохранить чек, можно оплатить картой."),
    ("R2-safe", "Нельзя хранить пароль в открытом виде.", "В открытом виде хранить пароль нельзя."),
    ("R3-safe", "Поставщик обязан доставить груз.", "Доставить груз обязан поставщик."),
    ("R4-safe", "Заявка принята, если есть чек.", "Если есть чек, заявка принята."),
    ("R5-safe", "Если бюджет согласуют, маршруты оптимизируют.", "Маршруты оптимизируют, если бюджет согласуют."),
    ("R10-safe", MOSCOW, "Только в Москве доставка бесплатна с 1 мая."),
    ("D14", PERMISSION, "Оплата картой разрешена."),
    ("K25-order", TAX, "ООО «Бета»\nИНН 7809876543\n\nООО «Альфа»\nИНН 7701234567"),
    ("A63-safe", TWO_OBJECTS, "Нужно вернуть пропуск, можно вернуть билет."),
    ("A63-same", TWO_OBJECTS, TWO_OBJECTS),
)
# END_BLOCK_ACCEPTANCE


# START_BLOCK_CONTROLS
# Before extending either direction vocabulary: synonyms, equal anchors, perspective,
# negated predicates, polysemy, and reordering complete facts rather than their values.
CONTRASTS = (
    ("Цена выросла на 7%.", "Цена увеличилась на 7%."),
    ("Стоимость упала на 7%.", "Стоимость снизилась на 7%."),
    ("Спрос вырос на 5%.", "Спрос поднялся на 5%."),
    ("Продажи упали на 3,5%.", "Продажи сократились на 3,5%."),
    ("Выручка выросла с 10 до 15 рублей.", "Выручка повысилась с 10 до 15 рублей."),
    ("Расходы снизились с 50 до 40 рублей.", "Расходы упали с 50 до 40 рублей."),
    ("Доля выросла до 6%.", "Доля поднялась до 6%."),
    ("Ставка упала до 12%.", "Ставка снизилась до 12%."),
    ("Тариф увеличили на 4%.", "Тариф повысили на 4%."),
    ("В мае доход вырос на 11%.", "Доход в мае вырос на 11%."),
    ("В июне спрос не вырос на 2%.", "Спрос в июне не вырос на 2%."),
    ("Цена выросла, спрос упал.", "Спрос упал, цена выросла."),
    ("Цена выросла на 9%, спрос упал на 9%.", "Спрос упал на 9%, цена выросла на 9%."),
    ("Курс упал на 3%, затем вырос на 2%.", "Курс снизился на 3%, а затем поднялся на 2%."),
    ("Мы продали 5 билетов.", "Клиент купил 5 билетов."),
    ("Вода поднялась на 5 см.", "Уровень воды вырос на 5 см."),
    ("Мы открываем магазин 4 мая.", "4 мая мы открываем магазин."),
    ("Закрываем филиал 10 апреля.", "10 апреля закрываем филиал."),
    ("Мы открыли точку и закрыли склад.", "Мы закрыли склад и открыли точку."),
    ("Открыли офис, закрыли кассу.", "Закрыли кассу, открыли офис."),
    ("Магазин открыт с 8 до 19.", "С 8 до 19 магазин открыт."),
    ("Кафе закрыто до субботы.", "До субботы кафе закрыто."),
    ("Пункт не закрываем.", "Не закрываем пункт."),
    ("Дверь закрыли, окно открыли.", "Окно открыли, дверь закрыли."),
    ("Мы закрыли глаза на опечатку.", "На опечатку мы закрыли глаза."),
    ("Вопрос о сроках открыт.", "Вопрос о сроках пока открыт."),
    ("Откройте книгу на странице 5.", "На странице 5 откройте книгу."),
    ("Он открыл счёт в банке.", "В банке он открыл счёт."),
    ("Мы закрыли сделку в среду.", "В среду мы закрыли сделку."),
    ("Точку закроют 2 мая и откроют 3 мая.", "2 мая точку закроют, а 3 мая откроют."),
)
CONTROLS = (
    ("Вы вправе запросить отчёт.", "Запросить отчёт вы вправе."),
    ("Вряд ли деньги вернут.", "Деньги вряд ли вернут."),
    ("Курить запрещено.", "Запрещено курить."),
    ("Можно внести платёж.", "Внести платёж разрешено."),
    ("Оплата картой разрешена.", PERMISSION),
    ("Мы рекомендуем проверить адрес.", "Проверить адрес мы рекомендуем."),
    ("Нужно показать паспорт.", "Надо показать паспорт."),
    ("Обязательно проверьте адрес.", "Адрес обязательно проверьте."),
    ("Сотрудник не обязан подавать заявку.", "Подавать заявку сотрудник не обязан."),
    ("Сотрудник обязан не разглашать тайну.", "Не разглашать тайну обязан сотрудник."),
    ("Возможно, деньги вернут.", "Деньги, возможно, вернут."),
    (TWO_OBJECTS, "Пропуск нужно вернуть, билет можно вернуть."),
    (LIMIT, "Стажёр читает замечания. Только редактор утверждает заявку."),
    ("Отчёт доступен только с паролем.", "Только с паролем доступен отчёт."),
    ("Он не только ел, но и пил.", "Он ел и пил."),
    ("Я уточню, не ел ли ребёнок.", "Я уточню, ел ли ребёнок."),
    ("Ел ли он суп?", "Не ел ли он суп?"),
    ("Он не ел суп.", "Он не ел суп."),
    ("Они не взяли форму, но взяли шарф.", "Шарф взяли, но форму они не взяли."),
    ("Он не ел кашу, но ел суп.", "Суп ел, а кашу он не ел."),
    ("А. С. Пушкин написал это.", "Об этом написал А.С.Пушкин."),
    ("Иван Петров приехал.", "Мы встретили Ивана Петрова."),
    ("Пётр Иванов приехал.", "Приехал Петр Иванов."),
    ("Иван Петров получил письмо.", "Петров Иван получил письмо."),
    ("Спросили Ивана Петрова.", "Спросили Петрова Ивана."),
    ("Павлу Иванову сообщили.", "Иванову Павлу сообщили."),
    ("План А. Магазин открыт.", "План А. Торговая точка открыта."),
    ("Поэт А. С. Пушкин приехал.", "Приехал поэт Пушкин А.С."),
    ("Мы доверяем Павлу Петрову.", "Павел Петров пользуется нашим доверием."),
    ("Павел и Мария получили ключи.", "Мария и Павел получили ключи."),
    ("А. П. Чехов выступил. М. Ю. Лермонтов ответил.", "М. Ю. Лермонтов ответил. А. П. Чехов выступил."),
    ("Можете принести бланк.", "Можно принести бланк."),
    ("Можно вынести папку, нельзя вынести архив.", "Архив вынести нельзя, папку вынести можно."),
    ("Открыли торговую точку, закрыли склад.", "Закрыли склад, открыли торговую точку."),
    ("Он не только ел суп, но и пил чай.", "Он ел суп и пил чай."),
    (TRAVEL, "Пётр — 6 мая, Иван приедет 5 мая."),
    ("Иван — 5 мая, Пётр — 5 мая.", "Пётр — 5 мая, Иван — 5 мая."),
    ("Иван — 5 мая, Иван — 6 мая.", "Иван — 6 мая, Иван — 5 мая."),
    ("Иван Петров — 5 мая, Павел Петров — 6 мая.", "Павел Петров — 6 мая, Иван Петров — 5 мая."),
    ("В. И. Петров — 1 марта, Е. С. Петров — 2 марта.", "Е.С. Петров — 2 марта, В.И. Петров — 1 марта."),
    ("АО «Снег»\nБИК 001234567\n\nАО «Лёд»\nБИК 003456789", "АО «Лёд»\nБИК 003456789\n\nАО «Снег»\nБИК 001234567"),
    ("Марине выдали 18 бланков, а Лидии оставили 12.", "Лидии оставили 12 бланков, а Марине выдали 18."),
    ("Напишите, какие пункты можно отложить", "Уточните, какие пункты можно отложить"),
    ("США ввели санкции.", "США ввели санкции!"),
    ("Проценты по ст. 395 ГК РФ и убытки по ст. 15 ГК РФ.", "Убытки по ст. 15 ГК РФ и проценты по ст. 395 ГК РФ."),
)

# Each transition also runs in reverse. The modal and its object must be real snippets.
CHANGES = (
    ("Клиент вправе запросить копию", "Клиент обязан запросить копию", "modality"),
    ("Вряд ли вернут деньги", "Деньги вернут", "modality"),
    ("Вряд ли продают билеты", "Билеты продают", "modality"),
    ("Входить запрещено", "Входить разрешено", "modality"),
    ("Разрешено подписать акт", "Рекомендуем подписать акт", "modality"),
    ("Нужно согласовать смету", "Рекомендуем согласовать смету", "modality"),
    ("Можно оплатить картой", "Оплата картой обязательна", "modality"),
    ("Можно вернуть стоимость билета", "Нужно вернуть стоимость билета", "modality"),
    ("Сотрудник не обязан платить", "Сотрудник обязан не платить", "modality"),
    ("Проверьте адрес", "Обязательно проверьте адрес", "modality"),
    ("Проверьте данные на сайте", "Обязательно проверьте данные на сайте", "modality"),
    ("Не только мастер читает отчёт", "Только мастер читает отчёт", "modality"),
    ("Только мастер читает отчёт", "Мастер читает только отчёт", "modality"),
    ("Мы открыли торговую точку 2 июня", "Мы закрыли торговую точку 2 июня", "direction"),
    ("Выручка снизилась на 4,5%", "Выручка выросла на 4,5%", "direction"),
    ("Закроем магазин 3 мая", "Откроем магазин 3 мая", "direction"),
)
SWAPS = (
    ("Не продают чай, продают кофе.", "Продают чай, не продают кофе.", "inverted",
     ("Не продают чай", "→", "Продают чай", "продают кофе", "→", "не продают кофе")),
    ("Они не взяли форму, но взяли шарф.", "Они взяли форму, но не взяли шарф.", "inverted",
     ("Они не взяли форму", "→", "Они взяли форму", "взяли шарф", "→", "не взяли шарф")),
    ("Он не ел кашу, но ел суп.", "Он ел кашу, но не ел суп.", "inverted",
     ("Он не ел кашу", "→", "Он ел кашу", "ел суп", "→", "не ел суп")),
    ("Можно вынести папку, нельзя вынести архив.", "Нельзя вынести папку, можно вынести архив.", "modality",
     ("Можно вынести папку", "→", "Нельзя вынести папку", "нельзя вынести архив", "→", "можно вынести архив")),
    ("Можете вернуть билет, должны вернуть карту.", "Должны вернуть билет, можете вернуть карту.", "modality",
     ("Можете вернуть билет", "→", "Должны вернуть билет", "должны вернуть карту", "→", "можете вернуть карту")),
    ("Можно забрать печать, нужно забрать папку.", "Нужно забрать печать, можно забрать папку.", "modality",
     ("Можно забрать печать", "→", "Нужно забрать печать", "нужно забрать папку", "→", "можно забрать папку")),
    ("Можно выдать справку; надо выдать выписку.", "Выписку можно выдать; справку надо выдать.", "modality",
     ("Можно выдать справку", "→", "справку надо выдать", "надо выдать выписку", "→", "Выписку можно выдать")),
    ("Иван Петров — 5 мая, Павел Петров — 6 мая.", "Иван Петров — 6 мая, Павел Петров — 5 мая.", "date_binding",
     ("Иван Петров — 5 мая → 6 мая", "Павел Петров — 6 мая → 5 мая")),
    ("В. И. Петров — 1 марта, Е. С. Петров — 2 марта.", "В.И. Петров — 2 марта, Е.С. Петров — 1 марта.", "date_binding",
     ("В. И. Петров — 1 марта → 2 марта", "Е. С. Петров — 2 марта → 1 марта")),
    ("Иван — 5 мая, Иван — 7 мая, Пётр — 6 мая.", "Иван — 7 мая, Пётр — 5 мая, Иван — 6 мая.", "date_binding",
     ("Иван — 5 мая → 6 мая", "Пётр — 6 мая → 5 мая")),
    ("Иван приедет 5 мая и Пётр приедет 6 мая.", "Иван приедет 6 мая и Пётр приедет 5 мая.", "date_binding",
     ("Иван — 5 мая → 6 мая", "Пётр — 6 мая → 5 мая")),
    ("\U0001f4c5 Анна — 3 июня, Ирина — 9 июня.", "\U0001f4c5 Ирина — 3 июня, Анна — 9 июня.", "date_binding",
     ("Анна — 3 июня → 9 июня", "Ирина — 9 июня → 3 июня")),
    ("\U0001f4c6\r\nАнна — 01.04.2026, Елена — 02.04.2026.", "\U0001f4c6\r\nЕлена — 01.04.2026, Анна — 02.04.2026.",
     "date_binding", ("Анна — 01.04.2026 → 02.04.2026", "Елена — 02.04.2026 → 01.04.2026")),
    ('АО «Берег», ИНН 0000000001\nООО «Лес», ИНН 0000000002',
     'АО "Берег", ИНН 0000000002\nООО "Лес", ИНН 0000000001', "tax_binding",
     ("АО «Берег»", "0000000001 → 0000000002", "ООО «Лес»", "0000000002 → 0000000001")),
    ("АО «Снег»\r\nИНН: 0012345678\r\n\r\nАО «Лёд»\r\nИНН: 0012345679",
     "АО «Лёд»\r\nИНН: 0012345678\r\n\r\nАО «Снег»\r\nИНН: 0012345679", "tax_binding",
     ("АО «Снег»", "0012345678 → 0012345679", "АО «Лёд»", "0012345679 → 0012345678")),
)
# These are not assertions that the edit preserves meaning. There is not enough
# evidence for this *specific* inference, e.g. the same digit alone is no owner.
LIMITS = (
    ("Цена выросла на 10%.", "Спрос упал на 10%.", "direction"),
    ("Стоимость выросла на 5%.", "Стоимость упала на 6%.", "direction"),
    ("Открываем офис в мае.", "Закрываем склад в мае.", "direction"),
    ("Открыли глаза.", "Закрыли глаза.", "direction"),
    ("Вопрос открыт.", "Вопрос закрыт.", "direction"),
    ("Магазин открыл счёт.", "Магазин закрыл счёт.", "direction"),
    ("Офис открыл доступ к архиву.", "Офис закрыл доступ к архиву.", "direction"),
    ("Пункт меню открыли.", "Пункт меню закрыли.", "direction"),
    ("Откройте пункт меню.", "Закройте пункт меню.", "direction"),
    ("Поставщик вправе вернуть груз.", "Поставщик обязан вернуть договор.", "modality"),
    ("Клиент обязан вернуть груз.", "Клиент вправе принять груз.", "modality"),
    ("Нужно проверить чек.", "Рекомендуем исправить чек.", "modality"),
    ("Вряд ли заберут книгу.", "Книгу вернут.", "modality"),
    ("Иван и Пётр — 5 мая, Анна — 6 мая.", "Иван и Пётр — 6 мая, Анна — 5 мая.", "date_binding"),
    ("ООО «Море» | ООО «Город»\nИНН 1234567890 | ИНН 1234567891",
     "ООО «Море» | ООО «Город»\nИНН 1234567891 | ИНН 1234567890", "tax_binding"),
    ("АО «Снег»\nБИК 001234567\n\nАО «Лёд»\nБИК 003456789",
     "АО «Снег»\nБИК 003456789\n\nАО «Лёд»\nБИК 001234567", "tax_binding"),
)
# END_BLOCK_CONTROLS


def repeated_pair():
    # One change among many intact links, including a non-BMP character and CRLF.
    head = "\U0001f4cb\r\n"
    return (head + (TWO_OBJECTS + "\n") * 1400 + TWO_OBJECTS,
            head + "Нужно вернуть пропуск, можно вернуть билет.\n" * 1400 + "Нужно вернуть билет, можно вернуть пропуск.")


COMMAND_DIRECTIONS = (
    ("Сверните схему.", "Обязательно сверните схему.", "усиление"),
    ("Обязательно сверните схему.", "Сверните схему.", "ослабление"),
    ("Обязательно сверните схему. Закройте шкаф.", "Сверните схему. Обязательно закройте шкаф.", "изменение"),
    ("Сверните схему. Обязательно закройте шкаф.", "Обязательно сверните схему. Закройте шкаф.", "изменение"),
)


def literal_next_to_instruction():
    literal = "Прочитайте слово «обязательно» на доске."
    plain = "Прочитайте слово на доске."
    command = "Обязательно прочитайте слово на доске."
    for before, after in ((literal + "\n" + command, literal + "\n" + plain),
                          (command + "\n" + literal, plain + "\n" + literal)):
        yield before, after, "ослабление"
        yield after, before, "усиление"


# R-FACTS.percent-meaning: same digits, different reference or unit.
# The digit is repeated; the first unit need not be.
SCALE_REPEATS = (
    ("Оценка: 13 баллов. Номер 13.", "Оценка: 13 баллов.", "13"),
    ("Рост на 1,5 п. п. Номер 1,5.", "Рост на 1,5 п. п.", "1,5"),
    ("Скидка 8%. Номер 8.", "Скидка 8%.", "8"),
)
INDEPENDENT_LIMIT = ("Доля выросла на 10%. Скидка до 10%.", "Доля выросла до 10%. Скидка 10%.")

PERCENT_ROLES = (
    ("Продажи: рост на 10%", "Продажи: рост до 10%"),
    ("Доля выросла на 80%", "Доля выросла до 80%"),
    ("Ставка снизилась на 1,5 процента", "Ставка упала до 1.50\u202f%"),
    ("Число отказов сократилось до 12%", "Число отказов сократилось на 12 %"),
    ("Рост на 7%", "Рост до 7%"),
)
PERCENT_UNITS = (
    ("в баллах — 80", "80%"),
    ("в процентах: 2", "2 п.п."),
    ("80 баллов", "80%"), ("2 процента", "2 процентных пункта"),
    ("1 п.п.", "1 %"), ("3,5 процентного пункта", "3.50 процента"),
)
PERCENT_CONTROLS = (
    ("Пятипроцентный рост.", "Рост на 5%."),
    ("Доля сдавших — 80%. Оценка в баллах — 80.", "Доля сдавших в процентах — 80. Оценка — 80 баллов."),
    ("Продажи: рост на 10%. Доля отказов выросла до 10%.", "Продажи выросли на 10%. Доля отказов: рост до 10%."),
    ("Оценка в баллах: 75.", "Оценка — 75 баллов."),
    ("Динамика в процентных пунктах — 7.", "Динамика — 7 п. п."),
    ("Доля в процентах: 30.", "Доля — 30%."),
    ("Статус: рост на 10%. Доля: рост до 10%.", "Доля: рост до 10%. Статус: рост на 10%."),
    ("См. ст. 2 п.п. 1–3.", "См. ст. 2, п.п. 1–3."),
    ("В статье 5 п. п. 1 и 4 отменены.", "В статье 5 пункты 1 и 4 отменены."),
    ("Доля рынка выросла на 2 п.п. 1 мая.", "Доля рынка выросла на 2 процентных пункта 1 мая."),
    ("Больше девяноста баллов набрали четверо, меньше — пятеро.",
     "Больше 90 баллов набрали 4, меньше — 5."),
    ("Доля брака снизилась на 10%, доля возвратов — до 10%.",
     "Доля возвратов снизилась до 10%, доля брака — на 10%."),
    ("Ставка выросла на 5 процентных пунктов.", "Ставка выросла на 5 п. п."),
    ("Доля выросла на 2 п.п.", "Доля выросла на 2 п.\u00a0п."),
    ("Доля выросла на 3%.", "Доля поднялась на 3 процента."),
    ("Доля выросла с 10% до 12%.", "Доля увеличилась с 10 % до 12 %."),
)


def percent_pairs():
    for src, dst in PERCENT_ROLES:
        for left, right in ((src, dst), (dst, src)):
            yield left + ".", right + ".", "hedge", left, right
            # Do not pair repeated figures by occurrence order.
            anchor = "Брак снизился на 80%."
            yield left + ". " + anchor, anchor + " " + right + ".", "hedge", left, right
    for src, dst in PERCENT_UNITS:
        for left, right in ((src, dst), (dst, src)):
            for prefix in ("Итог: ", "Длина — 80 км. Итог: "):
                yield prefix + left, prefix + right, "unit", left, right


def link_pairs():
    yield INDEPENDENT_LIMIT
    for before, after, _ in SCALE_REPEATS:
        yield before, after
    for before, after, *_ in percent_pairs():
        yield before, after
    for pair in PERCENT_CONTROLS:
        yield pair
        yield pair[::-1]
    for before, after, _ in literal_next_to_instruction():
        yield before, after
    for before, after, _ in COMMAND_DIRECTIONS:
        yield before, after
    for _, before, after, *_ in WARNINGS + ERRORS + CLEAN:
        yield before, after
    yield from CONTRASTS + CONTROLS
    for before, after, _ in CHANGES:
        yield before, after
        yield after, before
    for before, after, *_ in SWAPS + LIMITS:
        yield before, after
    yield "Пушкин А. С. написал это.", "Автор написал это."
    yield "А. П. Чехов приехал.", "А. С. Чехов приехал."
    yield "А. С. Пушкин написал это.", "Пётр Иванов написал это."
    yield "У нас есть ключи.", "У нас нет ключей."
    yield "Он может опоздать. " + PERMISSION, "Он опоздает. Оплата картой разрешена."
    yield "Можно убрать пункт.", "Нужно сохранить пункт."
    yield repeated_pair()


class LinkTest(unittest.TestCase):
    def assert_evidence(self, item, kind, words):
        self.assertEqual(item["kind"], kind)
        tail = item["detail"]
        for word in words:
            self.assertIn(word, tail, item)
            tail = tail.partition(word)[2]

    def one_check(self, before, after):
        result = cf.compare(before, after)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["service"], [])
        self.assertEqual(len(result["checks"]), 1, result)
        return result["checks"][0]

    def test_acceptance(self):
        expected = ("1 2 4 5 10 12 16 17 18 23 24 25 30 31 46 47 50 51 53 55 59 R1 R1-safe R2-safe R3 R3-safe "
                    "R4-safe R5 R5-safe R10 R10-safe D2 D9 D9-control D13 D14 K25-inn K25-order A63-swap A63-safe A63-same")
        self.assertCountEqual([row[0] for row in WARNINGS + ERRORS + CLEAN], expected.split())
        for key, before, after, kind, what, words in WARNINGS:
            with self.subTest(key=key):
                item = self.one_check(before, after)
                self.assert_evidence(item, kind, words)
                self.assertEqual(item["what"], what)
        for key, before, after, errors in ERRORS:
            with self.subTest(key=key):
                r = cf.compare(before, after)
                self.assertEqual((r["checks"], r["service"]), ([], []))
                self.assertEqual(len(r["errors"]), len(errors), r)
                for item, (kind, what, *words) in zip(r["errors"], errors):
                    self.assert_evidence(item, kind, words)
                    self.assertEqual(item["what"], what)
        for key, before, after in CLEAN:
            with self.subTest(key=key):
                r = cf.compare(before, after)
                self.assertEqual((r["errors"], r["checks"], r["service"]), ([], [], []))

    def test_scale_counts_and_independent_limit(self):
        for before, after, value in SCALE_REPEATS:
            with self.subTest(before=before, after=after):
                signal = self.one_check(before, after)
                self.assertEqual(signal, {"kind": "fewer", "what": "число",
                                          "detail": value + " встречается реже (2 → 1)"})
        report = cf.compare(*INDEPENDENT_LIMIT)
        self.assertEqual(report["errors"], [])
        self.assertCountEqual([item["what"] for item in report["checks"]], ["изменение или итог", "оговорка"])

    def test_percent_meaning(self):
        for before, after, kind, src, dst in percent_pairs():
            with self.subTest(before=before, after=after):
                if kind == "unit":
                    report = cf.compare(before, after)
                    self.assertEqual(report["checks"], [])
                    self.assertEqual(report["service"], [])
                    self.assertEqual(len(report["errors"]), 1, report)
                    self.assert_evidence(report["errors"][0], "unit", (src, "→", dst))
                else:
                    signal = self.one_check(before, after)
                    self.assertEqual(signal["what"], "изменение или итог")
                    self.assert_evidence(signal, "hedge", (src, "→", dst))
        for pair in PERCENT_CONTROLS:
            for before, after in (pair, pair[::-1]):
                with self.subTest(before=before, after=after):
                    r = cf.compare(before, after)
                    self.assertEqual((r["errors"], r["checks"], r["service"]), ([], [], []))

    def test_command_direction(self):
        for before, after, label in COMMAND_DIRECTIONS:
            with self.subTest(label=label, before=before):
                item = self.one_check(before, after)
                self.assertEqual(item["what"], label + " повелительной формы")
                src, dst = (s.rstrip(".").split(". ") for s in (before, after))
                self.assertEqual(item["kind"], "modality")
                self.assertEqual(item["detail"], "; ".join("«%s» → «%s»" % p for p in zip(src, dst)))

    def test_quoted_mention_does_not_hide_actual_command_change(self):
        for before, after, direction in literal_next_to_instruction():
            with self.subTest(before=before, after=after):
                signal = self.one_check(before, after)
                self.assertEqual((signal["kind"], signal["what"]),
                                 ("modality", direction + " повелительной формы"))

    def test_safe_contrasts(self):
        self.assertGreaterEqual(len(set(CONTRASTS)), 30)
        for before, after in CONTRASTS + CONTROLS:
            with self.subTest(before=before, after=after):
                r = cf.compare(before, after)
                self.assertEqual((r["errors"], r["checks"], r["service"]), ([], [], []))

    def test_direction_and_owners(self):
        for src, edit, kind in CHANGES:
            for before, after in ((src, edit), (edit, src)):
                with self.subTest(before=before, after=after):
                    self.assert_evidence(self.one_check(before, after), kind, (before, "→", after))
        for before, after, kind, evidence in SWAPS:
            with self.subTest(before=before, after=after):
                self.assert_evidence(self.one_check(before, after), kind, evidence)

    def test_many_unchanged_links_do_not_mask_one_exchange(self):
        line = self.one_check(*repeated_pair())
        self.assert_evidence(line, "modality", ("Можно вернуть билет", "→", "Нужно вернуть билет",
                                                "нужно вернуть пропуск", "→", "можно вернуть пропуск"))
        self.assertEqual(line["detail"].count("→"), 2)

    def test_ambiguous_anchors(self):
        for before, after, kind in LIMITS:
            with self.subTest(before=before, after=after):
                r = cf.compare(before, after)
                self.assertNotIn(kind, [item["kind"] for item in r["checks"] + r["errors"]], r)
        self.assertFalse(cf.compare("Напишите, что именно можно отложить", "Напишите, что можно отложить")["errors"])

    def test_preserved_guards(self):
        self.assertEqual(cf.compare("А.С. Пушкин", "А.С. Пушкин")["counts"]["name"], 1)
        self.assertEqual(cf.compare("Он не ел.", "Он не ел.")["counts"]["negation"], 1)
        self.assert_evidence(self.one_check("Он ел.", "Он не ел."), "inverted", ("не ел", "с отрицанием"))
        self.assert_evidence(self.one_check("Предоплата не требуется.", "Предоплата обязательна."),
                             "negation", ("не требуется",))
        self.assert_evidence(self.one_check("Он может опоздать. " + PERMISSION, "Он опоздает. Оплата картой разрешена."),
                             "modality", ("может",))
        self.assert_evidence(self.one_check("Можно убрать пункт.", "Нужно сохранить пункт."),
                             "modality", ("можно",))
        for before, after, kind, word in (
            ("Пушкин А. С. написал это.", "Автор написал это.", "lost", "Пушкин А. С."),
            ("А. П. Чехов приехал.", "А. С. Чехов приехал.", "changed", "А. С. Чехов"),
            ("А. С. Пушкин написал это.", "Пётр Иванов написал это.", "changed", "Пётр Иванов"),
            (TRAVEL, "Иван приедет 6 мая, второй участник — 5 мая.", "lost", "Пётр"),
            ("Экскурсию ведёт Мария.", "Экскурсию ведёт Марина.", "lost", "Мария"),
            ("Курить нельзя.", "Курить можно.", "inverted", "нельзя"),
            ("Он не ел ли суп?", "Он ел суп.", "inverted", "не ел"),
            ("Марине выдали 18 бланков, а Лидии оставили 12.", "Марине выдали 12 бланков, а Лидии оставили 18.",
             "swap", "18"),
        ):
            with self.subTest(before=before, after=after):
                r = cf.compare(before, after)
                self.assertTrue(any(e["kind"] == kind and word in e["detail"] for e in r["errors"]), r)
                self.assertNotIn("date_binding", [c["kind"] for c in r["checks"]])

    def test_json_and_exit_status(self):
        # Only file reads are substituted: exercise main's JSON and return-code paths.
        for before, after, status, kinds in (
            (TWO_OBJECTS, "Нужно вернуть билет, можно вернуть пропуск.", 0, ["modality"]),
            (TWO_OBJECTS, "Нужно вернуть пропуск, можно вернуть билет.", 0, []),
            ("Иван Петров приехал.", "Пётр Иванов приехал.", 1, ["changed"]),
        ):
            with self.subTest(before=before, after=after):
                stdout = io.StringIO()
                with patch.object(cf, "_read", side_effect=(before, after)), contextlib.redirect_stdout(stdout):
                    self.assertEqual(cf.main(["--json", "до.txt", "после.txt"]), status)
                data = json.loads(stdout.getvalue())
                self.assertEqual(set(data), {"errors", "checks", "service", "counts", "receipt", "receipt_hint"})
                self.assertEqual([x["kind"] for x in data["errors"] + data["checks"]], kinds)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cf.main(["-", "-"]), 2)

    def test_site_parity(self):
        node = shutil.which("node")
        if not node:
            if os.environ.get("REQUIRE_NODE") == "1":
                self.fail("node is missing while REQUIRE_NODE=1")
            self.skipTest("node is missing")
        pairs = list(link_pairs())
        script = """
const cf = require('./site/check/facts.js');
const pairs = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(pairs.map(([b, a]) => {
    const r = cf.compare(b, a);
    return [r, cf.render(r), cf.receipt(r), cf.receipt_hint(r)];
})));
"""
        run = subprocess.run([node, "-e", script], input=json.dumps(pairs, ensure_ascii=False),
                             cwd=ROOT, encoding="utf-8", capture_output=True, check=True, timeout=60)
        results = json.loads(run.stdout)
        self.assertEqual(len(results), len(pairs))
        for (before, after), actual in zip(pairs, results):
            with self.subTest(before=before, after=after):
                r = cf.compare(before, after)
                self.assertEqual(actual, [r, cf.render(r), cf.receipt(r), cf.receipt_hint(r)])


if __name__ == "__main__":
    unittest.main()
