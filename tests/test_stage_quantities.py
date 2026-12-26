"""Public RC6 oracles for factual stage/step quantities. No model, network or skip."""
import json
from pathlib import Path
import re
import runpy
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
FORMATTERS = ("render", "receipt", "receipt_hint")


def clauses(body, labels=(4, 7), noun="этапе"):
    return ", ".join(("На" if i == 0 else "на") + " " + noun + " " + str(label)
                     + " " + tail for i, (label, tail) in enumerate(zip(labels, body))) + "."


def witnesses(*rows, name="этап"):
    return tuple((name, str(label), str(old), str(new)) for label, old, new in rows)


def cases():
    # An empty expectation is clean; None forbids a stage accusation but allows
    # an independent quotation, unit, ordinary-number or code diagnostic.
    swap = witnesses((4, 9, 11), (7, 11, 9))
    for action, unit in (("упаковали", "коробок"), ("проверили", "заявок"),
                         ("изготовили", "деталей"), ("выдали", "рублей"),
                         ("оцифровали", "плёнок")):
        tails = [f"{action} {n} {unit}" for n in (9, 11)]
        yield action, clauses(tails), clauses(tails[::-1]), swap
        yield action + "-reorder", clauses(tails), clauses(tails[::-1], (7, 4)), ()
    tails = ["упаковали 9 коробок", "упаковали 11 коробок"]
    left = clauses(tails)
    right = clauses(tails[::-1])
    yield "swapped-and-reordered", left, clauses(tails, (7, 4)), swap
    yield "same-value-reorder", clauses(tails[:1]*2), clauses(tails[:1]*2, (7, 4)), ()
    yield "same-text", left, left, ()
    yield "roman-steps", clauses(tails, ("IV", "VII"), "шаге"), clauses(
        tails[::-1], (4, 7), "шаге"), witnesses((4, 9, 11), (7, 11, 9), name="шаг")
    # 1/2/5 use three different grammatical count forms. The nouns are not
    # interchangeable by prefix: whole amount phrases move, not naked digits.
    forms = ["упаковали 1 коробку", "упаковали 2 коробки", "упаковали 5 коробок"]
    yield "three-forms", clauses(forms, (4, 7, 8)), clauses(forms[1:]+forms[:1], (4, 7, 8)), witnesses(
        (4, 1, 2), (7, 2, 5), (8, 5, 1))
    yield "three-forms-reorder", clauses(forms, (4, 7, 8)), clauses(
        forms[::-1], (8, 7, 4)), ()
    yield "new-action", left, right.replace("упаковали", "заказали", 1), None
    yield "new-count-noun", left, right.replace("коробок", "коробочек", 1), None
    yield "similar-prefix-noun", left, right.replace("коробок", "коробочек"), None
    yield "known-unit-changed", left.replace("коробок", "рублей"), right.replace(
        "коробок", "рублей").replace("рублей", "долларов", 1), None
    yield "hedge", left.replace("упаковали ", "упаковали примерно "), right.replace(
        "упаковали ", "упаковали примерно "), None
    yield "repeated-label", clauses(tails, (4, 4)), clauses(tails[::-1], (4, 4)), None
    yield "two-values", clauses(["упаковали 9 и 11 коробок"]*2), clauses(
        ["упаковали 11 и 9 коробок"]*2), None
    yield "reference", left.replace("На этапе", "См. этап").replace("на этапе", "см. этап"), (
        right.replace("На этапе", "См. этап").replace("на этапе", "см. этап")), None
    yield "section-only", "### Этап 4\n\nУпаковали 9 коробок.\n\n### Этап 7\n\nУпаковали 11 коробок.", (
        "### Этап 7\n\nУпаковали 11 коробок.\n\n### Этап 4\n\nУпаковали 9 коробок."), ()
    for name, wrapper in (("quote", "В записи сказано: «{}»"), ("inline", "`{}`"),
                          ("fence", "```text\n{}\n```")):
        yield name, wrapper.format(left), wrapper.format(right), None
    yield "outside-code", "`запись`. " + left, "`запись`. " + right, swap
    yield "total-outside", "Всего упаковали 20 коробок. " + left, right + " Всего упаковали 20 коробок.", swap
    yield "neutral-intro", "См. пояснения. " + left, "См. пояснения. " + right, swap


def extra_cases():
    # Separate challenges beyond the initial RC6 reproduction, including the
    # teen exception and amounts ending in 1 or 2. Do not infer noun identity
    # from an arbitrary shared substring or an edited clause.
    plain = clauses(["упаковали 9 коробок", "упаковали 11 коробок"])
    flipped = clauses(["упаковали 11 коробок", "упаковали 9 коробок"])
    third = clauses(["упаковали 19 коробок", "упаковали 20 коробок"], (3, 8))
    for name, prefix, suffix in (("quote-inner", "Он сказал: «Итог. ", " Конец»."),
                                 ("inline-inner", "`Итог. ", " Конец`.")):
        yield name, prefix + plain + suffix, prefix + flipped + suffix, None
    # Closed code-fence data must neither supply relations nor disable an
    # independent exchange in real prose. Its stage IDs intentionally overlap.
    literal = "```text\n" + third.replace("этапе 3", "этапе 4") + "\n```\n"
    assert literal.splitlines()[0] == "```text" and literal.splitlines()[-1] == "```"
    malformed = literal.replace("\n", r"\n")
    yield "literal-escape-not-fence", malformed + plain, malformed + flipped, None
    yield "factual-after-code", literal + plain, literal + flipped, witnesses(
        (4, 9, 11), (7, 11, 9))
    for teen in (11, 12, 13, 14):
        for other, form in ((21, "коробку"), (22, "коробки")):
            tails = [f"упаковали {teen} коробок", f"упаковали {other} {form}"]
            yield f"teen-{teen}-{other}", clauses(tails), clauses(tails[::-1]), witnesses(
                (4, teen, other), (7, other, teen))
    for name, a, b in (
        ("other-root", ["упаковали 1 коробку", "упаковали 5 коробок"],
         ["упаковали 5 пробирок", "упаковали 1 пробирку"]),
        ("diminutive", ["упаковали 1 коробку", "упаковали 5 коробок"],
         ["упаковали 5 коробочек", "упаковали 1 коробочку"]),
        ("teen-bad-form", ["упаковали 11 коробку", "упаковали 22 коробки"],
         ["упаковали 22 коробки", "упаковали 11 коробку"]),
        ("hedge-added", ["проверили 9 заявок", "проверили 11 заявок"],
         ["проверили до 11 заявок", "проверили 9 заявок"]),
        ("replaced-action", ["выдали 9 рублей", "выдали 11 рублей"],
         ["вернули 11 рублей", "вернули 9 рублей"]),
        ("currency-mixed", ["выдали 9 рублей", "выдали 11 долларов"],
         ["выдали 11 долларов", "выдали 9 рублей"]),
        ("steps-as-units", ["упаковали 9 коробок на палету", "упаковали 11 коробок за смену"],
         ["упаковали 11 коробок за смену", "упаковали 9 коробок на палету"]),
    ):
        yield name, clauses(a), clauses(b), None


def relay_cases():
    # Added only after the 99-direction run: these are regression controls
    # from an observed failure, not retroactively part of that blind matrix.
    plain = clauses(["упаковали 9 коробок", "упаковали 11 коробок"])
    flipped = clauses(["упаковали 11 коробок", "упаковали 9 коробок"])
    for name, wrap in (("md", "> Итог. {}"),
                       ("multiline", "Он сказал: «Итог.\n{}\nКонец».")):
        yield "relay-" + name, wrap.format(plain), wrap.format(flipped), None
        # Quoted labels collide with factual labels, so an overly broad mask
        # or an unfiltered duplicate test would silence the real exchange.
        prefix = wrap.format(plain) + "\n\n"
        yield "relay-outside-" + name, prefix + plain, prefix + flipped, witnesses(
            (4, 9, 11), (7, 11, 9))


def directions():
    for name, a, b, expected in (*cases(), *extra_cases(), *relay_cases()):
        yield name+"/f", a, b, expected
        if a != b:
            rev = tuple((k, label, y, x) for k, label, x, y in expected) if expected else expected
            yield name+"/r", b, a, rev


def relation(row):
    # Do not require a particular severity or lock the rendered sentence.
    # Ordinary lost/added numbers, quote/code findings, etc. are not witnesses.
    what = row["what"].casefold()
    return (re.search(r"этап|шаг", what) is not None
            or re.search(r"привяз|связ", what) is not None)


def has_token(text, number):
    return re.search(r"(?<!\w)" + re.escape(number) + r"(?!\w)", text) is not None


class TestStageQuantities(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = list(directions())
        cls.py = []
        api = runpy.run_path(str(ROOT / "skills/humanizer-ru/scripts/check_facts.py"))
        for _, a, b, _ in cls.rows:
            result = api["compare"](a, b)
            cls.py.append(dict(result=result, **{k: api[k](result) for k in FORMATTERS}))
        reply = subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                               input=json.dumps([(a,b) for _,a,b,_ in cls.rows]).encode("ascii"),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=90)
        cls.js = json.loads(reply.stdout)

    def semantics(self, payloads):
        self.assertEqual(len(self.rows), len(payloads))
        for (name, _a, _b, expected), out in zip(self.rows, payloads):
            with self.subTest(case=name):
                r = out["result"]
                rows = r["errors"] + r["checks"]
                findings = [d for d in rows if relation(d)]
                if expected == ():
                    self.assertEqual(([], [], []), (r["errors"], r["checks"], r["service"]), r)
                elif expected is None:
                    self.assertFalse(findings, r)
                else:
                    for kind, label, old, new in expected:
                        self.assertTrue(any(kind in d["what"] + " " + d["detail"]
                                            and has_token(d["detail"], label)
                                            and has_token(d["detail"], old)
                                            and has_token(d["detail"], new)
                                            for d in findings), ((kind, label, old, new), r))

    def test_python(self):
        self.semantics(self.py)

    def test_javascript(self):
        self.semantics(self.js)

    def test_complete_parity(self):
        self.assertEqual(len(self.rows), len(self.js))
        for (name, *_), a, b in zip(self.rows, self.py, self.js):
            with self.subTest(case=name):
                self.assertEqual(a, b)


if __name__ == "__main__":
    unittest.main()
