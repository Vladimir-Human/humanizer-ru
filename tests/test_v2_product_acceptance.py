# START_MODULE_CONTRACT
# PURPOSE: Exercise confirmed article boundaries and explicit ordinal membership through
#          public interfaces, without using archive data or trusting one engine as oracle.
# SCOPE: Track raw and scoped reports separately; do not certify editor quality or deployment.
# DEPENDS: stdlib, Node, published facts engines, local tools CLI.
# LINKS: R-FACTS; R-FACTS.explicit-rank; R-NOTES-NOT-TEXT; M-RC-CLI; M-SITE-FACTS.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# article_cases/rank_cases: synthetic public contrasts, independent expected outcomes.
# TestScopedArticle: real local CLI dispatch; TestExplicitRanks: standalone vs site JS.
# END_MODULE_MAP
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest


# Scope oracle: source / answer, operator-confirmed line ranges on each side,
# exact independent article strings, and an affirmative semantic witness.
HEADING = "# «Медная пристань»"
AUTHOR = "Запись подписала Нина Корнеева."
QUOTE = "Лоцман сказал: «Ждём большой воды»."
BODY = "\n".join((HEADING, AUTHOR, QUOTE))
NOTE = "Убрал повтор: было 76 знаков."
BOT = "Готово, вот текст:"
SEP = "\n---\n"
TITLE = "Медная пристань"
NAME = "Нина"
SPEECH = "Ждём большой воды"


def article_cases():
    def case(name, a, b, ranges_a=(), ranges_b=(), body_a=None, body_b=None, witness=None):
        return (name, a, b, ranges_a, ranges_b, a if body_a is None else body_a,
                b if body_b is None else body_b, witness)
    note_copy = BODY + SEP + NOTE
    yield case("source-wrapper", note_copy, BODY, ("4:5",), (), BODY, BODY, ())
    yield case("answer-wrapper", BODY, note_copy, (), ("4:5",), BODY, BODY, ())
    yield case("independent-locations", BOT + "\n" + BODY, note_copy, ("1:1",), ("4:5",),
               BODY, BODY, ())
    # A missing fact repeated verbatim in a confirmed note is still lost from the article.
    for id_, lost, retained, evidence in (
        ("title", HEADING, "\n".join((AUTHOR, QUOTE)), TITLE),
        ("byline", AUTHOR, "\n".join((HEADING, QUOTE)), NAME),
        ("quotation", QUOTE, "\n".join((HEADING, AUTHOR)), SPEECH),
    ):
        yield case("hidden-" + id_, BODY, retained + SEP + "Сверил фразу: " + lost, (), ("3:4",),
                   BODY, retained, (evidence,))
    # Without operator confirmation, preserve source and answer in FULL even if they resemble notes.
    faq = "Записи кончились." + SEP + "Кто проверил шумомер «Лира»?"
    yield case("ambiguous-question", faq, "Записи кончились.", witness=("Лира",))
    quoted = "На стене надпись:" + SEP + "«Могу сократить маршрут?»"
    yield case("author-dialogue", quoted, quoted, witness=())
    code = "Образец:\n```text\nГотово, вот текст:\n---\nУбрал повтор.\n```"
    yield case("literal-delimiter-in-fence", code, code, witness=())
    yield case("no-exclusion", BODY, note_copy)
    mid = AUTHOR + "\nПримечание: 85 строк.\n" + QUOTE
    yield case("middle-line", mid, AUTHOR + "\n" + QUOTE, ("2:2",), (),
               AUTHOR + "\n" + QUOTE, AUTHOR + "\n" + QUOTE, ())
    multi = BOT + "\n" + BODY + SEP + NOTE
    yield case("multiple-boundaries", multi, BODY, ("1:1", "5:6"), (), BODY, BODY, ())


ILLEGAL = (("1:3",), ("0:1",), ("2:1",), ("3:4",))


def rank_cases():
    # Oracle = clean, lost/added stage value, quotation/code alarm, or a real body change
    # independent of the stage representation. No requirement on prose of diagnostics.
    def pair(name, a, b, expected, reverse):
        yield name, a, b, expected
        yield name + "-reverse", b, a, reverse
    for noun, order, label in (("Этап", "четвёртый", "4-й"), ("Шаг", "седьмой", "7-й")):
        term = noun.lower()
        first = noun + " " + order + ": сверили журнал."
        equivalent = order.capitalize() + " " + term + ": сверили журнал."
        digits = label + " " + term + ": сверили журнал."
        yield from pair(term + "-equivalent", first, equivalent, ("clean",), ("clean",))
        yield from pair(term + "-numeric", first, digits, ("clean",), ("clean",))
        yield from pair(term + "-missing", first, "Затем сверили журнал.", ("lost-rank",), ("added-rank",))
    # The presence and order of surrounding actions do not assert ordinal membership.
    start, end = "Начали подготовку.\n\n", "\n\nПотом открыли смену."
    yield from pair("chronology-not-membership", start + "Этап пятый: сняли отсчёт." + end,
                    start + "Затем сняли отсчёт." + end, ("lost-rank",), ("added-rank",))
    yield from pair("head-type", "Этап пятый: открыли зал.", "Шаг пятый: открыли зал.",
                    ("type-change",), ("type-change",))
    yield from pair("new-rank", "Этап пятый: открыли зал.", "Этап шестой: открыли зал.",
                    ("type-change",), ("type-change",))
    a, b = "Шаг седьмой: взяли 24 пробы.", "Седьмой шаг: взяли 29 проб."
    yield from pair("real-value", a, b, ("other", "24", "29"), ("other", "29", "24"))
    a, b = "Этап четвёртый: пришла Вера Белова.", "Четвёртый этап: пришла Анна Рыбина."
    yield from pair("real-name", a, b, ("body-name", "Вера", "Белова"), ("body-name", "Анна", "Рыбина"))
    for desc, template, field in (
        ("speech", "Она произнесла: «{}».", "цитата"),
        ("inline-code", "Шаблон: `{}`.", "код"),
        ("fenced-code", 'Шаблон:\n```python\nprint("{}")\n```', "блок кода"),
    ):
        a, b = (template.format(t) for t in ("Этап четвёртый: звонок", "Четвёртый этап: звонок"))
        yield from pair(desc, a, b, ("literal", field), ("literal", field))
    # Content within quotes/code can neither supply nor absorb the *outside* explicit label.
    inner = ' \n\n```python\nprint("Этап пятый: открыли зал.")\n```'
    yield from pair("independent-of-code", "Этап пятый: открыли зал." + inner,
                    "Затем открыли зал." + inner, ("lost-rank",), ("added-rank",))
    # Keep the limited, documented exception for three consecutive dated narrative labels.
    a = "\n\n".join("%s в %s году открыли мастерскую." % (h, y) for h, y in zip(
        ("Первый этап", "Второй этап", "Третий этап"), (2011, 2014, 2018)))
    b = "\n\n".join("В %s году открыли мастерскую." % y for y in (2011, 2014, 2018))
    yield "dated-scaffold", a, b, ("narrative",)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/humanizer-ru/scripts/check_facts.py"
# The dispatch and checker are the actual package modules. Extend only the package
# resource path since the repository keeps its bundled standalone in the skill tree.
# This is a public CLI source test, not evidence of an installed wheel.
ENTRY = """
from pathlib import Path
import sys
root = Path(sys.argv.pop(1))
sys.path.insert(0, str(root / 'packaging'))
import humanizer_ru_tools
humanizer_ru_tools.__path__.append(str(root / 'skills/humanizer-ru'))
from humanizer_ru_tools import cli
raise SystemExit(cli.main(sys.argv[1:]))
"""


class TestScopedArticle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compare = staticmethod(runpy.run_path(str(SCRIPT))["compare"])

    @staticmethod
    def call(tmp, a, b, sa, sb):
        af, bf = tmp / "source.txt", tmp / "answer.txt"
        af.write_bytes(a.replace("\n", "\r\n").encode("utf-8"))
        bf.write_bytes(b.encode("utf-8"))
        args = [sys.executable, "-B", "-I", "-X", "utf8", "-c", ENTRY, str(ROOT),
                "article", str(af), str(bf)]
        for flag, lines in (("--source-note", sa), ("--answer-note", sb)):
            for interval in lines:
                args += [flag, interval]
        return subprocess.run(args, cwd=str(tmp), capture_output=True, timeout=25)

    def test_exact_scopes_real_losses_and_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            for id_, a, b, sa, sb, aa, ab, oracle in article_cases():
                with self.subTest(case=id_):
                    actual = self.call(Path(directory), a, b, sa, sb)
                    self.assertIn(actual.returncode, (0, 1), actual.stderr.decode("utf-8"))
                    p = json.loads(actual.stdout)
                    self.assertEqual(p["raw"], self.compare(a, b))
                    self.assertEqual(p["article"], self.compare(aa, ab))
                    r = p["article"]
                    self.assertEqual(p["scope"], {"source": [list(map(int, t.split(":"))) for t in sa],
                                                  "answer": [list(map(int, t.split(":"))) for t in sb]})
                    decision = "article_errors" if r["errors"] else "manual_checks" if r["checks"] else "no_signals"
                    self.assertEqual(p["decision"], decision)
                    self.assertEqual(actual.returncode, int(bool(r["errors"])))
                    if oracle == ():
                        self.assertEqual((r["errors"], r["checks"]), ([], []))
                    elif oracle is not None:
                        rows = r["errors"] + r["checks"] if id_ == "hidden-title" else r["errors"]
                        self.assertTrue(any(row["kind"] == "lost" and any(t in row["detail"] for t in oracle)
                                            for row in rows), (oracle, r))

    def test_invalid_exclusions_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            for bad in ILLEGAL:
                for src, ans in ((bad, ()), ((), bad)):
                    with self.subTest(source=src, answer=ans):
                        p = self.call(Path(directory), BODY, BODY, src, ans)
                        self.assertEqual(p.returncode, 2)
                        self.assertTrue(p.stderr)
                        self.assertFalse(p.stdout.strip())


class TestExplicitRanks(unittest.TestCase):
    @staticmethod
    def outputs():
        cases = list(rank_cases())
        proc = subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                              input=json.dumps([(a, b) for _, a, b, _ in cases]).encode("ascii"),
                              capture_output=True, check=True, timeout=65)
        js = json.loads(proc.stdout)
        engine = runpy.run_path(str(SCRIPT))
        py = []
        for _, a, b, _ in cases:
            r = engine["compare"](a, b)
            py.append(dict(result=r, **{k: engine[k](r) for k in ("render", "receipt", "receipt_hint")}))
        return cases, py, js

    def test_both_engines_against_independent_witnesses(self):
        cases, py, js = self.outputs()
        self.assertEqual(len(py), len(js))
        for (name, _a, _b, expect), p, j in zip(cases, py, js):
            with self.subTest(case=name, lane="parity"):
                self.assertEqual(p, j)
            for lane, data in (("python", p), ("site-js", j)):
                with self.subTest(case=name, lane=lane):
                    r = data["result"]
                    errors = r["errors"]
                    changed = errors + r["checks"]
                    kind, tokens = expect[0], expect[1:]
                    if kind == "clean":
                        self.assertFalse(changed, r)
                        self.assertFalse(r["service"], r)
                    elif kind == "narrative":
                        self.assertFalse(errors, r)
                        self.assertFalse(any(x["kind"] == "added" for x in r["checks"]), r)
                    elif kind in ("lost-rank", "added-rank", "type-change"):
                        needed = ({"lost", "added"} if kind == "type-change" else {kind.split("-")[0]})
                        ranks = [x for x in errors if any(t in x["what"] + " " + x["detail"].lower()
                                                          for t in ("этап", "шаг"))]
                        self.assertTrue(needed <= {x["kind"] for x in ranks}
                                        or (kind == "type-change" and any(x["kind"] == "changed"
                                                                          for x in ranks)), r)
                    elif kind == "literal":
                        self.assertTrue(any(x["what"] == tokens[0] and x["kind"] == "lost" for x in changed), r)
                    elif kind == "body-name":
                        self.assertTrue(any("имя" in x["what"] and any(t in x["detail"] for t in tokens)
                                            for x in errors), r)
                    else:
                        self.assertEqual(kind, "other")
                        for token in tokens:
                            self.assertTrue(any(x["what"] == "число" and token in x["detail"]
                                                for x in errors), r)



# Separately frozen Relay wave after a new risk was reported; not counted as blind F1.
def boundary_cases():
    stage, plain = "Этап седьмой: замерили просвет.", "Затем замерили просвет."
    for label, left, right in (
        ("quote", "Она возразила: «Это запись.\n", "\nТак и было»."),
        ("fence-prose", "Образец:\n```text\n", "\n```"),
        ("fence-code", "Файл:\n```python\ns = \"\"\"\n", "\n\"\"\"\n```"),
    ):
        protected = left + stage + right
        altered = left + plain + right
        yield label + "-only", protected, altered, None
        yield label + "-only-reverse", altered, protected, None
        # Same words inside a protected section cannot supply a missing outside rank.
        yield label + "-outside", protected + "\n\n" + stage, protected + "\n\n" + plain, "lost"
        yield label + "-outside-reverse", protected + "\n\n" + plain, protected + "\n\n" + stage, "added"


class TestRankBoundaries(unittest.TestCase):
    def test_labels_inside_examples_are_not_assigned_to_the_article(self):
        compare = runpy.run_path(str(SCRIPT))["compare"]
        cases = list(boundary_cases())
        proc = subprocess.run(["node", str(ROOT / "scripts/facts_adapter.js")],
                              input=json.dumps([(a, b) for _, a, b, _ in cases]).encode("ascii"),
                              capture_output=True, check=True, timeout=50)
        browser = json.loads(proc.stdout)
        self.assertEqual(len(cases), len(browser))
        for (name, a, b, expected), web in zip(cases, browser):
            py = compare(a, b)
            with self.subTest(case=name, lane="parity"):
                self.assertEqual(py, web["result"])
            for lane, r in (("python", py), ("site-js", web["result"])):
                with self.subTest(case=name, lane=lane):
                    # Ignore generic quote/code diagnostics; reject a separately invented
                    # numeric membership. Do not treat a generic literal alarm as rank proof.
                    ranks = [v for v in r["errors"] + r["checks"] if
                             (v["what"] == "число" or "номер этапа" in v["what"])
                             and "этап" in (v["detail"] + v["what"]).casefold()]
                    if expected is None:
                        self.assertFalse(ranks, r)
                    else:
                        self.assertTrue(any(v["kind"] == expected and v in r["errors"] for v in ranks), r)


if __name__ == "__main__":
    unittest.main()
