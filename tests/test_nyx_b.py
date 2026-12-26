"""Independent semantic and cross-engine checks for the public offline fact checker."""
import json
import re
import runpy
import shutil
import subprocess
import unittest
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
JS = ROOT / "site" / "check" / "facts.js"

# Python is not an oracle for JavaScript. Apply the same hand-written invariants
# to each independent implementation before checking complete public output parity.
def code(literal, nl="\n"):
    return nl.join(("", "~~~python", "warehouse_display_status_label = '" + literal + "'", "~~~"))


BODY = ("В очерке осталось 120 слов. Редактор прочитает его после обеда, "
        "а потом вернётся к разбору рукописи.")
OWNERS = ("Ольха", "Липа", "Ива", "Сосна")
IDS = ("0100010023", "0200020034", "0300030045", "0400040056")
SWAP = (1, 0, 3, 2)


def tax_rows(ids, order=(0, 1, 2, 3)):
    return "\r\n".join("ООО «%s», ИНН: %s" % (OWNERS[i], ids[i]) for i in order)


PAIRS = {
    "bare-inversion": ("Склад не работает.", "Склад работает."),
    "code-only": ("Склад открыт." + code("не работает"), "Склад открыт." + code("работает")),
    "count-kept-body": (BODY + "\n\n(120 слов)", BODY),
    "count-different": (BODY + "\n\n(242 слова)", BODY),
    "count-kept-footer": (BODY + "\n\n(120 слов)", BODY + "\n\n(120 слов)"),
    "author-count-loss": (BODY + "\n\n(120 слов)", BODY.replace("120", "121") + "\n\n(120 слов)"),
    "tax-reciprocal": (tax_rows(IDS), tax_rows([IDS[i] for i in SWAP])),
    "tax-reorder": (tax_rows(IDS), tax_rows(IDS, (3, 0, 2, 1))),
    "tax-ambiguous-partners": (tax_rows([IDS[i] for i in (0, 0, 1, 2)]),
                               tax_rows([IDS[i] for i in (1, 2, 0, 0)])),
    "date-swapped": ("Иван приедет 5 мая. Пётр приедет 7 мая.",
                     "Иван приедет 7 мая. Пётр приедет 5 мая."),
    "date-reorder": ("Иван приедет 5 мая. Пётр приедет 7 мая.",
                     "Пётр приедет 7 мая. Иван приедет 5 мая."),
    "offer-ambiguous": ("Доставка пятого июля.\r\n\r\nЕсли нужно, могу изменить текст: вариантов\u202f3.",
                        "Доставка 05.07."),
}
for name, nl, marker in (("lf", "\n", ""), ("crlf", "\r\n", "📦 ")):
    for word, tag in (("работает", "positive"), ("не работает", "negative")):
        fixture = code(word, nl)
        PAIRS["code-inversion-" + name + "-" + tag] = (
            marker + "Склад не работает." + fixture, marker + "Склад работает." + fixture)


@lru_cache(maxsize=1)
def from_python():
    engine = runpy.run_path(str(PYTHON), run_name="_nyx_b_public_fact_checker")
    out = {}
    for label, pair in PAIRS.items():
        result = engine["compare"](*pair)
        out[label] = [result, engine["render"](result), engine["receipt"](result), engine["receipt_hint"](result)]
    return out


@lru_cache(maxsize=1)
def from_js():
    node = shutil.which("node")
    if not node:
        raise AssertionError("Node is required: JavaScript semantics and parity were not checked.")
    adapter = """
const fs = require("node:fs");
const e = require(process.argv[1]);
const rows = JSON.parse(fs.readFileSync(0, "utf8")).map(([key, a, b]) => {
    const r = e.compare(a, b);
    return [key, [r, e.render(r), e.receipt(r), e.receipt_hint(r)]];
});
process.stdout.write(JSON.stringify(rows));
"""
    data = [[k, a, b] for k, (a, b) in PAIRS.items()]
    proc = subprocess.run([node, "-e", adapter, str(JS)], cwd=str(ROOT),
                          input=json.dumps(data).encode("ascii"), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=45, check=False)
    if proc.returncode:
        raise AssertionError("Node exit %d: %s" % (proc.returncode, proc.stderr.decode("utf8", "replace")))
    rows = json.loads(proc.stdout.decode("utf8"))
    if [row[0] for row in rows] != list(PAIRS):
        raise AssertionError("Missing, duplicated or reordered JS case")
    return dict(rows)


def facts(report, level, kind, what):
    return [item["detail"] for item in report[level] if item["kind"] == kind and item["what"] == what]


class NyxB(unittest.TestCase):
    def check_oracle(self, label, payload):
        r, rendered, receipt, hint = payload
        for s in (rendered, receipt, hint):
            self.assertIsInstance(s, str)
        if label.startswith("code-inversion-") or label == "bare-inversion":
            self.assertEqual(r["counts"]["negation"], 1)
            self.assertEqual(len(facts(r, "errors", "inverted", "отрицание")), 1, r)
            self.assertIn("не работает", facts(r, "errors", "inverted", "отрицание")[0])
            self.assertFalse(any(row["what"] in ("код", "блок кода") for row in r["checks"] + r["errors"]), r)
        elif label == "code-only":
            self.assertEqual(r["counts"]["negation"], 0)
            self.assertFalse(any(row["what"] == "отрицание" for row in r["checks"] + r["errors"]), r)
            self.assertTrue(any(row["what"] in ("код", "блок кода") for row in r["checks"] + r["errors"]), r)
        elif label in ("count-kept-body", "count-different"):
            removed = "120" if label == "count-kept-body" else "242"
            self.assertEqual(facts(r, "service", "lost", "число"), [removed])
            self.assertEqual(r["counts"]["number"], 1)
            self.assertEqual(r["errors"] + r["checks"], [], r)
            self.assertIn(removed, receipt)
        elif label == "count-kept-footer":
            self.assertEqual(r["errors"] + r["checks"] + r["service"], [], r)
        elif label == "author-count-loss":
            self.assertTrue(any(re.search(r"(?<!\d)121(?!\d)", s)
                                for s in facts(r, "errors", "added", "число")), r)
            self.assertEqual(r["service"], [])
        elif label == "offer-ambiguous":
            rows = facts(r, "checks", "service_boundary", "число")
            self.assertEqual(len(rows), 1, r)
            self.assertIn("3", rows[0])
            self.assertEqual(r["errors"] + r["service"], [])
        elif label == "tax-reciprocal":
            rows = facts(r, "checks", "tax_binding", "привязка ИНН")
            # Verify each owner and the direction locally. A bag of all four IDs
            # and four names does not distinguish wrong owners or reversed arrows.
            self.assertEqual(len(rows), 1, r)
            for i, other in enumerate(SWAP):
                rx = (re.escape(OWNERS[i]) + r"\W+ИНН\s+" + IDS[i] +
                      r"(?!\d)\s*→\s*" + IDS[other] + r"(?!\d)")
                self.assertRegex(rows[0], rx)
        elif label == "tax-ambiguous-partners":
            self.assertFalse(any(row["kind"] == "tax_binding" for row in r["checks"] + r["errors"]), r)
        elif label in ("tax-reorder", "date-reorder"):
            self.assertEqual(r["errors"] + r["checks"] + r["service"], [], r)
        elif label == "date-swapped":
            rows = facts(r, "checks", "date_binding", "привязка дат")
            self.assertEqual(len(rows), 1, r)
            for owner, a, b in (("Иван", 5, 7), ("Пётр", 7, 5)):
                self.assertRegex(rows[0], re.escape(owner) + r"\W+%d мая\s*→\s*%d мая" % (a, b))
        else:
            self.fail("No independent oracle for " + label)

    def test_python_semantics(self):
        for key, payload in from_python().items():
            with self.subTest(case=key):
                self.check_oracle(key, payload)

    def test_js_semantics(self):
        for key, payload in from_js().items():
            with self.subTest(case=key):
                self.check_oracle(key, payload)

    def test_public_parity(self):
        py, js = from_python(), from_js()
        self.assertEqual(list(py), list(PAIRS))
        self.assertEqual(list(js), list(PAIRS))
        for key in PAIRS:
            with self.subTest(case=key):
                self.assertEqual(py[key], js[key])


if __name__ == "__main__":
    unittest.main()
