"""Public synthetic checks for the additive exception shared by both engines."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
PAIRS = (
    ("same two actions", "Он не только работает, но и учится.",
     "Он работает и учится.", False),
    ("new second action", "Он не только работает, но и учится.",
     "Он работает и отдыхает.", True),
    ("one replacement for two seasons",
     "Зимой он не только работает, но и учится. Летом он не только работает, но и учится.",
     "Зимой он работает и учится. Летом он работает и отдыхает.", True),
    ("an unchanged clause is not a replacement",
     "Зимой он работает и учится. Летом он не только работает, но и учится.",
     "Зимой он работает и учится. Летом он работает и отдыхает.", True),
    ("a new occurrence beside an intact one",
     "Зимой он работает и учится. Летом он не только работает, но и учится.",
     "Зимой он работает и учится. Летом он работает и учится.", False),
    ("shared verb may change agreement", "Не только Иван, но и Пётр пришёл.",
     "Иван и Пётр пришли.", False),
)


class AdditiveWitness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))

    def row(self, a, b):
        api = self.api
        result = api["compare"](a, b)
        return dict(result=result, **{key: api[key](result) for key in ("render", "receipt", "receipt_hint")})

    def check_row(self, row, warning):
        result = row["result"]
        self.assertFalse(result["errors"], result)
        if warning:
            self.assertTrue(any(c["kind"] == "modality" and "«только»" in c["detail"]
                                for c in result["checks"]), result)
            self.assertNotIn("Строка для заметок:", row["receipt_hint"])
        else:
            self.assertFalse(result["checks"], result)

    def test_standalone(self):
        for name, a, b, warning in PAIRS:
            with self.subTest(name=name):
                self.check_row(self.row(a, b), warning)

    def test_node_full_contract(self):
        node = shutil.which("node")
        if not node:
            if os.environ.get("REQUIRE_NODE") == "1":
                self.fail("Node is required")
            self.skipTest("Node is unavailable")
        p = subprocess.run([node, str(ROOT / "scripts/facts_adapter.js")],
                           input=json.dumps([[a, b] for _, a, b, _ in PAIRS]).encode("ascii"),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        rows = json.loads(p.stdout)
        self.assertEqual(len(rows), len(PAIRS))
        for (name, a, b, warning), row in zip(PAIRS, rows):
            with self.subTest(name=name):
                self.check_row(row, warning)
                self.assertEqual(self.row(a, b), row)


if __name__ == "__main__":
    unittest.main()
