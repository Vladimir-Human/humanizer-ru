"""Exercise the distributed font files, independently of the generator."""
# START_MODULE_CONTRACT
# PURPOSE: Verify actual glyph runs and the fallback, including boundaries and advances.
# SCOPE: Both packaged formats. No network, OS font installation or system font fallback.
# DEPENDS: font/requirements.txt. LINKS: M-VOLNA; R-VOLNA; V-VOLNA.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# shape: project the HarfBuzz run onto source clusters, glyph identities and positions.
# Shaping: independent examples plus the full dictionary and outline/metadata checks.
# END_MODULE_MAP
import io
import json
import unicodedata
import unittest
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

HERE = Path(__file__).resolve().parent
ASSETS = HERE.parent / "site" / "font"
SOURCES = json.loads((HERE / "phrases.json").read_text(encoding="utf-8"))


def shape(font, order, text, enabled):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    buf.language = "ru"
    hb.shape(font, buf, {"calt": enabled, "liga": False})
    marked, run = [], []
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        name = order[info.codepoint]
        if name.endswith(".volna"):
            marked.append(info.cluster)
        run.append((name.removesuffix(".volna"), info.cluster, pos.position))
    return marked, run


class Shaping(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.faces = {}
        for ext in ("ttf", "woff2"):
            raw = (ASSETS / ("HumanizerVolna." + ext)).read_bytes()
            tt = TTFont(io.BytesIO(raw), recalcTimestamp=False, checkChecksums=2)
            if ext == "woff2":
                # HarfBuzz takes sfnt bytes. Decode the *actual* web font, not its sibling.
                tt.flavor = None
                decoded = io.BytesIO()
                tt.save(decoded)
                raw = decoded.getvalue()
            cls.faces[ext] = (tt, hb.Font(hb.Face(raw)))

    def check_run(self, text, expected):
        for ext, (tt, hb_font) in self.faces.items():
            with self.subTest(format=ext, text=text):
                order = tt.getGlyphOrder()
                plain, before = shape(hb_font, order, text, False)
                marked, after = shape(hb_font, order, text, True)
                self.assertTrue(before)
                self.assertNotIn(".notdef", {g for g, _, _ in before})
                self.assertEqual(plain, [])
                self.assertEqual(marked, list(expected))
                self.assertEqual(before, after, "Changed letters, clusters, kerning or mark positions")

    def test_contour_and_color_are_the_same_letter(self):
        with TTFont(HERE / "source" / "GolosText[wght].ttf") as master:
            cmap = master.getBestCmap()
        license_text = (ASSETS / "OFL.txt").read_text(encoding="utf-8")
        for ext, (tt, _) in self.faces.items():
            with self.subTest(format=ext):
                self.assertEqual(tt.getBestCmap(), cmap)
                self.assertEqual(tt["name"].getDebugName(1), "Humanizer Volna")
                self.assertIn("The Golos Text Project Authors", tt["name"].getDebugName(0))
                self.assertEqual(tt["name"].getDebugName(13), license_text)
                self.assertIn("SIL OPEN FONT LICENSE Version 1.1", license_text)
                self.assertEqual(tt["COLR"].version, 0)
                self.assertEqual(tuple(tt["CPAL"].palettes[0][0]), (67, 35, 222, 255))  # BGRA
                colored = tt["COLR"].ColorLayers
                self.assertTrue(colored)
                self.assertEqual(set(colored), {x for x in tt.getGlyphOrder() if x.endswith(".volna")})
                for alt, layers in colored.items():
                    name = alt.removesuffix(".volna")
                    line = layers[-1].name
                    self.assertTrue(line.startswith("wave"))
                    expected = [(name, 0xFFFF)] if tt["glyf"][name].numberOfContours else []
                    self.assertEqual([(l.name, l.colorID) for l in layers], expected + [(line, 0)])
                    self.assertEqual([c.getComponentInfo() for c in tt["glyf"][alt].components],
                                     [(layer.name, (1, 0, 0, 1, 0, 0)) for layer in layers])
                    self.assertEqual(tt["hmtx"][name][0], tt["hmtx"][alt][0])
                    stroke = tt["glyf"][line]
                    self.assertLess(stroke.yMax, 0)
                    self.assertGreaterEqual(stroke.yMin, tt["hhea"].descent)
                    self.assertEqual((stroke.xMin, stroke.xMax), (0, tt["hmtx"][name][0]))

    def test_every_phrase_in_both_cases_and_space_variants(self):
        for phrases in SOURCES.values():
            for s in phrases:
                for t in (s, s.upper(), s.capitalize(), s.replace("ё", "е"),
                          s.replace(" ", "\u00a0"), s.replace(" ", "\u202f")):
                    self.check_run(t, range(len(t)))
                self.check_run("Текст: «" + s + "»!", range(8, 8 + len(s)))
                for t in ("я" + s, s + "я", "2" + s, s + "_", "x" + s, s + "z"):
                    self.check_run(t, [])

    def test_prefix_only_and_multiple_matches(self):
        text = "Это не просто кофе, это ритуал."
        self.check_run(text, range(len("Это не просто")))
        self.check_run("Это не про нас.", range(len("Это не про")))
        first, second = "ВаЖнО оТмЕтИтЬ", "ДАВАЙТЕ РАЗБЕРЕМСЯ"
        text = first + ": " + second + "!"
        self.check_run(text, [*range(len(first)), *range(len(first) + 2, len(text) - 1)])

    def test_marks_do_not_move_or_hide_the_word(self):
        for t in ("Ва\u0301жно отметить", "Давайте разбере\u0308мся", "На сегодняшнии\u0306 день"):
            self.check_run(t, [i for i, ch in enumerate(t) if not unicodedata.combining(ch)])

    def test_clean_prose_and_near_misses(self):
        for t in ("Утром мы сели на паром. К маяку подошли в 8:30.",
                  "Вчера мы починили три велосипеда. Четвёртый останется в мастерской до пятницы.",
                  "Это не простой вопрос. Это не простоит до весны.",
                  "Отважно отметить. Важно отметиться. На сегодняшний денёк.",
                  "Уникальный номер. Мне важно, чтобы вы пришли. В целях поездки была ошибка.",
                  "Давайте разберём. Важнó отметить. Важно  отметить. Важно, отметить.",
                  "На сегодняшнем совещании решили, что проверку проведут в июне."):
            self.check_run(t, [])


if __name__ == "__main__":
    unittest.main()
