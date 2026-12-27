"""No heading: an unchanged typed fact is not evidence for an independent new amount."""
# START_MODULE_CONTRACT
# PURPOSE: Distinguish independent amounts from repetitions and rewrites.
# SCOPE: Public comparison reports in both directions, including JS parity.
# DEPENDS: check_facts.py, scripts/facts_adapter.js, Node.
# LINKS: M-CHECK-FACTS; M-SITE-FACTS; R-FACTS.independent-typed-amount; R-FACTS.same-price-service.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# directions: typed collisions and controls.
# TypedPriceTest: independent amounts, ambiguous units and equivalent rewrites.
# END_MODULE_MAP
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("price_facts", ROOT / "skills/humanizer-ru/scripts/check_facts.py")
cf = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = cf
spec.loader.exec_module(cf)


def directions():
    # R-FACTS.same-price-service: count prices within a currency, not all occurrences of a number.
    weight = "Вес посылки — 25 кг."
    delivery = "Доставка стоит 25 евро."
    parcel = weight + " " + delivery
    packed = parcel + " Упаковка стоит 25 €."
    for before, after, changes in [
        (parcel, packed, ["25 €"]),
        (delivery, packed, ["25 кг", "25 €"]),
        ("Сбор 32 €. Доступ стоит 32 рубля.",
         "Парковка — 32 ₽. Сбор 32 €. Доступ стоит 32 рубля.", ["32 ₽"]),
        ("Масса 15 килограммов. Хранение: 15 рублей.",
         "Уборка стоит 15 ₽. Хранение — 15 ₽. Масса 15 кг.", ["15 ₽"]),
    ]:
        yield before, after, [("added", value) for value in changes], False
        yield after, before, [("lost", value) for value in changes], False

    for prefix in (weight, "Счёт № 25.", "Сбор 25 $."):
        base = prefix + " " + delivery
        rub = base + " Упаковка стоит 25 ₽."
        eur = base + " Упаковка стоит 25 €."
        yield rub, eur, [("unit", "25 ₽ → 25 €")], False
        yield eur, rub, [("unit", "25 € → 25 ₽")], False

    # The edited anchor may move or change its surface; no heading or price-cue word is required.
    for older, newer, amount in [
        ("Масса 240 кг.", "Масса 240 кг.", "240 рублей"),
        ("Масса 37 кг.", "Масса 37 килограммов.", "37 ₽"),
        ("Пауза 83 секунды.", "Пауза 83 с.", "83 евро"),
        ("Объём 14 мл.", "Объём 14 мл.", "$14"),
        ("Скидка 12,5 %.", "Скидка 12.50 %.", "12,50 рубля"),
        ("Масса 9000 кг.", "Масса 9 000 кг.", "9 тыс. рублей"),
        ("Сбор 47 евро.", "Сбор 47 €.", "47 рублей"),
        ("Камень весит 48 кг.", "Камень весит 48 килограммов.", "48 секунд"),
        ("Объём 52 мл.", "Объём 52 мл.", "52 кг"),
        ("Билет 51 рубль.", "Билет 51 ₽.", "51 час"),
        ("Билет 73 рубля.", "Билет 73 ₽.", "73 кг"),
        ("Билет 28 рублей.", "Билет 28 ₽.", "28 секунд"),
        ("Билет 125 рублей. Масса 125 кг.", "Масса 125 кг. Билет 125 ₽.", "125 мл"),
        ("Масса 19 кг. Груз весит 19 кг.", "Груз весит 19 кг. Масса 19 кг.", "19 рублей"),
    ]:
        for dst in [newer + " Отдельно: " + amount + ".", "Отдельно: " + amount + ". " + newer]:
            yield older, dst, [("added", amount)], False
            yield dst, older, [("lost", amount)], False
    for a, b in [
        (parcel, "Пересылка стоит 25 €. Вес посылки — 25 килограммов."),
        (delivery + " Упаковка стоит 25.", delivery + " Упаковка стоит 25 €."),
        ("Масса 37 кг. Сбор 37 рублей.", "Сбор 37 ₽. Масса 37 килограммов."),
        ("Масса 12,50 кг. Цена 12,50 рубля.", "Масса 12.5 кг. Цена 12.5 ₽."),
        ("Масса 9000 кг. Сбор 9000 рублей.", "Сбор 9 тыс. рублей. Масса 9000 кг."),
        ("Масса 47 кг. Номер заказа 47.", "Масса 47 кг. Номер заказа 47."),
        ("Масса 11 кг. Цена 11.", "Масса 11 кг. Цена 11 рублей."),
    ]:
        for b0, a0 in [(a, b), (b, a)]:
            yield b0, a0, [], True
    for old, new, expected in [
        (delivery + " Упаковка стоит 25 ₽.", delivery + " Упаковка стоит 25 €.",
         [("unit", "25 ₽ → 25 €")]),
        (delivery + " Упаковка стоит 25 €.", "Фасовка стоит 25 ₽. " + delivery,
         [("unit", "25 € → 25 ₽")]),
        ("Доставка стоит 25 €. Упаковка стоит 25 ₽.", delivery + " Упаковка стоит 25 €.",
         [("unit", "25 ₽ → 25 €")]),
        ("Груз 49 кг.", "Груз 49 кг. Тариф 49 €. Задержка 49 секунд.",
         [("added", "49 €"), ("added", "49 секунд")]),
        ("Груз 49 кг. Тариф 49 €. Задержка 49 секунд.", "Груз 49 кг.",
         [("lost", "49 €"), ("lost", "49 секунд")]),
        ("Масса 240 кг.", "Масса 240 рублей.", [("unit", "240 кг → 240 рублей")]),
        ("Масса 240 кг. Цена 240 рублей.", "Масса 240 кг. Цена 241 рубль.",
         [("lost", "240 рублей"), ("added", "241 рубль")]),
        ("Масса 240 кг. Цена 241 рубль.", "Масса 240 кг. Цена 240 рублей.",
         [("lost", "241 рубль"), ("added", "240 рублей")]),
    ]:
        yield old, new, expected, False


class TypedPriceTest(unittest.TestCase):
    def test_same_price_service(self):
        access = "Доступ стоит 21 рубль."
        parking = "Парковка стоит 21 рубль."
        both = access + " " + parking
        rows = []
        for before, after, amount in [
            (access, both, "21 рубль"),
            (access, parking + " " + access, "21 рубль"),
            ("Доставка стоит 150 ₽.", "Упаковка стоит 150 рублей. Доставка стоит 150 ₽.", "150 рублей"),
            ("Прокат стоит 150 рублей.", "Прокат стоит 150 рублей. Хранение стоит 150 ₽.", "150 ₽"),
            ("Установка — 15 €.", "Монтаж — 15 евро. Уборка: 15 €.", "15 €"),
            ("Страхование стоит 100 рублей.", "Страховка стоит 100 ₽. Ремонт обойдётся в 100 рублей.", "100 рублей"),
            (access, access + " Парковка стоит 22 рубля.", "22 рубля"),
            (both, parking + " " + access, None),
            (access, access + " Доступ стоит 21 ₽.", None),
            (access, access + " Он стоит 21 рубль.", None),
            (access, access + " Цена доступа — 21 рубль.", None),
            (parking, parking + " Стоянка стоит 21 ₽.", None),
            (access, access + " Парковкастоит 21 рубль.", None),
            (access, access + " Парковка стоит 21 рубль?", None),
            (access, access + " Парковка стоит 21 рубль в час.", None),
            ("Доступ и парковка стоят по 21 рублю.", both, None),
            ("Вес 21 кг. " + access, "Вес 21 кг. " + access + " Парковка стоит 21 ₽?", None),
            ("Вес 21 кг. " + access, "Вес 21 кг. " + access + " Вход стоит 21 ₽.", None),
            ("Вес 21 кг. Доступ и парковка стоят по 21 рублю.", "Вес 21 кг. " + both, None),
        ]:
            rows.append((before, after, "added", amount))
            rows.append((after, before, "lost", amount))

        reports = json.loads(subprocess.run(
            ["node", str(ROOT / "scripts/facts_adapter.js")],
            input=json.dumps([row[:2] for row in rows]).encode(), capture_output=True, check=True,
        ).stdout)
        self.assertEqual(len(reports), len(rows))
        for (before, after, kind, amount), js in zip(rows, reports):
            with self.subTest(before=before, after=after):
                result = cf.compare(before, after)
                self.assertEqual(js, {"result": result, **{k: getattr(cf, k)(result)
                                      for k in ("render", "receipt", "receipt_hint")}})
                # A shorter restatement can still trigger the existing «fewer» advisory.
                expected = [] if amount is None else [{"kind": kind, "what": "число", "detail": amount}]
                self.assertEqual(result["errors"], expected)

    def test_directions_and_full_reports(self):
        rows = list(directions())
        reports = json.loads(subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                             input=json.dumps([x[:2] for x in rows]).encode(), capture_output=True, check=True).stdout)
        self.assertEqual(len(reports), len(rows))
        for i, ((b, a, expected, clean), js) in enumerate(zip(rows, reports)):
            with self.subTest(i=i, b=b, a=a):
                r = cf.compare(b, a)
                py = {"result": r, **{k: getattr(cf, k)(r) for k in ("render", "receipt", "receipt_hint")}}
                self.assertEqual(py, js)
                self.assertCountEqual([(e["kind"], e["detail"]) for e in r["errors"]], expected)
                self.assertEqual(r["service"], [])
                self.assertEqual(r["checks"], [])
                if not clean:
                    if any(k != "lost" for k, _ in expected):
                        self.assertEqual(py["receipt"], "")

    def test_ambiguous_units_keep_their_check_level(self):
        for b, a, label in [
            ("Цена 5 рублей. Встреча в 5 часов.", "Цена 5 рублей. Встреча в 5:00.", "время"),
            ("Цена 5 рублей. Встреча через 5 часов.", "Цена 5 рублей. Встреча в 5 часов.", "время"),
            ("Цена 17 рублей. Комиссия 17 ¥.", "Цена 17 рублей. Комиссия 17 JPY.", "валюта"),
            ("Вес 17 кг. Доставка стоит 17 ¥.", "Вес 17 кг. Доставка стоит 17 JPY.", "валюта"),
        ]:
            for left, right in ((b, a), (a, b)):
                with self.subTest(left=left, right=right):
                    r = cf.compare(left, right)
                    self.assertEqual(r["errors"], [])
                    self.assertEqual([(c["kind"], c["what"]) for c in r["checks"]], [("unit", label)])
                    js = json.loads(subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                             input=json.dumps([[left, right]]).encode(), capture_output=True, check=True).stdout)
                    self.assertEqual(js, [{"result": r, **{k: getattr(cf, k)(r)
                                      for k in ("render", "receipt", "receipt_hint")}}])

    def test_existing_amount_rewritten_rather_than_added(self):
        # Only the new hard claims are forbidden here; the old checker does not implement
        # every word-number or cross-scale conversion and may already report a separate loss.
        rows = [
            ("Тара весит полкилограмма. Стоимость 500 рублей.",
             "Тара весит 500 г. Стоимость 500 рублей.", "500 г"),
            ("Тара весит 1 кг. Стоимость 1000 рублей.",
             "Тара весит 1000 г. Стоимость 1000 рублей.", "1000 г"),
            ("Вход стоит полтысячи рублей. Партия весит 500 кг.",
             "Вход стоит 500 рублей. Партия весит 500 кг.", "500 рублей"),
            ("Вход стоит полтысячи рублей, партия весит 500 кг.",
             "Вход стоит 500 рублей, партия весит 500 кг.", "500 рублей"),
            ("Очередь длится полчаса. Билет стоит 30 рублей.",
             "Очередь длится 30 минут. Билет стоит 30 рублей.", "30 минут"),
            ("Лента длиной 1 метр. Комиссия 100 рублей.",
             "Лента длиной 100 см. Комиссия 100 рублей.", "100 см"),
            ("Налили пол-литра. Бутылка стоит 500 рублей.",
             "Налили 500 мл. Бутылка стоит 500 рублей.", "500 мл"),
        ]
        js = json.loads(subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
             input=json.dumps([r[:2] for r in rows]).encode(), capture_output=True, check=True).stdout)
        self.assertEqual(len(js), len(rows))
        for (b, a, amount), rep in zip(rows, js):
            with self.subTest(b=b, a=a):
                r = cf.compare(b, a)
                self.assertNotIn(("added", amount), [(e["kind"], e["detail"]) for e in r["errors"]])
                self.assertEqual(rep, {"result": r, **{k: getattr(cf, k)(r)
                                 for k in ("render", "receipt", "receipt_hint")}})


if __name__ == "__main__":
    unittest.main()
