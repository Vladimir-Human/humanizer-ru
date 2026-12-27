"""Public regressions for typed ranks and explicit, but potentially authored, editing offers."""
import json
from pathlib import Path
import runpy
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class PublicResiduals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))

    def reports(self, pairs):
        reply = subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                               input=json.dumps(pairs).encode(), capture_output=True, check=True, timeout=60)
        actual = json.loads(reply.stdout)
        self.assertEqual(len(actual), len(pairs))
        for (source, edit), js in zip(pairs, actual):
            result = self.engine["compare"](source, edit)
            expected = dict(result=result, **{k: self.engine[k](result) for k in ("render", "receipt", "receipt_hint")})
            self.assertEqual(js, expected, (source, edit))
            yield result

    def test_review_output_length_without_suppressing_a_body_fact(self):
        article = "Закончилась вахта."
        for sep, offer in [("\n\n---\n\n", "Если хотите, я могу подготовить ещё один вариант на 240 знаков."),
                           ("\n\n", "Если хотите, могу переписать объявление в 7 строк.")]:
            src = article + sep + offer
            result, kept = self.reports([(src, article), (src, src)])
            self.assertFalse(result["errors"])
            self.assertFalse(result["service"])  # It might be the author's own offer.
            self.assertTrue(any(e["kind"] == "service_boundary" and e["what"] == "число" for e in result["checks"]))
            self.assertFalse(kept["errors"])
        proposals = [article + "\n\nЕсли хотите участвовать, принесите 7 саженцев.",
                     article + "\n\n---\n\nЕсли хотите, могу подготовить отчёт на 240 страниц и передать заказчику.",
                     article + "\n\n---\n\nЕсли хотите, могу подготовить текст на 240 знаков. Срок: 12 июля.",
                     article + " Нужны 7 пакетов.\n\nЕсли хотите, могу переписать объявление в 7 строк."]
        for pair, r in zip(proposals, self.reports([(p, article) for p in proposals])):
            self.assertTrue(r["errors"], pair)
        self.assertTrue(next(self.reports([("Встреча 11 мая. Вторая встреча 12 мая.", "Встреча 11 мая.")]))["errors"])


if __name__ == "__main__":
    unittest.main()
