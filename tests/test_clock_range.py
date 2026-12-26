"""Public regression: distinguish a changed clock endpoint from a repeated calendar date."""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "Встреча 8 апреля, звонок с "
DOT = PREFIX + "08.04 до 09.00."
COLON = PREFIX + "08:04 до 09:00."
CHANGED = PREFIX + "08:05 до 09:00."
PAIRS = {}
WANT = {}


def both(label, before, after, counts, changed=None, check=None):
    for key, left, right, diff in (
        (label, before, after, changed),
        (label + "-reverse", after, before, changed[::-1] if changed else None),
    ):
        PAIRS[key] = [left, right]
        WANT[key] = (counts, diff, check)


both("same", DOT, COLON, (1, 2))
both("left", DOT, CHANGED, (1, 2), ("08.04", "08:05"))
both("colon", COLON, CHANGED, (1, 2), ("08:04", "08:05"))
both("right", PREFIX + "07.47 до 08.04.", PREFIX + "07:47 до 08:05.",
     (1, 2), ("08.04", "08:05"))
both("mixed-clock", PREFIX + "07:10 до 08.04.", PREFIX + "07:10 до 08:05.",
     (1, 2), ("08.04", "08:05"))
# Identical source spelling, two owners. The real numeric date comes LAST.
both("numeric-date", "Звонок с 08.04 до 09.00. Встреча 08.04.",
     "Звонок с 08:05 до 09:00. Встреча 8 апреля.", (1, 2), ("08.04", "08:05"))
both("date-range", "Отпуск с 08.04 до 09.04.", "Отпуск с 8 апреля до 9 апреля.", (2, 0))
# A colon on the other endpoint does not overrule explicit calendar evidence.
both("date-clock", "Приём с 08.04 до 09:00.", "Приём с 8 апреля до 09:00.", (1, 1))
both("decimal", "Отчёт 8 апреля. Итог 8.04.", "Отчёт 8 апреля. Итог 8,04.",
     (1, 1), check=("unit", "число"))
PAIRS["date-fewer"] = ["8 апреля и 08.04.", "8 апреля."]
WANT["date-fewer"] = ((2, 0), None, ("fewer", "дата"))
SWAPPED = PREFIX + "09:00 до 08:04."
both("swap-dot", DOT, SWAPPED, (1, 2))
both("swap-colon", COLON, SWAPPED, (1, 2))


def swap_signals(result):
    # Preserve every diagnostic, changing only the spelling of the two clock literals.
    return [[(e["kind"], e["what"], e["detail"].replace("08.04", "08:04").replace("09.00", "09:00"))
             for e in result[k]] for k in ("errors", "checks", "service")]


class ClockRangeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cf = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))
        cls.py = []
        for before, after in PAIRS.values():
            r = cf["compare"](before, after)
            cls.py.append(dict(result=r, **{k: cf[k](r) for k in ("render", "receipt", "receipt_hint")}))
        node = shutil.which("node")
        if not node:
            raise AssertionError("Node is required to verify site/check/facts.js")
        proc = subprocess.run([node, str(ROOT / "scripts/facts_adapter.js")],
                              input=json.dumps(list(PAIRS.values())).encode("ascii"),
                              stdout=subprocess.PIPE, check=True, timeout=45)
        cls.js = json.loads(proc.stdout)

    def test_meaning_and_parity(self):
        for engine, rows in (("Python", self.py), ("JS", self.js)):
            self.assertEqual(len(rows), len(PAIRS), engine)
            results = {key: row["result"] for key, row in zip(PAIRS, rows)}
            for key, (counts, changed, check) in WANT.items():
                with self.subTest(engine=engine, case=key):
                    r = results[key]
                    self.assertEqual((r["counts"]["date"], r["counts"]["number"]), counts)
                    if key.startswith("swap-"):
                        # Preserve the existing colon-counterpart diagnostics, not a new ordering rule.
                        continue
                    self.assertEqual([(x["kind"], x["what"], x["detail"]) for x in r["errors"]],
                                     [("lost", "число", changed[0]), ("added", "число", changed[1])]
                                     if changed else [])
                    self.assertEqual([(x["kind"], x["what"]) for x in r["checks"]], [check] if check else [])
                    self.assertEqual(r["service"], [])
            for suffix in ("", "-reverse"):
                with self.subTest(engine=engine, reversal=suffix):
                    self.assertEqual(swap_signals(results["swap-dot" + suffix]),
                                     swap_signals(results["swap-colon" + suffix]))
        for key, py, js in zip(PAIRS, self.py, self.js):
            with self.subTest(parity=key):
                self.assertEqual(py, js)


if __name__ == "__main__":
    unittest.main()
