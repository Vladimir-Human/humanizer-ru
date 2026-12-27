"""Public article preflight: explicit ranks, verbatim speech and named participants."""
import json
from pathlib import Path
import runpy
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
JS = ROOT / "site" / "check" / "facts.js"
NODE = """
const fs = require('node:fs'), engine = require(process.argv[1]);
const pairs = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(pairs.map(([a,b]) => engine.compare(a,b))));
"""


def cases():
    for intro, full, other in (
        ("Ждём Ивана Петровича Смирнова", "Иван Петрович Смирнов", "Иван Петрович Орлов"),
        ("Передали письмо Светлане Ивановне Петровой", "Светлана Ивановна Петрова", "Светлана Ивановна Крылова"),
    ):
        repeated = f"{intro}. {full.rsplit(' ', 1)[0]} ждёт решения."
        yield "same-person", repeated, full + " ждёт решения.", "clean"
        yield "surname-replaced", repeated, other + " ждёт решения.", "имя или название"
    for unit in ("метрах", "километрах", "вёрстах"):
        for value in (8, 25):
            first = f"Мост {unit} в {value} отсюда."
            second = f"Мост в {value} {unit} отсюда."
            yield "distance", first, second, "clean"
            yield "distance-back", second, first, "clean"
            yield "distance-unit", first, f"Мост в {value} см отсюда.", "единица"
    yield "scheduled-race", "Старт на 100 метров в 9.", "Старт на 100 метров в 11.", "число"
    for full in ("Анна Воронова и Марина Лескова", "Анна Борисовна Воронова и Марина Игоревна Лескова",
                 "Анной Борисовной Вороновой и Мариной Игоревной Лесковой"):
        prefix = "Говорили с " if full.startswith("Анной") else "Протокол подписали "
        before = prefix + full + "."
        after = before.replace("Воронов", "X").replace("Лесков", "Воронов").replace("X", "Лесков")
        yield "surname-swap", before, after, "имя"
        yield "intact-order", before, prefix + " и ".join(reversed(full.split(" и "))) + ".", "clean"
    start = "Шаг 5: закрепить кабель.\nШаг 9: закрыть крышку."
    for decorated in (start.replace(".", "!"), start.replace("кабель", "*кабель*").replace("крышку", "*крышку*")):
        yield "styling", start, decorated, "clean"
        yield "swap-styling", start, decorated.translate(str.maketrans("59", "95")), "номер шага"
    direct = '«Проект "Ветер" руководит рабочим на объекте», — сказала Ирина.'
    nested = direct.replace("«", '"').replace("»", '"').replace("—", "-")
    yield "nested-quote", nested, direct, "clean"
    yield "speech-inflection", nested, direct.replace("рабочим", "рабочими"), "speech-check"
    yield "plain-to-speech", "Инженер руководит рабочим на объекте.", "«Инженер руководит рабочими на объекте», — сказала Ирина.", "speech-check"
    races = "Забег на 60 метров в 09:15. Забег на 80 метров в 12:45."
    altered = races.replace("09:15", "X").replace("12:45", "09:15").replace("X", "12:45")
    yield "race-time", races, altered, "clock-swap"
    yield "race-time-back", altered, races, "clock-swap"
    yield "race-order", races, ". ".join(reversed(races[:-1].split(". "))) + ".", "clean"
    yield "race-repeat", races + " " + races, altered + " " + races, "clock-swap"
    for amount in ("сто", "двести", "100"):
        yield "time-not-distance", f"Заплыв на {amount} метров в 16.", f"Заплыв на {amount} метров. До старта 16 метров.", "единица"
    for noun in ("Шаг", "Этап"):
        for dash in ("—", "–"):
            a = f"{noun} третий {dash} сверьте деталь."
            b = a.replace("третий", "девятый")
            yield "dash", a, b, "число"
            yield "dash-back", b, a, "число"
        for mark in ("**", "__", "  ##\u00a0"):
            close = mark if mark in ("**", "__") else ""
            title = f"{mark}{noun} третий:{close} Снимите крышку.\n{mark}{noun} четвёртый:{close} Закройте кран."
            swapped = title.replace("третий", "X").replace("четвёртый", "третий").replace("X", "четвёртый")
            yield "marked-swap", title, swapped, "номер " + noun.lower() + "а"
            yield "marked-change", title, title.replace("третий", "девятый"), "число"
            yield "marked-only", title, title.replace(mark, ""), "clean"
        plain = f"{noun} 1. Возьмите ключ.\n{noun} 2. Откройте дверь."
        for style in ("**", "__"):
            marked = (f"{style}{noun} 1.{style} {style}Возьмите{style} ключ.\n"
                      f"{style}{noun} 2.{style} Откройте дверь.")
            changed = plain.replace("2.", "4.")
            swapped = plain.replace("1.", "3.").replace("2.", "1.").replace("3.", "2.")
            for left, right in ((plain, marked), (marked, plain)):
                yield "rank-markup", left, right, "clean"
            for value in (changed, swapped):
                yield "rank-change", marked, value, "номер " + noun.lower() + "а"
                yield "rank-change-back", value, marked, "номер " + noun.lower() + "а"
            yield "real-quantity", marked, plain.replace("ключ.", "7 ключей."), "число"
    for head, order, act in (("Шаг", "второй", "откройте журнал"),
                             ("Этап", "четвёртый", "проверка креплений")):
        heading = f"{head} {order}: {act}."
        old_form = f"{order.capitalize()} {head.lower()}: {act}."
        yield "restatement", heading, old_form, "clean"
        yield "restatement-reverse", old_form, heading, "clean"
        yield "changed", heading, heading.replace(order, "девятый"), "число"
        yield "rank-lost", heading, f"{head}: {act}.", "число"
        yield "rank-added", f"{head}: {act}.", heading, "число"
        yield "head-changed", heading, heading.replace(head, "Шаг" if head == "Этап" else "Этап"), "число"
    rows = [
        ("format", "# Этап\u00a0ТРЕТИЙ: сверка.", "# Третий этап: сверка.", "clean"),
        ("arabic", "Шаг второй: получите ключ.", "Шаг 2: получите ключ.", "clean"),
        ("binding", "Шаг первый: собрать.\nШаг второй: отвезти.",
         "Шаг второй: собрать.\nШаг первый: отвезти.", "номер шага"),
        ("chronology-is-not-membership", "На третьем этапе Вера измерила шум.",
         "Затем Вера измерила шум.", "число"),
        ("not-a-heading", "Нужен шаг второй смены.", "Нужен шаг смены.", "no-number"),
        ("not-agreement", "Шаг второго: сверка.", "Шаг: сверка.", "no-number"),
        ("not-a-title-inside-quotation", "Она сказала: «Шаг второй: держите ключ».",
         "Она сказала: «Второй шаг: держите ключ».", "цитата"),
        ("name-lost", "Эксперт Ольга Ветрова изучила образец.", "Эксперт изучила образец.",
         "имя или название"),
        ("literal", "Ирина ответила: «Я приеду позже».", "Ирина ответила: «Я вернусь позже».", "цитата"),
    ]
    for text in ('Она прочла вслух: «\nШаг второй: откройте журнал.\nЭто всё».',
                 '\x60\x60\x60text\nШаг второй: откройте журнал.\n\x60\x60\x60',
                 '> Шаг второй: откройте журнал.'):
        yield 'quoted-not-heading', text, text, 'zero'
    yield from rows


class ArticleAnchorTest(unittest.TestCase):
    def test_article_preflight(self):
        rows = list(cases())
        pairs = [[a, b] for _, a, b, _ in rows]
        compare = runpy.run_path(str(SKILL))["compare"]
        proc = subprocess.run(["node", "-e", NODE, str(JS)], input=json.dumps(pairs),
                              stdout=subprocess.PIPE, check=True, text=True, encoding="utf-8")
        web = json.loads(proc.stdout)
        self.assertEqual(len(web), len(rows))
        for (label, before, after, expected), js in zip(rows, web):
            with self.subTest(label=label, before=before):
                report = compare(before, after)
                self.assertEqual(report, js)
                if expected == "clean":
                    self.assertFalse(report["errors"], report)
                    self.assertFalse([x for x in report["checks"] if x["kind"] == "added"], report)
                elif expected == "speech-check":
                    self.assertIn(("changed", "цитата"), [(x["kind"], x["what"]) for x in report["checks"]])
                elif expected == "clock-swap":
                    self.assertIn("привязка времени", [x["what"] for x in report["checks"]])
                elif expected == "zero":
                    self.assertEqual(report["counts"]["number"], 0)
                elif expected == "no-number":
                    self.assertNotIn("число", [x["what"] for x in report["errors"]])
                else:
                    self.assertIn(expected, [x["what"] for x in report["errors"]], report)


if __name__ == "__main__":
    unittest.main()
