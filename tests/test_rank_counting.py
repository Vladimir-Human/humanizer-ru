"""Public rank-counting grammar: semantic oracles and full Python/browser parity."""
import json
from pathlib import Path
import runpy
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]


def cases():
    # Source, edit, each side's number count and unmatched raw number spans.
    def row(a, b, na=1, nb=1, lost=(), added=(), special=None):
        yield a, b, na, lost, added, special
        yield b, a, nb, added, lost, special

    stage = "Переходим к третьему по счёту этапу."
    yield from row(stage, "Переходим к третьему этапу.")
    yield from row(stage, "Переходим к этапу.", nb=0, lost=("третьему по счёту этапу",))
    yield from row("Начинаем со второго по счёту шага.", "Начинаем со 2-го шага.")
    marked = "четвёртому\xa0ПО\u202fСЧЕТУ\xa0этапу"
    yield from row("К " + marked + ".", "К 4-му этапу.", special="ПО")
    yield from row("К " + marked + ".", "К этапу.", nb=0, lost=(marked,), special="ПО")
    yield from row("Обсуждаем ПЕРВЫЙ ПО\xa0СЧЁТУ ЭТАП.", "Обсуждаем первый этап.", special="ПО")
    yield from row("Обсуждаем ПЕРВЫЙ по счёту ЭТАП.", "Обсуждаем первый этап.")
    yield from row("Обсуждаем первый По Счёту этап.", "Обсуждаем первый этап.", special="Счёту")
    # Even sentence-initial acronyms may depend on the existing repetition heuristic.
    yield from row("ПО установлено. Обсуждаем ПЕРВЫЙ ПО\xa0СЧЁТУ ЭТАП.",
                   "САПР установлено. Обсуждаем первый этап.", special="ПО")
    yield from row("Завершён двести двадцать первый по счету этап.", "Завершён 221-й этап.")
    yield from row("На 3-м по счёту этапе.", "На 4-м по счёту этапе.",
                   lost=("3-м по счёту этапе",), added=("4-м по счёту этапе",))
    yield from row("К третьему по счёту шагу.", "К третьему этапу.",
                   lost=("третьему по счёту шагу",), added=("третьему этапу",))
    alt = "К 2-му по счёту либо третьему по счету этапу."
    for conjunction in ("либо", "или"):
        yield from row(alt.replace("либо", conjunction), f"К второму {conjunction} 3-му этапу.", 2, 2)
    yield from row(alt, "К третьему этапу.", 2, 1, ("2-му по счёту",))
    yield from row(alt, "К второму этапу.", 2, 1, ("третьему по счету этапу",))
    yield from row("Третий этап.", "Этап.", nb=0, lost=("Третий этап",))
    body = "\n\nВзяли 10 проб."
    yield from row("### Третий по счёту этап" + body, "### Итог" + body, 2, 1, ("Третий по счёту этап",))
    yield from row("### Этап 3" + body, "### Итог" + body)
    yield from row(stage + " Иван Петров выступил.", "Переходим к третьему этапу. Игорь Семёнов выступил.",
                   special="имя")
    yield from row("На третьем по счёту четвёртом этапе.", "На третьем этапе.",
                   lost=("четвёртом этапе",), added=("третьем этапе",))
    # Legacy ranks have a narrower word lexicon, but the spoken modifier and both
    # alternative arms identify a rank of this particular head, not a bare quantity.
    yield from row("Начался второй по счёту тур.", "Начался второй тур.")
    yield from row("Перешли ко второму по счёту туру.", "Перешли ко второму пункту.",
                   lost=("второму по счёту туру",), added=("второму пункту",))
    yield from row("Проверили второй или третий по счёту раунд.", "Проверили третий раунд.",
                   2, 1, lost=("второй",))
    for head in ("пункт", "тур", "раунд"):
        bare = "Обсудили третий " + head + "."
        phrase = "третий по счёту " + head
        marked = "Обсудили " + phrase + "."
        yield from row(marked, bare)
        yield from row(marked, bare.replace("третий ", ""), nb=0, lost=(phrase,))
        yield from row(marked, bare.replace("третий", "4-й"), lost=(phrase,), added=("4-й " + head,))
        yield from row("К двадцать девятому по счету " + head + "у.", "К 29-му " + head + "у.")
        yield from row("К 999-му по счёту " + head + "у.", "К 999-му " + head + "у.")
        for conj in ("или", "либо"):
            left = "2-й по счёту"
            right = "третий по счету " + head
            alt = f"Выбрали {left} {conj} {right}."
            yield from row(alt, f"Выбрали второй {conj} 3-й {head}.", 2, 2)
            yield from row(alt, bare.replace("Обсудили", "Выбрали"), 2, 1, lost=(left,))
            yield from row(alt, f"Выбрали второй {head}.", 2, 1, lost=(right,))
        yield from row(f"К второй или третьему по счёту {head}у.", f"К третьему {head}у.")
        yield from row(f"Обсудили второй или третьему по счёту {head}.", f"Обсудили {head}.", 0, 0)
        yield from row(f"На сороковом по счёту {head}е.", f"На сороковом {head}е.", 0, 0)
        yield from row(f"Это третий по счёту {head}у.", f"Это третий {head}у.", 0, 0)
    yield from row("Обсудили второй тур.", "Обсудили второй раунд.",
                   lost=("второй тур",), added=("второй раунд",))
    yield from row("Обсудили первый или второй по счёту пункт.", "Обсудили первый либо второй тур.",
                   2, 2, ("первый", "второй по счёту пункт"), ("первый", "второй тур"))
    a = "Начался второй по счёту тур, закончился третий раунд."
    yield from row(a, "Закончился третий по счёту раунд, начался второй тур.", 2, 2)
    yield from row(a, "Начался третий тур, закончился второй раунд.", 2, 2,
                   ("второй по счёту тур", "третий раунд"), ("третий тур", "второй раунд"))
    yield from row("Открыли второй по счёту тур и взяли 3 пробы.", "Открыли второй тур и взяли 4 пробы.",
                   2, 2, ("3",), ("4",))
    yield from row("Раунд 3.", "Третий раунд.", lost=("3",), added=("Третий раунд",))
    yield from row("Обсудили ВТОРОЙ ПО\u202fСЧЁТУ ТУР.", "Обсудили второй тур.", special="ПО")
    yield from row("Сказали: «первый по счёту пункт».", "Сказали: «первый пункт».", special="цитата")
    yield from row("Шаблон: `первый по счёту раунд`.", "Шаблон: `первый раунд`.", special="код")
    for text in ("первый и второй по счёту этапы", "третий по счёту этапу", "третий по счёту раздел"):
        yield from row(text, text.replace(" по счёту", ""), 0, 0)
    yield from row("три по счёту этапа", "три этапа")
    yield from row("Заплатили 30 рублей по счёту.", "Заплатили 40 рублей по счёту.",
                   lost=("30 рублей",), added=("40 рублей",))
    for template, count, special in (("Сказали: «{}».", 1, "цитата"), ("`{}`", 1, "код"),
                                     ('Код:\n```python\nprint("{}")\n```', 0, "блок кода")):
        yield from row(template.format("третий по счёту этап"), template.format("третий этап"),
                       count, count, special=special)
    # A gap in any of the three joins is not transparent.
    for gap in (' «метка» ', ' `метка` ', '\n```python\nprint("x")\n```\n'):
        for i in range(3):
            parts = ["третий", "по", "счёту", "этап"]
            parts[i:i+2] = [gap.join(parts[i:i+2])]
            s = " ".join(parts)
            yield from row(s, s.replace("третий", "этот"), 0, 0)
    a = "На четвёртом по счёту этапе взяли 9 проб, на седьмом по счёту этапе взяли 11 проб."
    b = "На четвёртом этапе взяли 11 проб, на седьмом этапе взяли 9 проб."
    yield from row(a, b, 4, 4, special="обмен")
    for tail, count in ((" Начался второй по счёту тур.", 1), (" Начался второй тур.", 1),
                        (" Играют первый или второй по счёту раунд.", 2), (" Слово «третий пункт».", 1)):
        yield from row(a + tail, b + tail, 4 + count, 4 + count, special="обмен")
    # Unbound actual stage still prevents inferring a swap from an ambiguous inventory.
    tail = " Обсудили третий этап и второй по счёту раунд."
    yield from row(a + tail, b + tail, 6, 6)
    # A legacy label is not a dated stage. Retain explicit year -> stage witnesses.
    dated = "{} этап в 2022 году. {} этап в 2023 году. Третий этап в 2024 году."
    left, right = dated.format("Первый", "Второй"), dated.format("Второй", "Первый")
    legacy = "Обсудили третий по счёту пункт."
    yield from row(legacy + " " + left, legacy + " " + right, 7, 7, special="годы")
    yield from row(left + " " + legacy, right + " " + legacy, 7, 7, special="годы")


class TestRankCounting(unittest.TestCase):
    def test_rank_counting(self):
        rows = list(cases())
        engine = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))
        reply = subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                               input=json.dumps([r[:2] for r in rows]).encode("ascii"),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=90)
        browser = json.loads(reply.stdout)
        self.assertEqual(len(rows), len(browser))
        for (a, b, count, lost, added, special), js in zip(rows, browser):
            with self.subTest(source=a, edit=b):
                r = engine["compare"](a, b)
                self.assertEqual(dict(result=r, **{k: engine[k](r) for k in
                                                   ("render", "receipt", "receipt_hint")}), js)
                self.assertEqual(r["counts"]["number"], count)
                self.assertFalse(r["service"])
                self.assertCountEqual([(v["kind"], v["detail"]) for v in r["errors"] if v["what"] == "число"],
                                      [("lost", d) for d in lost] + [("added", d) for d in added])
                rest = [v for v in r["errors"] if v["what"] != "число"] + r["checks"]
                if special == "обмен":
                    changes = ("9 → 11", "11 → 9") if "взяли 9 проб," in a else ("11 → 9", "9 → 11")
                    self.assertCountEqual([v["detail"] for v in rest if v["what"] == "количество на этапе"],
                                          [f"этап {n}: {d}" for n, d in zip((4, 7), changes)])
                elif special == "годы":
                    first, second = (("Первый этап", "Второй этап") if "Первый этап в 2022" in a
                                     else ("Второй этап", "Первый этап"))
                    self.assertCountEqual(rest, [{"kind": "changed", "what": "номер этапа", "detail": d} for d in
                                                 (f"2022: {first} → {second}", f"2023: {second} → {first}")])
                elif special in ("ПО", "Счёту"):
                    self.assertEqual([(v["kind"], v["what"], v["detail"]) for v in rest],
                                     [("lost" if special in a else "added", "имя или название", special)])
                elif special:
                    self.assertIn(("changed" if special == "имя" else "lost", special), [(v["kind"], v["what"]) for v in rest])
                else:
                    self.assertFalse(rest, r)


if __name__ == "__main__":
    unittest.main()
