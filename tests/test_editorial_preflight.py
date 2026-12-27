"""R-NOTES-NOT-TEXT: independently known article boundaries must never change the raw witness."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Source-tree test of the actual console function and standalone engine. The full installed
# wheel and its entry point have their own integration gate; do not silently use site-packages.
ENTRY = """
import sys
from pathlib import Path
root=Path(sys.argv.pop(1))
sys.path.insert(0, str(root/"packaging"))
import humanizer_ru_tools
humanizer_ru_tools.__path__.append(str(root/"skills"/"humanizer-ru"))
from humanizer_ru_tools.cli import main
raise SystemExit(main())
"""


class EditorialPreflightTest(unittest.TestCase):
    def compare(self, before, after, *args, rc):
        with tempfile.TemporaryDirectory() as tmp:
            files = [Path(tmp, ru + ".txt") for ru in ("источник", "правка")]
            for path, text in zip(files, (before, after)):
                path.write_bytes(text.encode("utf-8"))
            proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", ENTRY,
                                   str(ROOT), "article", *map(str, files), *args],
                                  capture_output=True, encoding="utf-8")
        self.assertEqual(proc.returncode, rc, proc.stderr)
        if rc == 2:
            self.assertFalse(proc.stdout)
            return None
        return json.loads(proc.stdout)

    @staticmethod
    def findings(report):
        return {(e["kind"], e["what"], e["detail"]) for e in report["errors"]}

    def test_hint_is_not_permission_to_ignore_a_fact(self):
        src = "Доставили 17 книг.\r\n---\r\nЕсли хотите, могу переписать текст."
        dst = "Доставили 18 книг.\n\nОбъём текста: 450 знаков.\n"
        base = self.compare(src, dst, rc=1)
        result = self.compare(src, dst, "--suggest-notes", rc=1)
        self.assertEqual(result.pop("suggested_notes"), {"source": [[3, 3]], "answer": [[3, 3]]})
        self.assertEqual(result, base)
        for suffix in ("Если хотите, приходите на встречу.", "> Могу переписать текст.",
                       "Объём раствора: 9 литров.", "Могу сделать стол."):
            text = "Встреча завтра.\n\n" + suffix
            same = self.compare(text, text, "--suggest-notes", rc=0)
            self.assertEqual(same["suggested_notes"], {"source": [], "answer": []})

    def test_inside_and_after_body_do_not_change_raw(self):
        src = "На складе 18 кассет.\r\n\r\nПомета для редколлегии: ответ займёт 72 слова."
        dst = "На складе 18 кассет.\r\n\r\nКомментарий верстальщику: добавил 43 слова.\r\n\r\nОпись готова."
        literal = self.compare(src, dst, rc=1)
        self.assertEqual(literal["raw"], literal["article"])
        self.assertTrue({("added", "число", "43"), ("lost", "число", "72")} <= self.findings(literal["raw"]))
        scoped = self.compare(src, dst, "--answer-note", "3:3", "--source-note", "3:3", rc=0)
        self.assertEqual(scoped["raw"], literal["raw"])
        self.assertEqual(scoped["article"]["errors"], [])
        self.assertEqual(scoped["scope"], {"source": [[3, 3]], "answer": [[3, 3]]})

    def test_output_note_cannot_supply_body_loss(self):
        before = "Доклад представила Зоя."
        after = "Доклад представили.\n\nПоясняю автору: Зоя."
        r = self.compare(before, after, "--answer-note", "3:3", rc=1)
        self.assertFalse(r["raw"]["errors"])
        self.assertIn(("lost", "имя или название", "Зоя"), self.findings(r["article"]))

    def test_real_loss_after_interior_note_is_not_skipped(self):
        src = "Дежурный пришёл.\nРаскладка редактору: 37 знаков.\nОльга сказала: «Старт в полдень»."
        dst = "Дежурный пришёл.\nОльга сказала: «Старт вечером»."
        r = self.compare(src, dst, "--source-note", "2:2", rc=1)
        self.assertIn(("lost", "цитата", "«Старт в полдень»"), self.findings(r["article"]))

    def test_unconfirmed_separator_is_not_permission(self):
        src = "Отправляем план.\n---\nУтвердил: Кирилл."
        r = self.compare(src, "Отправляем план.", rc=1)
        self.assertIn(("lost", "имя или название", "Кирилл"), self.findings(r["article"]))
        self.assertEqual(r["scope"], {"source": [], "answer": []})
        self.assertEqual(r["raw"], r["article"])

    def test_narrow_disjoint_ranges_do_not_join_into_a_suffix(self):
        src = "Начало.\nЗаметка: 24 слова.\nДеталей 65.\nПомета: 82 слова.\nКонец."
        dst = "Начало.\nКонец."
        r = self.compare(src, dst, "--source-note", "4:4", "--source-note", "2:2", rc=1)
        lost = self.findings(r["article"])
        self.assertIn(("lost", "число", "65"), lost)
        self.assertFalse(any(item[2] in ("24", "82") for item in lost))

    def test_reject_invalid_out_of_bounds_overlap_and_empty_article(self):
        for spans in (("3:2",), ("0:0",), ("1:1", "1:2"), ("1:2",), ("3:3",), ("1",)):
            with self.subTest(spans=spans):
                args = [v for s in spans for v in ("--source-note", s)]
                self.compare("Основная строка.\nПоследняя строка.\n", "Текст.", *args, rc=2)


    def test_trusted_body_is_optional_and_never_changes_raw(self):
        body = "Пётр сверил 42 листа."
        tail = "Проверка: внесены 37 правок."
        raw = body + " --- " + tail
        default = self.compare(body, raw, "--suggest-notes", rc=1)
        self.assertEqual(default["article"], default["raw"])
        self.assertIn(("added", "число", "37"), self.findings(default["raw"]))
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp, "статья.txt")
            ref.write_bytes((body + "\r\n").encode("utf-8-sig"))
            for before, after, side in [(body, raw, "answer"), (raw, body, "source")]:
                with self.subTest(side=side):
                    whole = self.compare(before, after, rc=1)["raw"]
                    scoped = self.compare(before, after, "--" + side + "-body-file", str(ref), rc=0)
                    self.assertEqual(scoped["raw"], whole)
                    self.assertEqual(scoped["article"], self.compare(body, body, rc=0)["raw"])
                    self.assertEqual(scoped["scope"], {"answer": [], "source": [],
                                     "confirmed_prefix_chars": {side: len(body)}})
            # The missing name and number in the article still count even if the note repeats them.
            changed = "Сведения подтверждены."
            ref.write_text(changed, encoding="utf-8")
            note = changed + " *** " + body
            report = self.compare(body, note, "--answer-body-file", str(ref), rc=1)
            self.assertEqual(report["raw"]["errors"], [])
            self.assertEqual(report["article"], self.compare(body, changed, rc=1)["raw"])
            self.assertTrue({("lost", "число", "42"), ("lost", "имя или название", "Пётр")} <=
                            self.findings(report["article"]))

    def test_body_file_rejects_wrong_scope_instead_of_guessing(self):
        body = "Отправляем форму."
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp, "статья.txt")
            for supplied, raw, extra in (
                (" ", body + " --- подпись", []),
                ("Отправляем", body + " --- подпись", []),
                (body, "Редколлегия: " + body + " --- подпись", []),
                (body, body + "\n---\nподпись", []),
                (body, body + " --- ", []),
                (body, body + " --- подпись", ["--answer-note", "1:1"]),
                (body, body + " --- подпись", ["--answer-body-file", str(ref)]),
            ):
                with self.subTest(supplied=supplied, raw=raw, extra=extra):
                    ref.write_text(supplied, encoding="utf-8")
                    self.compare(body, raw, "--answer-body-file", str(ref), *extra, rc=2)


if __name__ == "__main__":
    unittest.main()
