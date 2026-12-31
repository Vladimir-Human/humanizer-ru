#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Verify PR 2 (structured errors/checks/service status without render() heading parsing,
#          honest verdict without false reassurance), PR 2a (lossless reversible grapheme-safe
#          diff with raw spaces, excluded notes boundary, C-emoji Unicode codepoints, bounded
#          long-input fallback, keyboard nav, opt-in starter example, opt-in local combined copy,
#          stale invalidation), the three editorial cards on site/check/ with keyboard focus
#          return, and atomic inline CSP SHA-256 hash synchronization.
# SCOPE: Offline Python stdlib static & CSP checks, Node unit tests for diff.js/cards.js/notes.js,
#        and Playwright Chromium browser UX tests (including offline execution after load).
# DEPENDS: Python 3.8+ stdlib; node; playwright (optional locally).
# LINKS: M-SITE-SVERKA; M-SITE-CHECK; V-M-SITE-SVERKA; V-M-SITE-CHECK; R-SITE-FACTS; R-LINT-STYLE.
# END_MODULE_CONTRACT
import base64
import functools
import hashlib
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
NODE = shutil.which("node")
REQUIRE_NODE = os.environ.get("REQUIRE_NODE") == "1"

try:
    from playwright.sync_api import sync_playwright
except Exception:
    sync_playwright = None

BIDI_AND_SPOOF = (
    {0x200B, 0x200C, 0x2060, 0xFEFF, 0x00AD, 0x034F, 0x061C, 0x180E, 0x200E, 0x200F,
     0x2800, 0x3164, 0xFFA0, 0x115F, 0x1160}
    | set(range(0x202A, 0x202F))
    | set(range(0x2066, 0x206A))
    | set(range(0xE200, 0xEA03))
)


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


class _SiteServer:
    def __init__(self, directory: Path):
        self.directory = directory
        self.httpd = None
        self.thread = None
        self.port = None

    def __enter__(self):
        handler = functools.partial(_QuietHandler, directory=str(self.directory))
        socketserver.TCPServer.allow_reuse_address = True
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def url(self, path: str = "/") -> str:
        return f"http://127.0.0.1:{self.port}{path}"

    def __exit__(self, *exc):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
        if self.thread:
            self.thread.join(timeout=3)


class EditorUiStaticAndCspTest(unittest.TestCase):
    def test_sverka_uses_all_fact_kind_labels(self):
        engine = (ROOT / "site/check/facts.js").read_text(encoding="utf-8")
        page = (ROOT / "site/sverka/index.html").read_text(encoding="utf-8")
        rule = r"const KIND_RU = (.*?);"
        expected = json.loads(re.search(rule, engine, re.S).group(1))
        labels = re.search(rule, page, re.S).group(1)
        self.assertEqual(dict(re.findall(r'(\w+):\s*"([^"]+)"', labels)), expected)

    def test_source_hygiene_lf_utf8_no_bom_no_invisible(self):
        for rel in (
            "sverka/index.html",
            "sverka/diff.js",
            "sverka/notes.js",
            "check/index.html",
            "check/cards.js",
        ):
            raw = (SITE / rel).read_bytes()
            self.assertNotIn(b"\r", raw, f"CRLF found in site/{rel}")
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"UTF-8 BOM in site/{rel}")
            text = raw.decode("utf-8")
            bad = sorted({hex(ord(c)) for c in text if ord(c) in BIDI_AND_SPOOF})
            self.assertEqual(bad, [], f"Invisible/spoof chars in site/{rel}: {bad}")

    def test_inline_csp_sha256_hashes_match_exact_inline_blocks(self):
        for rel in ("sverka/index.html", "check/index.html"):
            html = (SITE / rel).read_text(encoding="utf-8")
            csp_match = re.search(
                r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"',
                html,
                re.I,
            )
            self.assertIsNotNone(csp_match, f"Missing CSP in site/{rel}")
            csp = csp_match.group(1)
            self.assertIn("default-src 'none'", csp)
            self.assertNotIn("unsafe-inline", csp, f"unsafe-inline must be replaced by hashes in site/{rel}")
            self.assertNotIn("unsafe-eval", csp)

            styles = re.findall(r"<style[^>]*>(.*?)</style>", html, re.S | re.I)
            scripts = [
                m.group(2)
                for m in re.finditer(r"<script([^>]*)>(.*?)</script>", html, re.S | re.I)
                if "src=" not in m.group(1).lower() and "application/ld+json" not in m.group(1).lower()
            ]
            self.assertEqual(len(styles), 1, f"Expected 1 inline style in site/{rel}")
            self.assertEqual(len(scripts), 1, f"Expected 1 inline script in site/{rel}")

            want_script = "sha256-" + base64.b64encode(
                hashlib.sha256(scripts[0].encode("utf-8")).digest()
            ).decode("ascii")
            want_style = "sha256-" + base64.b64encode(
                hashlib.sha256(styles[0].encode("utf-8")).digest()
            ).decode("ascii")

            self.assertIn(f"'{want_script}'", csp, f"Script CSP hash mismatch in site/{rel}")
            self.assertIn(f"'{want_style}'", csp, f"Style CSP hash mismatch in site/{rel}")

    def test_sverka_does_not_parse_render_headings(self):
        html = (SITE / "sverka" / "index.html").read_text(encoding="utf-8")
        script = [
            m.group(2)
            for m in re.finditer(r"<script([^>]*)>(.*?)</script>", html, re.S | re.I)
            if "src=" not in m.group(1).lower() and "application/ld+json" not in m.group(1).lower()
        ][0]
        code_only = "\n".join(
            line for line in script.splitlines() if not line.lstrip().startswith("//")
        )
        self.assertNotIn('startsWith("Ошибки (")', code_only)
        self.assertNotIn('startsWith("Проверь глазами (")', code_only)
        self.assertNotIn("facts.render(", code_only)
        self.assertIn("extractStructured(", code_only)


class EditorUiNodeUnitTest(unittest.TestCase):
    def setUp(self):
        if not NODE:
            if REQUIRE_NODE:
                self.fail("REQUIRE_NODE=1 but node is missing")
            self.skipTest("node is missing")

    def _run_node(self, script: str, *args: str):
        res = subprocess.run(
            [NODE, "-e", script, *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, f"Node failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}")
        return json.loads(res.stdout)

    def test_diff_reversibility_cases_spaces_notes_and_ambiguity(self):
        js = r"""
        const diff = require(process.argv[1]);
        const notes = require(process.argv[2]);
        const facts = require(process.argv[3]);

        const pairs = [
          ["case54", "По словам Анны, склад закрыт. По словам Ирины, касса открыта", "По словам Ирины, склад закрыт. По словам Анны, касса открыта"],
          ["case55", "По словам Анны, склад закрыт. По словам Ирины, касса открыта", "По словам Ирины, касса открыта. По словам Анны, склад закрыт"],
          ["A63-swap", "Можно вернуть билет, нужно вернуть пропуск.", "Нужно вернуть билет, можно вернуть пропуск."],
          ["A63-safe", "Можно вернуть билет, нужно вернуть пропуск.", "Нужно вернуть пропуск, можно вернуть билет."],
          ["A63-same", "Можно вернуть билет, нужно вернуть пропуск.", "Можно вернуть билет, нужно вернуть пропуск."],
          ["lead-space", "Сумма 20 рублей.", " Сумма 20 рублей."],
          ["trail-nl", "Сумма 20 рублей.", "Сумма 20 рублей.\n"],
          ["ambiguous", "раз альфа раз бета раз гамма раз дельта раз эпсилон", "сигма раз омега раз тау раз лямбда раз каппа"]
        ];

        const results = {};
        for (const [id, b, a] of pairs) {
          const d = diff.diffTexts(b, a);
          results[id] = {
            beforeMatch: diff.reconstructBefore(d) === b,
            afterMatch: diff.reconstructAfter(d) === a,
            rawEqual: d.rawEqual,
            changeCount: d.changeCount,
            ambiguousBlocks: d.ambiguousBlocks,
            ops: d.ops
          };
        }

        const spaceCases = [
          ["lead", "Сумма 20 рублей.", " Сумма 20 рублей."],
          ["nl", "Сумма 20 рублей.", "Сумма 20 рублей.\n"],
          ["cut", "Сумма 20 рублей.", "Сумма 20 рублей.\n\n---\nУбрал канцеляризмы."],
          ["keep", "Сумма 20 рублей.", "Сумма 20 рублей.\n---\nДоставка 3 мая."]
        ];
        const splitRes = {};
        for (const [id, b, a] of spaceCases) {
          const sp = diff.splitRawNotes(a, b, notes);
          const fc = facts.compare(b, sp.cleanEdit);
          splitRes[id] = {
            lossless: sp.rawEdit + sp.rawExcluded === sp.rawAnswer,
            hasExcludedNotes: sp.hasExcludedNotes,
            rawEqualWhole: b === sp.rawAnswer && !sp.hasExcludedNotes,
            cleanEdit: sp.cleanEdit,
            cutNotes: sp.cutNotes,
            errorsCount: fc.errors.length,
            errors: fc.errors
          };
        }
        process.stdout.write(JSON.stringify({ results, splitRes }));
        """
        out = self._run_node(
            js,
            str(SITE / "sverka" / "diff.js"),
            str(SITE / "sverka" / "notes.js"),
            str(SITE / "check" / "facts.js"),
        )
        res = out["results"]
        for name, item in res.items():
            self.assertTrue(item["beforeMatch"], f"{name} failed before reconstruction")
            self.assertTrue(item["afterMatch"], f"{name} failed after reconstruction")

        # Case 54: both name swaps highlighted (2 changes)
        self.assertEqual(res["case54"]["changeCount"], 2)
        del_54 = [o["text"] for o in res["case54"]["ops"] if o["op"] == "del"]
        self.assertEqual(del_54, ["Анны", "Ирины"])

        # Case 55: whole-sentence move, keeps full intact sentence as eq
        eq_55 = [o["text"] for o in res["case55"]["ops"] if o["op"] == "eq"]
        self.assertTrue(any("По словам Ирины, касса открыта" in t for t in eq_55), eq_55)

        # A63-swap: both modality swaps highlighted
        self.assertEqual(res["A63-swap"]["changeCount"], 2)
        del_a63 = [o["text"] for o in res["A63-swap"]["ops"] if o["op"] == "del"]
        ins_a63 = [o["text"] for o in res["A63-swap"]["ops"] if o["op"] == "ins"]
        self.assertEqual(del_a63, ["Можно", "нужно"])
        self.assertEqual(ins_a63, ["Нужно", "можно"])
        self.assertTrue(res["A63-same"]["rawEqual"])

        # Raw leading space & trailing newline are NOT rawEqual
        self.assertFalse(res["lead-space"]["rawEqual"])
        self.assertFalse(res["trail-nl"]["rawEqual"])

        # Ambiguous repeat block collapses rather than assigning false addresses
        self.assertGreaterEqual(res["ambiguous"]["ambiguousBlocks"], 1)

        # Four space/notes boundary controls
        sp = out["splitRes"]
        for k in ("lead", "nl", "cut", "keep"):
            self.assertTrue(sp[k]["lossless"], k)
            self.assertFalse(sp[k]["rawEqualWhole"], k)
        self.assertFalse(sp["lead"]["hasExcludedNotes"])
        self.assertFalse(sp["nl"]["hasExcludedNotes"])
        self.assertTrue(sp["cut"]["hasExcludedNotes"])
        self.assertEqual(sp["cut"]["cutNotes"], "Убрал канцеляризмы.")
        self.assertFalse(sp["keep"]["hasExcludedNotes"])
        self.assertGreater(sp["keep"]["errorsCount"], 0)
        self.assertTrue(any(e["kind"] == "added" and e["what"] == "дата" for e in sp["keep"]["errors"]))

    def test_diff_c_emoji_129k_unicode_and_huge_fallback(self):
        js = r"""
        const diff = require(process.argv[1]);
        const chunk = "Обычный текст с эмодзи 😀 и словом май 100 рублей.\n";
        const base = chunk.repeat(2600); // > 130,000 code points
        const i1 = 1200;
        const i2 = Math.floor(base.length / 2);
        const i3 = base.length - 1200;
        const bBig = base.slice(0, i1) + "май" + base.slice(i1, i2) + "👨👩" + base.slice(i2, i3) + "100 рублей" + base.slice(i3);
        const aBig = base.slice(0, i1) + "маи\u0306" + base.slice(i1, i2) + "👨\u200d👩" + base.slice(i2, i3) + "100\u202fрублей" + base.slice(i3);

        const t0 = performance.now();
        const dBig = diff.diffTexts(bBig, aBig);
        const dtBig = performance.now() - t0;

        // Verify no broken surrogates or lone combining mark / lone ZWJ in any del/ins op
        let brokenGrapheme = false;
        const pairs = [];
        for (let i = 0; i < dBig.ops.length; i += 1) {
          const op = dBig.ops[i];
          if (op.op !== "eq") {
            if (/^[\u0300-\u036f\u200d]/.test(op.text)) brokenGrapheme = true;
            if (/[\ud800-\udbff]$/.test(op.text) || /^[\udc00-\udfff]/.test(op.text)) brokenGrapheme = true;
          }
          if (op.op === "del" && i + 1 < dBig.ops.length && dBig.ops[i + 1].op === "ins") {
            pairs.push({
              del: op.text,
              ins: dBig.ops[i + 1].text,
              cp: diff.describeCodepointDiff(op.text, dBig.ops[i + 1].text)
            });
          }
        }

        // Huge heavily-changed input triggers bounded line-fallback losslessly
        const bigA = Array.from({length: 4500}, (_, i) => "Строка " + i + " исходная.\n").join("");
        const bigB = Array.from({length: 4500}, (_, i) => "Правка " + i + " новая.\n").join("");
        const t1 = performance.now();
        const dHuge = diff.diffTexts(bigA, bigB);
        const dtHuge = performance.now() - t1;

        process.stdout.write(JSON.stringify({
          codepoints: Array.from(bBig).length,
          dtBig,
          bigBeforeOk: diff.reconstructBefore(dBig) === bBig,
          bigAfterOk: diff.reconstructAfter(dBig) === aBig,
          bigChanges: dBig.changeCount,
          bigRawEqual: dBig.rawEqual,
          brokenGrapheme,
          pairs,
          dtHuge,
          hugeBeforeOk: diff.reconstructBefore(dHuge) === bigA,
          hugeAfterOk: diff.reconstructAfter(dHuge) === bigB,
          hugeMode: dHuge.mode,
          hugeTruncated: dHuge.truncated
        }));
        """
        out = self._run_node(js, str(SITE / "sverka" / "diff.js"))
        self.assertGreaterEqual(out["codepoints"], 129624)
        self.assertLess(out["dtBig"], 1500)
        self.assertTrue(out["bigBeforeOk"])
        self.assertTrue(out["bigAfterOk"])
        self.assertFalse(out["bigRawEqual"])
        self.assertEqual(out["bigChanges"], 3)
        self.assertFalse(out["brokenGrapheme"])
        notes_blob = json.dumps(out["pairs"], ensure_ascii=False)
        self.assertIn("U+0306", notes_blob)
        self.assertIn("U+200D", notes_blob)
        self.assertIn("U+202F", notes_blob)

        self.assertLess(out["dtHuge"], 1500)
        self.assertTrue(out["hugeBeforeOk"])
        self.assertTrue(out["hugeAfterOk"])
        self.assertEqual(out["hugeMode"], "line-fallback")
        self.assertTrue(out["hugeTruncated"])

    def test_three_editorial_cards_match_linter_and_facts(self):
        js = r"""
        const fs = require("fs");
        const cards = require(process.argv[1]);
        const eng = require(process.argv[2]);
        const facts = require(process.argv[3]);
        const rules = eng.loadRules(JSON.parse(fs.readFileSync(process.argv[4], "utf8")));

        const checks = [];
        for (const card of cards.listCards()) {
          const bLint = eng.lint(card.before, rules);
          const bAnn = eng.annotate(card.before, rules);
          const gLint = eng.lint(card.goodAfter, rules);
          const gFacts = facts.compare(card.before, card.goodAfter);
          const altOk = card.goodAlt
            ? (eng.lint(card.goodAlt, rules).hits.length === 0 && facts.compare(card.before, card.goodAlt).errors.length === 0)
            : true;
          const badFacts = facts.compare(card.before, card.badAfter);
          checks.push({
            id: card.id,
            beforeHits: bLint.hits.map(h => h.id),
            beforeAnnIds: bAnn.map(a => a.id),
            goodHits: gLint.hits.map(h => h.id),
            goodFactsErr: gFacts.errors.length,
            goodFactsChk: gFacts.checks.length,
            altOk,
            badFactsErr: badFacts.errors.length,
            hasAllParts: Boolean(card.before && card.goodAfter && card.goodNote && card.badAfter && card.badNote && card.keepExample && card.keepNote)
          });
        }
        process.stdout.write(JSON.stringify({ ids: cards.CARD_IDS, checks }));
        """
        out = self._run_node(
            js,
            str(SITE / "check" / "cards.js"),
            str(SITE / "check" / "engine.js"),
            str(SITE / "check" / "facts.js"),
            str(SITE / "check" / "rules.json"),
        )
        self.assertEqual(set(out["ids"]), {"kantselyarit", "empty_opener", "unique"})
        for item in out["checks"]:
            self.assertTrue(item["hasAllParts"], item["id"])
            self.assertIn(item["id"], item["beforeHits"], item["id"])
            self.assertIn(item["id"], item["beforeAnnIds"], item["id"])
            self.assertEqual(item["goodHits"], [], item["id"])
            self.assertEqual(item["goodFactsErr"], 0, item["id"])
            self.assertEqual(item["goodFactsChk"], 0, item["id"])
            self.assertTrue(item["altOk"], item["id"])


@unittest.skipUnless(sync_playwright is not None, "playwright is not installed")
class EditorUiBrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._pw = sync_playwright().start()
        try:
            options = {"headless": True}
            override = os.environ.get("HUMANIZER_CHROMIUM")
            if override:
                exe = Path(override)
                if not exe.is_absolute() or not exe.is_file():
                    raise RuntimeError("HUMANIZER_CHROMIUM: нужен абсолютный путь к локальному Chromium.")
                options["executable_path"] = str(exe)
            cls._browser = cls._pw.chromium.launch(**options)
        except BaseException:
            cls._pw.stop()
            raise

    @classmethod
    def tearDownClass(cls):
        cls._browser.close()
        cls._pw.stop()

    def _new_context(self, viewport=(1280, 900), permissions=None):
        kwargs = {"viewport": {"width": viewport[0], "height": viewport[1]}}
        if permissions:
            kwargs["permissions"] = permissions
        return self._browser.new_context(**kwargs)

    def _attach_watchers(self, page, origin):
        errors = {"console": [], "page": [], "external": []}
        page.on("console", lambda m: errors["console"].append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors["page"].append(str(e)))
        page.on("request", lambda r: errors["external"].append(r.url)
                if not (r.url.startswith(origin) or r.url.startswith("data:") or r.url.startswith("about:")) else None)
        page.add_init_script("""
            window.__cspViolations = [];
            document.addEventListener("securitypolicyviolation", (e) => {
              window.__cspViolations.push({ directive: e.violatedDirective, blocked: e.blockedURI });
            });
        """)
        return errors

    def test_sverka_unaided_decision(self):
        # R-SITE-FACTS.self-check: compare the decision before revealing the worked example.
        with _SiteServer(SITE) as srv:
            ctx = self._new_context(viewport=(320, 720))
            try:
                page = ctx.new_page()
                errors = self._attach_watchers(page, srv.url(""))
                page.goto(srv.url("/sverka/"), wait_until="networkidle")
                ctx.set_offline(True)
                before, after = "Оценка: 80 баллов.", "Оценка: 80%."
                page.fill("#before", before)
                page.fill("#after", after)
                exercise = page.locator("#self-check")
                self.assertEqual(exercise.count(), 1)
                self.assertFalse(exercise.evaluate("node => node.open"))
                exercise.locator(":scope > summary").press("Enter")
                self.assertIn("40%", exercise.inner_text())
                self.assertIn("25%", exercise.inner_text())
                self.assertNotIn("32%", exercise.inner_text())
                example = exercise.locator(".starter-card p").all_text_contents()
                self.assertEqual(len(example), 2)
                exercise.locator("details > summary").last.press("Space")
                self.assertIn("32%", exercise.inner_text())
                self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
                self.assertEqual(page.input_value("#before"), before)
                self.assertEqual(page.input_value("#after"), after)
                self.assertTrue(page.locator("#result").is_hidden())
                page.click("#check-button")
                self.assertIn("80 баллов → 80%", page.locator("#result-body .errors").inner_text())
                page.fill("#before", example[0])
                page.fill("#after", example[1])
                page.click("#check-button")
                self.assertTrue(page.locator("#result-body .verdict.warn").is_visible())
                self.assertIn("изменение или итог", page.locator("#result-body .checks").inner_text())
                self.assertEqual(page.evaluate("window.__cspViolations"), [])
                self.assertFalse(any(errors.values()), errors)
            finally:
                ctx.close()

    def test_sverka_pr2_structured_status_no_render_parser_and_boundaries(self):
        with _SiteServer(SITE) as srv:
            ctx = self._new_context(permissions=["clipboard-read", "clipboard-write"])
            try:
                page = ctx.new_page()
                errs = self._attach_watchers(page, srv.url(""))
                page.goto(srv.url("/sverka/"), wait_until="networkidle")
                page.wait_for_function("() => !document.getElementById('check-button').disabled")

                # Poison HumanizerFacts.render() to prove UI never parses render() headings!
                page.evaluate("""() => {
                  window.HumanizerFacts.render = () => "COMPLETELY_UNRELATED_HEADER\\n  - fake";
                }""")

                # 1. Checks-only (case 22): must be .verdict.warn, NOT .verdict.ok, NO "на месте"
                page.fill("#before", "Предоплата не требуется.")
                page.fill("#after", "Предоплата обязательна.")
                page.click("#check-button")
                verdict = page.locator("#result-body .verdict.warn")
                self.assertEqual(verdict.count(), 1)
                self.assertIn("Проверьте 1 место", verdict.text_content())
                body_text = page.locator("#result-body").text_content()
                self.assertNotIn("на месте", body_text)
                self.assertNotIn("фактов нет", body_text)
                self.assertEqual(page.locator("#found-section .checks li").count(), 1)
                self.assertFalse(page.locator("#fix-row").is_hidden())
                self.assertFalse(page.locator("#fix-preview-details").is_hidden())
                page.click("#copy-fix")
                page.wait_for_function("() => document.getElementById('fix-status').textContent.includes('Скопировано')")
                copied_fix = page.evaluate("async () => await navigator.clipboard.readText()").replace("\r\n", "\n")
                self.assertNotIn("fake", copied_fix)
                self.assertIn("отрицание", copied_fix)

                # 2. Clean case 54 (0 errors, 0 checks): neutral summary, no "на месте", diff shows both swaps!
                page.fill("#before", "По словам Анны, склад закрыт. По словам Ирины, касса открыта")
                page.fill("#after", "По словам Ирины, склад закрыт. По словам Анны, касса открыта")
                page.click("#check-button")
                self.assertEqual(page.locator("#result-body .verdict.ok").count(), 1)
                self.assertNotIn("на месте", page.locator("#result-body").text_content())
                self.assertTrue(page.locator("#fix-row").is_hidden())
                self.assertTrue(page.locator("#copy-fix").is_disabled())
                self.assertEqual(page.locator("#found-section").count(), 1)
                self.assertEqual(page.locator("#manual-check-section").count(), 1)
                page.click("#diff-summary")
                self.assertEqual(page.locator("#diff-body del.diff-del").count(), 2)
                self.assertEqual(page.locator("#diff-body ins.diff-ins").count(), 2)

                # 3. Service-only (D26-control): service list shown separately even with 0 errors and 0 checks
                page.fill("#before", "Готово, вот текст (120 слов):\n\nПриходите 5 марта.")
                page.fill("#after", "Приходите 5 марта.")
                page.click("#check-button")
                self.assertEqual(page.locator("#result-body .verdict.ok").count(), 1)
                self.assertGreater(page.locator("#found-section .service li").count(), 0)
                self.assertTrue(page.locator("#fix-row").is_hidden())

                # 4. Raw spaces & notes boundary controls on "Сумма 20 рублей."
                page.fill("#before", "Сумма 20 рублей.")
                for after_val, expect_bad, expect_excluded in [
                    (" Сумма 20 рублей.", False, False),
                    ("Сумма 20 рублей.\n", False, False),
                    ("Сумма 20 рублей.\n\n---\nУбрал канцеляризмы.", False, True),
                    ("Сумма 20 рублей.\n---\nДоставка 3 мая.", True, False),
                ]:
                    page.fill("#after", after_val)
                    page.click("#check-button")
                    v_text = page.locator("#result-body .verdict").text_content()
                    self.assertNotIn("полностью совпадают", v_text)
                    if expect_bad:
                        self.assertEqual(page.locator("#result-body .verdict.bad").count(), 1)
                    else:
                        self.assertEqual(page.locator("#boundary-note").count(), 1)
                    if expect_excluded:
                        page.click("#diff-summary")
                        self.assertEqual(page.locator("#diff-excluded").count(), 1)

                self.assertEqual(errs["console"], [])
                self.assertEqual(errs["page"], [])
                self.assertEqual(errs["external"], [])
                self.assertEqual(page.evaluate("() => window.__cspViolations"), [])
            finally:
                ctx.close()

    def test_sverka_pr2a_diff_nav_starter_optin_combined_copy_and_offline(self):
        with _SiteServer(SITE) as srv:
            ctx = self._new_context(permissions=["clipboard-read", "clipboard-write"])
            try:
                page = ctx.new_page()
                errs = self._attach_watchers(page, srv.url(""))
                page.goto(srv.url("/sverka/"), wait_until="networkidle")
                page.wait_for_function("() => !document.getElementById('check-button').disabled")
                page.wait_for_function("() => !document.getElementById('copy-prompt').disabled")

                # Fields start empty (opt-in only)
                self.assertEqual(page.input_value("#before"), "")
                self.assertEqual(page.input_value("#after"), "")

                # Starter example does not replace filled user input without explicit confirmation
                page.fill("#before", "Мой важный черновик 100 ₽.")
                page.fill("#after", "Мой важный черновик 100 ₽.")
                page.click("#starter-example-summary")
                self.assertEqual(page.input_value("#before"), "Мой важный черновик 100 ₽.")
                page.click("#apply-starter")
                self.assertFalse(page.locator("#starter-confirm").is_hidden())
                self.assertEqual(page.input_value("#before"), "Мой важный черновик 100 ₽.")
                page.click("#cancel-starter-replace")
                self.assertTrue(page.locator("#starter-confirm").is_hidden())
                self.assertEqual(page.input_value("#before"), "Мой важный черновик 100 ₽.")

                # Confirm replace + restore previous draft
                page.click("#apply-starter")
                page.click("#confirm-starter-replace")
                self.assertIn("осуществят оптимизацию маршрутов", page.input_value("#before"))
                self.assertFalse(page.locator("#restore-draft").is_hidden())
                page.click("#restore-draft")
                self.assertEqual(page.input_value("#before"), "Мой важный черновик 100 ₽.")

                # Opt-in local combined copy with preview
                page.click("#combined-copy-summary")
                preview_text = page.locator("#combined-preview").text_content()
                self.assertIn("Мой важный черновик 100 ₽.", preview_text)
                self.assertIn("Ты редактор русских текстов", preview_text)
                self.assertFalse(page.locator("#copy-combined").is_disabled())
                page.click("#copy-combined")
                page.wait_for_function("() => document.getElementById('combined-status').textContent.includes('скопированы')")
                copied_comb = page.evaluate("async () => await navigator.clipboard.readText()").replace("\r\n", "\n")
                self.assertEqual(copied_comb, preview_text)

                # Go offline after load and verify A63 diff + keyboard nav + stale invalidation
                ctx.set_offline(True)
                page.fill("#before", "Можно вернуть билет, нужно вернуть пропуск.")
                page.fill("#after", "Нужно вернуть билет, можно вернуть пропуск.")
                page.click("#check-button")
                page.click("#diff-summary")
                self.assertEqual(page.locator("#diff-body .diff-change").count(), 2)
                page.click("#diff-next")
                self.assertIn("Изменение 1 из 2", page.locator("#diff-pos").text_content())
                self.assertEqual(page.evaluate("() => document.activeElement.dataset.changeIndex"), "0")
                page.click("#diff-next")
                self.assertIn("Изменение 2 из 2", page.locator("#diff-pos").text_content())
                self.assertEqual(page.evaluate("() => document.activeElement.dataset.changeIndex"), "1")

                # Editing invalidates stale result & clears current diff highlight
                page.focus("#after")
                page.keyboard.type(" ")
                self.assertTrue(page.locator("#result").evaluate("el => el.classList.contains('is-stale')"))
                self.assertEqual(page.locator("#diff-body .diff-change.is-current").count(), 0)

                self.assertEqual(errs["console"], [])
                self.assertEqual(errs["page"], [])
                self.assertEqual(errs["external"], [])
                self.assertEqual(page.evaluate("() => window.__cspViolations"), [])
            finally:
                ctx.close()

    def test_check_editorial_cards_keyboard_focus_return_and_offline(self):
        with _SiteServer(SITE) as srv:
            ctx = self._new_context()
            try:
                page = ctx.new_page()
                errs = self._attach_watchers(page, srv.url(""))
                page.goto(srv.url("/check/"), wait_until="networkidle")
                page.wait_for_function("() => !document.getElementById('check-button').disabled")

                # Go offline after initial load
                ctx.set_offline(True)

                # Test all three editorial card triggers
                for rule_id, sample, good_snippet, bad_snippet, keep_snippet in [
                    ("kantselyarit", "Если бюджет согласуют, осуществят оптимизацию маршрутов.", "маршруты оптимизируют", "мы оптимизируем", "цитате"),
                    ("empty_opener", "Важно отметить, что автобус приходит в 8:00.", "Автобус приходит в 8:00.", "Автобус уходит в 8:00.", "инструкцию"),
                    ("unique", "Уникальная экскурсия начинается в 10:00.", "Экскурсия начинается в 10:00.", "Лучшая экскурсия", "уникальный идентификатор"),
                ]:
                    page.fill("#text-input", sample)
                    page.click("#check-button")
                    mark = page.locator(f'#annotated-text mark.hl[data-rule-id="{rule_id}"]').first
                    self.assertEqual(mark.count(), 1, f"Missing highlight for {rule_id}")

                    # Open card via keyboard from highlight
                    mark.focus()
                    page.keyboard.press("Enter")
                    self.assertFalse(page.locator("#hl-card-trigger").is_hidden())
                    page.click("#hl-open-card")

                    panel = page.locator("#editorial-card-panel")
                    self.assertFalse(panel.is_hidden())
                    panel_text = panel.text_content()
                    self.assertIn("Удачная правка", panel_text)
                    self.assertIn("Почему отклонить другой вариант", panel_text)
                    self.assertIn("Когда сохранить исходник", panel_text)
                    self.assertIn(good_snippet, panel_text)
                    self.assertIn(bad_snippet, panel_text)
                    self.assertIn(keep_snippet, panel_text)
                    # Textarea was NOT mutated
                    self.assertEqual(page.input_value("#text-input"), sample)
                    # Focus moved to close button
                    self.assertEqual(page.evaluate("() => document.activeElement.id"), "editorial-card-close")

                    # First Escape closes card and returns focus to originating mark.hl
                    page.keyboard.press("Escape")
                    self.assertTrue(panel.is_hidden())
                    self.assertEqual(page.evaluate("() => document.activeElement.dataset.ruleId"), rule_id)
                    self.assertGreater(page.locator("#annotated-text mark.hl.is-active").count(), 0)

                    # Second Escape clears active highlight (existing keyboard contract)
                    page.keyboard.press("Escape")
                    self.assertEqual(page.locator("#annotated-text mark.hl.is-active").count(), 0)

                    # Per-finding disclosure card is also present
                    self.assertEqual(page.locator(f'.editorial-card-details[data-card-id="{rule_id}"]').count(), 1)

                # Demo button does NOT silently replace filled user text
                page.fill("#text-input", "Мой текст без замены.")
                page.click("#demo-button")
                self.assertFalse(page.locator("#demo-confirm").is_hidden())
                self.assertEqual(page.input_value("#text-input"), "Мой текст без замены.")
                page.click("#cancel-demo-replace")
                self.assertEqual(page.input_value("#text-input"), "Мой текст без замены.")

                self.assertEqual(errs["console"], [])
                self.assertEqual(errs["page"], [])
                self.assertEqual(errs["external"], [])
                self.assertEqual(page.evaluate("() => window.__cspViolations"), [])
            finally:
                ctx.close()

    def test_mobile_320px_expanded_diff_and_cards_have_no_overflow(self):
        with _SiteServer(SITE) as srv:
            ctx = self._new_context(viewport=(320, 640))
            try:
                page = ctx.new_page()
                errs = self._attach_watchers(page, srv.url(""))

                # /sverka/ with expanded starter, combined preview, diff and cut notes
                page.goto(srv.url("/sverka/"), wait_until="networkidle")
                page.wait_for_function("() => !document.getElementById('check-button').disabled")
                page.click("#starter-example-summary")
                page.click("#demo-pair")
                page.click("#combined-copy-summary")
                page.click("#diff-summary")
                metrics_sverka = page.evaluate("""() => ({
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                  csp: window.__cspViolations || []
                })""")
                self.assertLessEqual(metrics_sverka["overflow"], 0, metrics_sverka)
                self.assertEqual(metrics_sverka["csp"], [])

                # /check/ with expanded editorial panel and editorial guide
                page.goto(srv.url("/check/"), wait_until="networkidle")
                page.wait_for_function("() => !document.getElementById('check-button').disabled")
                page.fill("#text-input", "Если бюджет согласуют, осуществят оптимизацию маршрутов.")
                page.click("#check-button")
                page.locator('#annotated-text mark.hl[data-rule-id="kantselyarit"]').first.click()
                page.click("#hl-open-card")
                page.click("#editorial-guide-summary")
                metrics_check = page.evaluate("""() => ({
                  overflow: document.documentElement.scrollWidth - window.innerWidth,
                  csp: window.__cspViolations || []
                })""")
                self.assertLessEqual(metrics_check["overflow"], 0, metrics_check)
                self.assertEqual(metrics_check["csp"], [])

                self.assertEqual(errs["console"], [])
                self.assertEqual(errs["page"], [])
                self.assertEqual(errs["external"], [])
            finally:
                ctx.close()


if __name__ == "__main__":
    unittest.main()
