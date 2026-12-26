"""A regex after return is data; a slash after an identifier can be division."""
from pathlib import Path
from runpy import run_path
import unittest


class SharedLiteralContract(unittest.TestCase):
    def test_invisible_in_regex_vs_division(self):
        scripts = Path(__file__).resolve().parents[1] / "skills/humanizer-ru/scripts"
        clean = run_path(str(scripts / "clean_paste.py"))["clean"]
        lint = run_path(str(scripts / "lint_style.py"))
        rules = lint["load_rules"](scripts / "rules.json")
        compare = run_path(str(scripts / "check_facts.py"))["compare"]
        for line, protected in (("return /[a/\u200bb]+/gi;", True),
                                ("returning / a\u200bb / g;", False)):
            with self.subTest(line=line):
                before = "```js\n" + line + "\n```"
                after = before.replace("\u200b", "")
                self.assertEqual(clean(before), (before, {}) if protected else
                                 (after, {"invisible": 1}))
                metric = lint["lint"](before, rules)["metrics"]["invisible"]["value"]
                self.assertEqual(metric, 0 if protected else 1)
                report = compare(before, after)
                lost = {(c["kind"], c["what"]) for c in report["checks"]}
                self.assertEqual(("lost", "блок кода") in lost, protected)
                self.assertEqual(report["errors"], [])
