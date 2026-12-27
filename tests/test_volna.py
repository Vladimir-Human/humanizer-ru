# START_MODULE_CONTRACT
# PURPOSE: Check vocabulary provenance and real, script-free browser behavior.
# SCOPE: Only the standalone specimen; no remote pages or browser profile.
# DEPENDS: unittest; Playwright Chromium and Pillow from the public integration environment.
# LINKS: M-VOLNA; R-VOLNA; V-VOLNA.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# VolnaCatalog: map every phrase to a named linter rule; constrain payload sizes.
# VolnaPage: load only packaged files and inspect actual rendered pixels and user input.
# END_MODULE_MAP
import io
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site" / "font"


class VolnaCatalog(unittest.TestCase):
    def test_phrases_match_existing_rules_in_context(self):
        groups = json.loads((ROOT / "font/phrases.json").read_text(encoding="utf-8"))
        catalog = ROOT / "skills/humanizer-ru/scripts/rules.json"
        rules = {r["id"]: re.compile(r["re"], re.I) for r in
                 json.loads(catalog.read_text(encoding="utf-8"))["phrases"]}
        self.assertEqual(len(groups), 12)
        self.assertEqual(len({s for values in groups.values() for s in values}), 80)
        for rule, phrases in groups.items():
            for phrase in phrases:
                with self.subTest(rule=rule, phrase=phrase):
                    text = phrase + (" кофе, это ритуал." if phrase == "это не просто" else "")
                    self.assertRegex(text, rules[rule])

    def test_local_assets_only(self):
        self.assertEqual({p.name for p in SITE.iterdir()}, {
            "index.html", "volna.css", "HumanizerVolna.woff2", "HumanizerVolna.ttf", "OFL.txt"})
        for ext, magic, cap in (("ttf", b"\x00\x01\x00\x00", 128), ("woff2", b"wOF2", 48)):
            raw = (SITE / ("HumanizerVolna." + ext)).read_bytes()
            self.assertEqual(raw[:4], magic)
            self.assertLess(len(raw), cap * 1024)
        page = (SITE / "index.html").read_text(encoding="utf-8")
        self.assertNotRegex(page, r"(?i)<script\b|\bon\w+=|unsafe-|\baction=")
        for policy in ("default-src 'none'", "font-src 'self'", "style-src 'self'", "form-action 'none'"):
            self.assertIn(policy, page)
        self.assertIn('href="../check/"', page)
        for name in ("HumanizerVolna.ttf", "HumanizerVolna.woff2", "OFL.txt"):
            self.assertIn('href="' + name + '"', page)


class VolnaPage(unittest.TestCase):
    def wave_pixels(self, field, toggle):
        # LCD antialiasing can give ordinary stems colored fringes on Windows.
        # Compare the same pixels with calt disabled; count only new wave ink.
        from PIL import Image

        def capture():
            with Image.open(io.BytesIO(field.screenshot())) as image:
                return image.convert("RGB")

        toggle.focus()
        self.assertTrue(toggle.is_checked())
        text = field.input_value()
        on = capture()
        toggle.press("Space")
        self.assertFalse(toggle.is_checked())
        off = capture()
        self.assertEqual(field.input_value(), text)
        self.assertEqual(on.size, off.size)
        toggle.press("Space")
        self.assertTrue(toggle.is_checked())
        return sum((r, g, b) != other and r > 155 and r > g + 75 and b > g + 8 and r > b + 60
                   for (r, g, b), other in zip(on.getdata(), off.getdata()))

    def test_edit_with_scripts_disabled(self):
        from playwright.sync_api import sync_playwright
        base = "https://example.invalid/project/font/"
        allowed = {base + url: SITE / (url or "index.html")
                   for url in ("", "volna.css", "HumanizerVolna.woff2")}
        loads, errors = [], []

        def serve(route):
            url = route.request.url
            loads.append(url)
            if url not in allowed or route.request.method != "GET":
                errors.append("unexpected request")
                route.abort()
            else:
                route.fulfill(path=allowed[url])

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            try:
                page = browser.new_page(java_script_enabled=False, service_workers="block",
                                        viewport={"width": 1440, "height": 900})
                page.on("console", lambda m: errors.append(m.type) if m.type in ("error", "warning") else None)
                page.on("pageerror", lambda e: errors.append(type(e).__name__))
                page.route("**/*", serve)
                page.goto(base)
                page.evaluate("document.fonts.ready")
                self.assertCountEqual(loads, allowed.keys())
                field = page.get_by_role("textbox", name="Черновик")
                toggle = page.get_by_role("switch", name="Подчёркивать")
                sample = field.input_value()
                self.assertGreater(self.wave_pixels(field, toggle), 100)
                for text in ("ВАЖНО ОТМЕТИТЬ!", "Давайте разберёмся.", "Это не просто кофе, это ритуал."):
                    field.fill(text)
                    self.assertGreater(self.wave_pixels(field, toggle), 55)
                for text in ("Важно отметиться.", "Отважно отметить.", "Это не простой вопрос."):
                    field.fill(text)
                    self.assertEqual(self.wave_pixels(field, toggle), 0)
                field.fill("Важно отметить")
                self.assertGreater(self.wave_pixels(field, toggle), 55)
                field.press("End")
                page.keyboard.insert_text("ся")
                self.assertEqual(field.input_value(), "Важно отметиться")
                self.assertEqual(self.wave_pixels(field, toggle), 0)
                field.press("End")
                field.press("Backspace")
                field.press("Backspace")
                self.assertEqual(field.input_value(), "Важно отметить")
                self.assertGreater(self.wave_pixels(field, toggle), 55)
                for width in (320, 390):
                    page.set_viewport_size({"width": width, "height": 760})
                    page.emulate_media(color_scheme="dark" if width == 320 else "light")
                    field.fill("ж" * 500)
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                    page.get_by_role("button", name="Вернуть пример").click()
                    self.assertEqual(field.input_value(), sample)
                    self.assertGreater(self.wave_pixels(field, toggle), 55)
                self.assertCountEqual(loads, allowed.keys())
                self.assertEqual(errors, [])
            finally:
                browser.close()
