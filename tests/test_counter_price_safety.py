"""Public retained-length/amount regressions. Both engines must return the full same report."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("counter_facts", ROOT / "skills/humanizer-ru/scripts/check_facts.py")
cf = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cf
spec.loader.exec_module(cf)
HEAD = "Готово, вот текст (240 символов):"
DATE = "Приходите 5 марта."
B = HEAD + "\n\n" + DATE


def cases():
    # A retained count does not supply or erase an actual monetary or physical amount.
    for anchor in (B, B + " Лимит 240 символов.", DATE + "\n\n" + HEAD,
                   "Вступление.\n\n" + HEAD + "\n\n" + DATE):
        for amount in ("240 рублей", "240 ₽", "$240", "240 кг", "240 секунд"):
            before, after = anchor, anchor + " Сумма: " + amount + "."
            yield before, after, ("added", amount), None
            yield after, before, ("lost", amount), None
    # An independent body use of this value is preserved. It isn't a price.
    for body in ("Масса 240 кг.", "Пауза 240 секунд.", "Spec B: 240 kg.",
                 "Читаем «Маршрут 240».", "Масса 240 кг. Ещё одна гиря весит 240 кг.",
                 "Комиссия 240 $.", "Срок 240 дней. Лимит 240 символов."):
        src = B + " " + body
        dst = src + " Цена 240 рублей."
        yield src, dst, ("added", "240 рублей"), None
        yield dst, src, ("lost", "240 рублей"), None
    # Removal still has its stock service receipt; an actual existing price isn't new.
    yield B, DATE + " Цена 240 рублей.", ("added", "240 рублей"), "removed"
    yield B, DATE, None, "removed"
    yield B, B, None, "retained"
    for b, a in [(B + " Цена 240 рублей.", B + " Цена 240 ₽."),
                 (B + " Цена 240.", B + " Цена 240 рублей."),
                 (B + " Объём 240 мл.", B + " Объём 240 мл."),
                 (B + " Отметка `240`.", B + " Отметка `240`."),
                 (B + " Книга «Маршрут 240».", B + " Книга «Маршрут 240».")]:
        yield b, a, None, "retained"
    yield B + " Масса 240 кг.", B + " Цена 240 рублей.", ("unit", "240 кг → 240 рублей"), None


class CounterRoleTest(unittest.TestCase):
    def test_full_reports_and_roles(self):
        rows = list(cases())
        pairs = [[b, a] for b, a, _, _ in rows]
        got = json.loads(subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                         input=json.dumps(pairs).encode("utf8"), capture_output=True, check=True).stdout)
        self.assertEqual(len(got), len(rows))
        for (b, a, want, status), js in zip(rows, got):
            with self.subTest(before=b, after=a):
                r = cf.compare(b, a)
                py = {"result": r, **{k: getattr(cf, k)(r) for k in ("render", "receipt", "receipt_hint")}}
                self.assertEqual(js, py)
                if want:
                    self.assertIn(want, [(e["kind"], e["detail"]) for e in r["errors"]])
                    if want[0] == "lost":
                        self.assertIn("в правке нет: ", py["receipt"])
                        self.assertIn(want[1], py["receipt"])
                    else:
                        self.assertEqual(py["receipt"], "")
                else:
                    self.assertEqual(r["errors"], [])
                    self.assertEqual(r["checks"], [])
                if status:
                    self.assertEqual([s["detail"] for s in r["service"]], ["240"] if status == "removed" else [])


if __name__ == "__main__":
    unittest.main()
