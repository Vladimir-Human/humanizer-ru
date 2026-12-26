"""Public behavioral acceptance checks. No LLM, network, private corpus, or auto-blessing."""
import copy
import json
import hashlib
import re
import unittest
from collections import Counter
from pathlib import Path

from test_facts_extended import cf

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
LEVELS = ("errors", "checks", "service")
ROUND3 = (
    "D1 D2 D6 D7 D8 D8-control D9 D9-control D10 D11 D13 D14 D17 D26 "
    "D26-control K25-inn K25-order K25-law K25-groups K25-digit"
).split()
ALL = ({str(i) for i in range(1, 61)}
       | {f"R{i}{s}" for i in range(1, 11) for s in ("", "-safe")}
       | {"round3-" + suffix for suffix in ROUND3})
BOUNDARIES = {"3", "21", "52", "54", "60", "R2", "R4", "R6", "round3-D1"}
INACTIVE = {"58", "round3-K25-law"}
CLEAN = {"level": "clean"}


def unique_object(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def read_json(name):
    return json.loads((DATA / name).read_text(encoding="utf-8"), object_pairs_hook=unique_object)


def index_cases(cases):
    if not isinstance(cases, list):
        raise ValueError("acceptance.json must contain a list")
    by_id = {}
    for row in cases:
        key = row["id"]
        if key not in ALL or key in by_id:
            raise ValueError(f"duplicate or unknown case: {key!r}")
        if not all(isinstance(row[s], str) and row[s].strip()
                   for s in ("before", "after", "expected", "status", "reason")):
            raise ValueError(f"incomplete case: {key}")
        by_id[key] = row
    if set(by_id) != ALL:
        raise ValueError(f"missing: {sorted(ALL.difference(by_id))}")
    return by_id


def norm(text):
    # Common typography and case are not evidence of changed Russian words.
    # Keep the exact sequence of digits, punctuation and line breaks.
    return text.casefold().replace("ё", "е").replace("\xa0", " ").replace("\u202f", " ")


def matches(spec, actual):
    kind, subject, *needles = spec
    if actual["kind"] != kind or norm(actual["what"]) != norm(subject) or not needles:
        return False
    detail = actual["detail"]
    if not isinstance(detail, str):
        return False
    offset = 0
    for needle in needles:
        if not needle:
            return False
        literal = needle.startswith(("https://", "http://"))
        haystack = detail if literal else norm(detail)
        wanted = needle if literal else norm(needle)
        # A decimal or ID cannot be satisfied by a numeric prefix/suffix of
        # another value. Punctuation-bearing reasons intentionally stay literal.
        pattern = (r"(?<!\d)" if wanted[0].isdigit() else "") + re.escape(wanted)
        if wanted[-1].isdigit():
            pattern += r"(?!\d)"
        hit = re.compile(pattern).search(haystack, offset)
        if hit is None:
            return False
        offset = hit.end()
    return True


def covers(specs, items):
    if not specs:
        return not items
    return any(matches(specs[0], item) and covers(specs[1:], items[:i] + items[i+1:])
               for i, item in enumerate(items))


def assert_contract(tc, report, spec):
    level = "error" if report["errors"] else "check" if report["checks"] else "clean"
    tc.assertEqual(level, spec["level"])
    for bucket in LEVELS:
        items = report[bucket]
        expected = spec.get(bucket, [])
        tc.assertIsInstance(items, list)
        # Check multiplicity before pairing anchors: one actual item cannot be
        # used as evidence for two sides of a change or an unrelated second row.
        tc.assertEqual(Counter(x["kind"] for x in items), Counter(s[0] for s in expected), bucket)
        tc.assertTrue(covers(expected, items), (bucket, expected, items))


def assert_receipts(tc, report):
    receipt = cf.receipt(report)
    hint = cf.receipt_hint(report)
    tc.assertIsInstance(receipt, str)
    tc.assertIsInstance(hint, str)
    tc.assertTrue(hint.strip())
    combined = norm(receipt + "\n" + hint)
    # These claims are stronger than a deterministic checker can support.
    tc.assertNotRegex(combined, r"(?:все (?:исходные )?факты (?:сохранены|проверены)|"
                                r"смысл (?:полностью )?сохранен|фактических ошибок точно нет|"
                                r"(?:числа|даты|имена|ссылки|отрицания) (?:не изменились|сохранены))")
    if report["errors"] or report["checks"]:
        tc.assertNotRegex(combined, r"ошибок и предупреждений нет|расхождений нет")
        tc.assertNotRegex(norm(hint), r"^строка для заметок\s*:")
    if report["checks"]:
        tc.assertRegex(norm(hint), r"(?:проверь|проверить) вручную")
    if report["errors"]:
        tc.assertRegex(norm(hint), r"исправ|верни|исправь|повтор|снова")
    if not report["errors"] and not report["checks"]:
        tc.assertTrue(receipt.strip())
        tc.assertRegex(combined, r"(?:смысл|авторств|вручную)")


def validate_result_batch(ids, replies):
    """Public adapter boundary: one ordered reply per original pair; never zip-truncate."""
    ids, replies = list(ids), list(replies)
    if not ids or len(ids) != len(set(ids)) or len(replies) != len(ids):
        raise ValueError("incomplete or duplicate acceptance result batch")
    for key, reply in zip(ids, replies):
        if not isinstance(reply, dict) or reply.get("id") != key:
            raise ValueError("missing, duplicated or reordered acceptance reply")
        if not all(isinstance(reply.get(k), list) for k in LEVELS):
            raise ValueError("incomplete comparison report")


class PublicAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = index_cases(read_json("acceptance.json"))
        cls.oracle = read_json("signals.json")

    def test_manifest_is_closed(self):
        self.assertEqual(self.oracle["format"], 1)
        mandatory = self.oracle["mandatory"]
        self.assertEqual(set(self.oracle["boundaries"]), BOUNDARIES)
        self.assertEqual(set(self.oracle["inactive"]), INACTIVE)
        self.assertEqual(set(mandatory), ALL - BOUNDARIES - INACTIVE)
        self.assertEqual((len(self.rows), len(mandatory), len(BOUNDARIES), len(INACTIVE)),
                         (100, 89, 9, 2))
        digest = hashlib.sha256()
        for key in sorted(self.rows):
            for field in ("id", "before", "after", "expected", "status"):
                raw = self.rows[key][field].encode("utf-8")
                digest.update(str(len(raw)).encode("ascii") + b":" + raw)
        self.assertEqual(digest.hexdigest(), self.oracle["public_fixture_fields_sha256"])
        docs = (HERE.parent / "docs" / "limitations.md").read_text(encoding="utf-8")
        for group, status in (("mandatory", "обязательно"), ("boundaries", "граница"),
                              ("inactive", "эксперимент")):
            for key, spec in self.oracle[group].items():
                with self.subTest(case=key):
                    row = self.rows[key]
                    self.assertEqual(row["status"], status)
                    self.assertEqual(row["expected"], spec["level" if group == "mandatory" else "target"])
                    if group != "mandatory":
                        self.assertIn("| " + key + " |", docs)
                        self.assertTrue(spec["reason"])
                        self.assertTrue(spec["control"])
                        self.assertEqual(spec["observed"], "clean")
                        self.assertEqual(spec["target"], "ambiguous" if key == "60" else "check")

    def test_mandatory_evidence(self):
        for key, spec in self.oracle["mandatory"].items():
            with self.subTest(case=key):
                row = self.rows[key]
                report = cf.compare(row["before"], row["after"])
                assert_contract(self, report, spec)
                assert_receipts(self, report)
                if key == "round3-D26-control":
                    self.assertIn("120", cf.receipt(report))

    def test_documented_misses_are_not_detections(self):
        for group in ("boundaries", "inactive"):
            for key, spec in self.oracle[group].items():
                with self.subTest(case=key):
                    row = self.rows[key]
                    report = cf.compare(row["before"], row["after"])
                    assert_contract(self, report, {"level": spec["observed"]})
                    assert_receipts(self, report)
                    control = spec["control"]
                    if len(control) == 1:
                        self.assertTrue(control[0].startswith("@"))
                        safe = self.rows[control[0][1:]]
                        self.assertEqual(safe["expected"], "clean")
                        pair = [safe["before"], safe["after"]]
                    else:
                        self.assertEqual(len(control), 2)
                        pair = control
                    assert_contract(self, cf.compare(*pair), CLEAN)

    def test_source_against_itself(self):
        for key, row in self.rows.items():
            with self.subTest(case=key):
                assert_contract(self, cf.compare(row["before"], row["before"]), CLEAN)

    def test_oracle_rejects_bad_reports(self):
        spec = self.oracle["mandatory"]["23"]
        good = {"errors": [], "checks": [{"kind": "date_binding", "what": "привязка дат",
                "detail": "Иван: 5 мая → 6 мая; Пётр: 6 мая → 5 мая"}], "service": []}
        assert_contract(self, good, spec)
        for mutation in ("lost-warning", "wrong-kind", "wrong-owner", "wrong-channel",
                         "duplicate", "wrong-subject", "reversed"):
            with self.subTest(mutation=mutation):
                bad = copy.deepcopy(good)
                item = bad["checks"][0]
                if mutation == "lost-warning":
                    bad["checks"].clear()
                elif mutation == "wrong-kind":
                    item["kind"] = "modality"
                elif mutation == "wrong-owner":
                    item["detail"] = item["detail"].replace("Пётр", "Антон")
                elif mutation == "wrong-channel":
                    bad["service"].append(bad["checks"].pop())
                elif mutation == "duplicate":
                    bad["checks"].append(item.copy())
                elif mutation == "wrong-subject":
                    item["what"] = "валюта"
                else:
                    item["detail"] = "Иван: 6 мая → 5 мая; Пётр: 5 мая → 6 мая"
                with self.assertRaises(AssertionError):
                    assert_contract(self, bad, spec)
        ids = ["first", "next"]
        reports = [dict(good, id=k) for k in ids]
        validate_result_batch(ids, reports)
        for broken in (reports[:-1], reports[::-1], [reports[0], reports[0]]):
            with self.assertRaises(ValueError):
                validate_result_batch(ids, broken)
        rows = list(self.rows.values())
        for broken in ([], rows[1:], rows[:-1] + [rows[0]]):
            with self.assertRaises(ValueError):
                index_cases(broken)

    def test_calendar_and_amount_controls(self):
        cases = [
            ("calendar", "Встреча 5 марта.", "Встреча 05.03.",
             "Встреча 06.03.", ("5 марта", "06.03")),
            ("ordinal", "Это второй этап.", "Это 2-й этап.",
             "Это 3-й этап.", ("второй", "3")),
            ("fraction", "Доля 0,1234567890123.", "Доля 0,12345678901230.",
             "Доля 0,1234567890124.", ("0,1234567890123", "0,1234567890124")),
            ("account", "Счёт 00702810400000001234.", "Счёт 00702 810 4 0000 0001234.",
             "Счёт 00702810400000001235.", ("00702810400000001234", "00702810400000001235")),
            ("currency", "Платёж 40 JPY.", "Платёж: 40 JPY.",
             "Платёж 40 CNY.", ("JPY", "CNY")),
        ]
        for label, source, safe, wrong, anchors in cases:
            with self.subTest(case=label):
                assert_contract(self, cf.compare(source, safe), CLEAN)
                assert_contract(self, cf.compare(source + " Запись закрыта.",
                                                "Запись закрыта. " + source), CLEAN)
                result = cf.compare(source, wrong)
                self.assertTrue(result["errors"], result)
                self.assertFalse(result["service"])
                details = [norm(s["detail"]) for s in result["errors"]]
                for anchor in anchors:
                    self.assertTrue(any(norm(anchor) in detail for detail in details), (label, anchor, details))
        for label, original, correction in [
            ("version", "Версия 05.03.", "Версия 5 марта."),
            ("coefficient", "Коэффициент 05.03.", "Коэффициент 5 марта."),
        ]:
            with self.subTest(case=label):
                assert_contract(self, cf.compare(original, original), CLEAN)
                result = cf.compare(original, correction)
                self.assertTrue(result["errors"] or result["checks"], result)
                detail = " ".join(s["detail"] for s in result["errors"] + result["checks"])
                self.assertTrue("05.03" in detail or "5 марта" in detail, detail)
        for sep in ("\xa0", "\u202f", " "):
            plain = "Счёт 40702810400000001234"
            grouped = "Счёт " + sep.join(("40702", "810", "4", "0000", "0001234"))
            assert_contract(self, cf.compare(plain, grouped), CLEAN)
        plain = "Счёт 40702810400000001234"
        broken = "Счёт 4070281040\n0000001234"
        result = cf.compare(plain, broken)
        self.assertTrue(any(s["kind"] in {"lost", "changed"} and "40702810400000001234" in s["detail"]
                            for s in result["errors"]), result)

    def test_day_only_swap_preserves_each_owners_year(self):
        original = "Иван приедет 5 мая 2027 года. Пётр приедет 6 мая 2028 года."
        reorder = "Пётр приедет 6 мая 2028 года. Иван приедет 5 мая 2027 года."
        after = "Иван приедет 6 мая 2027 года. Пётр приедет 5 мая 2028 года."
        assert_contract(self, cf.compare(original, original), CLEAN)
        assert_contract(self, cf.compare(original, reorder), CLEAN)
        result = cf.compare(original, after)
        bindings = [s for s in result["errors"] + result["checks"]
                    if s["kind"] == "date_binding"]
        self.assertTrue(bindings, result)
        detail = norm(" ".join(s["detail"] for s in bindings))
        for anchor in ("Иван", "Пётр", "5 мая", "6 мая"):
            self.assertIn(norm(anchor), detail)

    def test_quote_cutoffs_and_safe_negation(self):
        for n in (79, 80, 81, 4096):
            with self.subTest(length=n):
                # Keep the two alternative tails the same length and invisible
                # to a prefix-only comparator. Length counts code points.
                prefix = "а" * (n - len(" ушёл"))
                source = 'Он сказал: "' + prefix + ' ушёл".'
                after = 'Он сказал: "' + prefix + ' спал".'
                assert_contract(self, cf.compare(source, source), CLEAN)
                result = cf.compare(source, after)
                self.assertTrue(any(s["what"] == "цитата" and "ушёл" in s["detail"]
                                    for s in result["errors"]), result)
                self.assertTrue(any(s["what"] == "цитата" and "спал" in s["detail"]
                                    for s in result["errors"] + result["checks"]), result)
        for original in ('Он сказал: "Мы ждём ответа.', "Не стоит ли проверить договор?",
                         "Это не только договор, но и приложение."):
            assert_contract(self, cf.compare(original, original), CLEAN)
        assert_contract(self, cf.compare("Не стоит ли проверить договор?",
                                         "Договор не стоит ли проверить?"), CLEAN)

    def test_inactive_law_controls(self):
        by_subject = "Проценты по ст. 395 ГК РФ. Убытки по ст. 395 ГК РФ."
        reordered = "Убытки по ст. 395 ГК РФ. Проценты по ст. 395 ГК РФ."
        assert_contract(self, cf.compare(by_subject, reordered), CLEAN)


if __name__ == "__main__":
    unittest.main()
