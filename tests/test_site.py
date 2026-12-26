#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: The fact-check page (site/sverka) reads an edit the same way as the eval and the skill:
#          notes are cut like evallib.split_notes, facts are compared like check_facts.py, and the
#          prompt it copies is prompt/chat.md (R-SITE-FACTS, R-NOTES-NOT-TEXT, R-PORTABLE-PROMPT).
# SCOPE: runs the page's JavaScript through node; skips when node is missing.
# DEPENDS: node; site/sverka/notes.js; site/check/facts.js; scripts/check_site_facts.py; eval/evallib.py.
# LINKS: V-M-SITE-SVERKA; V-M-SITE-FACTS.
# END_MODULE_CONTRACT
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

NODE = shutil.which("node")
SPLIT_JS = """
const {splitNotes} = require(process.argv[1]);
const cases = JSON.parse(require("node:fs").readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(cases.map(([a, s]) => splitNotes(a, s))));
"""


@unittest.skipUnless(NODE, "node is missing")
class SiteNotesTest(unittest.TestCase):
    def test_notes_js_cuts_like_split_notes_on_hand_cases(self):
        cases = [  # the hand cases of the eval tests: prose notes, rewritten section, quotes, emoji
            ("Завтрак в «Крошке».\n\n---\n\nУбрал обёртку, длина 683 знака.", "Вот текст:\n---\nЗавтрак.\n---\nЧто учтено"),
            ("Вход свободный.\n---\n- Заходите каждый день с 9:00 до 21:00.", "Вход свободный.\n---\n- Работаем ежедневно."),
            ("Путь был непростой.\n---\n- Убрал «который многому меня научил».", "Это был путь, который многому меня научил."),
            ("Текст.\n---\n" + "Убрал повтор. " * 100, "Текст."),
            ("Текст.\n---\n" + "🙂" * 700 + " убрал", "Текст."),
            ("Без заметок.", ""),
            ("Текст.\n---\n- Что именно понравилось?", ""),
        ]
        res = subprocess.run([NODE, "-e", SPLIT_JS, str(ROOT / "site" / "sverka" / "notes.js")],
                             input=json.dumps(cases, ensure_ascii=False), capture_output=True, text=True,
                             encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        # Seven public hand cases, in the reviewed order. No JS-derived oracle:
        # editorial note / source list / quoted edit / too long / emoji / plain / question.
        split_flags = (True, False, True, False, True, False, True)
        self.assertEqual(len(cases), len(split_flags))
        want = []
        for (answer, _source), cut in zip(cases, split_flags):
            if cut:
                left, right = answer.rsplit("\n---\n", 1)
                want.append([left.strip(), right.strip()])
            else:
                want.append([answer.strip(), ""])
        if (ROOT / "eval").is_dir():
            # Preserve the previous reference check in full checkouts. The
            # public runner never copies this directory or accesses that module.
            import importlib.util
            spec = importlib.util.spec_from_file_location("evallib", ROOT / "eval" / "evallib.py")
            self.assertIsNotNone(spec)
            self.assertIsNotNone(spec.loader)
            prev = list(sys.path)
            try:
                sys.path.insert(0, str(ROOT / "eval"))
                import evallib as reference
                self.assertEqual(Path(reference.__file__).resolve(), (ROOT / "eval" / "evallib.py").resolve())
                self.assertEqual(want, [list(reference.split_notes(a, s)) for a, s in cases])
            finally:
                sys.path[:] = prev
        bad = [i for i, (w, g) in enumerate(zip(want, got)) if w != g]
        self.assertEqual(len(got), len(want))
        self.assertEqual(len(cases), 7)
        self.assertEqual(bad, [], "first: %r" % (cases[bad[0]][0][-200:] if bad else ""))


@unittest.skipUnless(NODE, "node is missing")
class SiteFactsTest(unittest.TestCase):
    def test_facts_js_gives_the_same_report_as_check_facts(self):
        # All hand-made and generated cases of test_scripts.py and the public acceptance pairs.
        # Saved answers and saved note boundaries run only with check_site_facts.py --isolated.
        import check_site_facts as csf
        self.assertEqual(csf.main(["--every", "15", "--show", "3"]), 0)

    def test_facts_js_wave3_item_swaps_and_100kb_bounds(self):
        js_code = """
        const Facts = require(process.argv[1]);
        const t0 = performance.now();
        const swap = Facts.compare("На выбор два тарифа: Базовый — 500 ₽ и Про — 900 ₽.", "На выбор два тарифа: Базовый — 900 ₽ и Про — 500 ₽.");
        const reord = Facts.compare("На выбор два тарифа: Базовый — 500 ₽ и Про — 900 ₽.", "На выбор два тарифа: Про — 900 ₽ и Базовый — 500 ₽.");
        const big = "1, ".repeat(30000) + "1";
        const bigRes = Facts.compare(big, big);
        const sAnd = "Анна 1" + " и Анна 1".repeat(5000) + " и Борис и Вера 2";
        const sAndRes = Facts.compare(sAnd, sAnd);
        const sComma = Array.from({length: 2000}, (_, i) => `товар${i} ${10 + i}`).join(", ");
        const sCommaRes = Facts.compare(sComma, sComma);
        const sSlot0 = "чай 5, " + Array.from({length: 1200}, (_, i) => `кофе сорта${i} ${10 + i}`).join(", ");
        const sSlot0Res = Facts.compare(sSlot0, sSlot0);
        const unclosed = "```python\\n'" + "\\\\'".repeat(35000) + "\\n```";
        const unclosedRes = Facts.compare(unclosed, unclosed);
        const unclosedDbl = "```python\\n\\\"" + "\\\\\\\"".repeat(35000) + "\\n```";
        const unclosedDblRes = Facts.compare(unclosedDbl, unclosedDbl);
        const dt = (performance.now() - t0) / 1000;
        process.stdout.write(JSON.stringify({
            swap: swap.errors, reord: reord.errors,
            bigErrs: bigRes.errors.length + sAndRes.errors.length + sCommaRes.errors.length + sSlot0Res.errors.length + unclosedRes.errors.length + unclosedDblRes.errors.length,
            dt
        }));
        """
        res = subprocess.run([NODE, "-e", js_code, str(ROOT / "site" / "check" / "facts.js")],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stderr)
        got = json.loads(res.stdout)
        self.assertEqual([e["kind"] for e in got["swap"]], ["swap", "swap"])
        self.assertEqual(got["reord"], [])
        self.assertEqual(got["bigErrs"], 0)
        self.assertLess(got["dt"], 2.0)


if __name__ == "__main__":
    unittest.main()
