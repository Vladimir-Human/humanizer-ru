"""Public synthetic tests: style labels are not a verdict on fact preservation."""
from pathlib import Path
import runpy
import unittest


ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
WORDS = ("На первом этапе", "На втором этапе", "На третьем этапе", "На четвертом этапе")
YEARS = (1998, 2001, 2007, 2016)
WEIGHTS = (41, 52, 63, 74)


def timeline(labels, years=YEARS, weights=WEIGHTS):
    return "\n\n".join(
        (label + " в " if label else "В ") + f"{year} году взвесили {weight} кг."
        for label, year, weight in zip(labels, years, weights)
    )


def stage_notes(result):
    return [c["kind"] for c in result["checks"] if c["what"] == "нумерация этапов"]


class DatedNarrativeContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        api = runpy.run_path(str(ENGINE))
        cls.compare = staticmethod(api["compare"])
        cls.hint = staticmethod(api["receipt_hint"])

    def test_keeping_any_correct_subset_is_not_a_hard_error(self):
        src = timeline(WORDS)
        source_counts = self.compare(src, src)["counts"]
        for mask in range(1 << len(WORDS)):
            with self.subTest(mask=mask):
                kept = tuple(w if mask & (1 << i) else "" for i, w in enumerate(WORDS))
                out = self.compare(src, timeline(kept))
                self.assertEqual(out["errors"], [])
                self.assertEqual(out["counts"], source_counts)
                if kept == WORDS:
                    self.assertEqual(out["checks"], [])
                else:
                    self.assertEqual([(c["kind"], c["what"]) for c in out["checks"]],
                                     [("fewer", "нумерация этапов")])
                    self.assertNotIn("Строка для заметок:", self.hint(out))

    def test_wrong_survivor_is_reported_at_its_year(self):
        wrong = ("", "", WORDS[1], "")
        out = self.compare(timeline(WORDS), timeline(wrong))
        matching = [e["detail"].lower() for e in out["errors"]
                    if (e["kind"], e["what"]) == ("changed", "номер этапа")]
        self.assertTrue(any(all(s in msg for s in ("2007", "третьем", "втором"))
                            for msg in matching), out)
        self.assertEqual(stage_notes(out), [])

    def test_year_and_quantity_mutations_require_their_own_errors(self):
        src = timeline(WORDS)
        for labels in (WORDS, ("", WORDS[1], "", "")):
            for years, weights, old, new in (
                ((1998, 2001, 2010, 2016), WEIGHTS, "2007", "2010"),
                (YEARS, (41, 52, 96, 74), "63", "96"),
            ):
                with self.subTest(labels=labels, old=old):
                    out = self.compare(src, timeline(labels, years, weights))
                    for kind, token in (("lost", old), ("added", new)):
                        self.assertTrue(any(
                            (e["kind"], e["what"]) == (kind, "число") and token in e["detail"]
                            for e in out["errors"]
                        ), out)
                    self.assertEqual(stage_notes(out), [])

    def test_removing_an_explicit_digit_identifier_is_not_style(self):
        explicit = (*WORDS[:2], "На 3-м этапе", WORDS[3])
        out = self.compare(timeline(explicit), timeline((*WORDS[:2], "", WORDS[3])))
        self.assertTrue(any((e["kind"], e["what"]) == ("lost", "число")
                            and "3-м этапе" in e["detail"] for e in out["errors"]), out)
        self.assertEqual(stage_notes(out), [])


if __name__ == "__main__":
    unittest.main()
