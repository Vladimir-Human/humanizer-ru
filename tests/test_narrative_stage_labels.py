"""Public, deterministic regression cases. Regenerate the Python standalone first."""
import json
from pathlib import Path
import re
import runpy
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
SITE = ROOT / "site" / "check" / "facts.js"
ORIGINAL = "На первом этапе в 2022 году завод «Прогресс» перевёл учёт сырья с бумажных журналов на 1С, что сократило время инвентаризации с 3 дней до 6 часов.\n\nВторой этап в 2023 году затронул склад готовой продукции: штрихкодирование снизило долю пересортицы с 4,5% до 0,8%.\n\nТретий этап в 2024 году связал цеха с отделом сбыта, благодаря чему срок отгрузки заказов упал на 25%."
EDIT = "В 2022 году завод «Прогресс» перевёл учёт сырья с бумажных журналов на 1С. Это сократило время инвентаризации с 3 дней до 6 часов.\n\nВ 2023 году на складе готовой продукции штрихкодирование снизило долю пересортицы с 4,5% до 0,8%.\n\nВ 2024 году цеха связали с отделом сбыта, и это сократило срок отгрузки заказов на 25%."
PARTIAL = "В 2022 году завод «Прогресс» перевёл учёт сырья с бумажных журналов на 1С. Это сократило время инвентаризации с 3 дней до 6 часов.\n\nНа втором этапе в 2023 году на складе готовой продукции штрихкодирование снизило долю пересортицы с 4,5% до 0,8%.\n\nВ 2024 году цеха связали с отделом сбыта, и это сократило срок отгрузки заказов на 25%."
DROP = "(?i)(?:^|(?<=[.!?])\\s+)[ \\t]*(?:на\\s+)?(?:перв(?:ый|ом|ым)|втор(?:ой|ом|ым)|трет(?:ий|ьем|ьим))\\s+этап(?:е|ом)?\\b"


def series(labels, amounts=(11, 12, 13)):
    rows = []
    for i, (label, qty) in enumerate(zip(labels, amounts)):
        body = "году цех проверил партию."
        if qty is not None:
            body = f"году цех проверил {qty} деталей."
        start = f"{label} в " if label else "В "
        rows.append(f"{start}{2022 + i} {body}")
    return "\n\n".join(rows)


WORDS = ("На первом этапе", "Второй этап", "Третий этап")
DIGITS = ("На 1-м этапе", "2-й этап", "На 3-м этапе")
NONE = ("", "", "")
GAP = ("На первом этапе", "", "На третьем этапе")
SWAP = ("Второй этап", "Первый этап", "Третий этап")
JS_DRIVER = """
const fs = require("node:fs"), facts = require(process.argv[1]);
const pairs = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(pairs.map(([a, b]) => facts.compare(a, b))));
"""


class TestNarrativeStageLabels(unittest.TestCase):
    def test_engines_and_semantic_boundaries(self):
        # 'clean' means no checker errors or added facts: a 'fewer' review note
        # is not a failed fact comparison. The original drop oracle is separate.
        rows = [
            ("public-ok", ORIGINAL, EDIT, "clean"),
            ("public-style-control", ORIGINAL, PARTIAL, "clean"),
            ("no-extra-numbers", series(WORDS, (None,) * 3), series(NONE, (None,) * 3), "clean"),
            ("equivalent", series(WORDS), series(DIGITS), "clean"),
            ("implicit-middle", series(GAP), series(WORDS), "clean"),
            ("not-a-license-to-invent", series(NONE), series(WORDS), "error"),
            ("permuted", series(WORDS), series(SWAP), "rebound"),
            ("renumbered", series(WORDS), series((WORDS[0], "Девятый этап", WORDS[2])), "rebound"),
            ("digits-not-scaffolding", series(DIGITS), series(NONE), "error"),
            ("quantity-changed", series(WORDS), series(NONE, (11, 19, 13)), "number"),
            ("year-changed", series(WORDS), series(NONE).replace("2023", "2028"), "number"),
            ("moved-amount", series(WORDS), series(NONE, (12, 11, 13)), "error"),
            ("unrelated-number", "На седьмом этапе сверили 18 деталей.",
             "На восьмом этапе сверили 18 деталей.", "number"),
            ("postposed-reference", series(WORDS), series(NONE) + " См. этап 9.", "error"),
        ]
        self.assertIsNone(re.search(DROP, EDIT, re.M))
        self.assertIsNotNone(re.search(DROP, PARTIAL, re.M))
        pairs = [[a, b] for _, a, b, _ in rows]
        compare = runpy.run_path(str(STANDALONE))["compare"]
        result = subprocess.run(
            ["node", "-e", JS_DRIVER, str(SITE)], input=json.dumps(pairs, ensure_ascii=False),
            text=True, encoding="utf-8", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=True, timeout=60,
        )
        web = json.loads(result.stdout)
        self.assertEqual(len(rows), len(web))
        for (name, before, after, want), browser_report in zip(rows, web):
            with self.subTest(name=name):
                report = compare(before, after)
                self.assertEqual(report, browser_report)
                errors = report["errors"]
                if want == "clean":
                    self.assertEqual([], errors)
                    self.assertFalse(any(c["kind"] == "added" for c in report["checks"]))
                elif want == "rebound":
                    self.assertTrue(any(e["what"] == "номер этапа" for e in errors), report)
                elif want == "number":
                    self.assertTrue(any(e["what"] == "число" for e in errors), report)
                else:
                    self.assertTrue(errors, report)


if __name__ == "__main__":
    unittest.main()
