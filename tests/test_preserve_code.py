"""Public clean CLI and JS engine: preserve fenced JSON keys and authored URLs."""
import json
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills" / "humanizer-ru" / "scripts" / "clean_paste.py"
ENGINE = ROOT / "site" / "check" / "engine.js"
# ASCII a and o are data, not Cyrillic а and о.
KEY = "з" + "a" + "каз"
DIRTY = "Д" + "o" + "ставка."
CLEAN = "Доставка."
BODY = '{"заказ": "первый", "' + KEY + '": "второй"}'
EXPECTED_PAIRS = [("заказ", "первый"), (KEY, "второй")]


def fence(body, tag="json", newline="\n", mark="```"):
    return mark + tag + newline + body + newline + mark


def samples():
    block = fence(BODY)
    crlf = fence(BODY, newline="\r\n")
    # One removable U+200B between tokens, one meaningful U+200B in a string.
    dirty_body = '{"' + KEY + '":\u200b"до\u200bставки"}'
    expected_body = '{"' + KEY + '":"до\u200bставки"}'
    url = "https://example.invalid/" + KEY + "?utm_campaign=owner"
    inline = "`" + KEY + "`"
    guarded = fence('["' + KEY + '", "[cite: 1]", "' + url + '&utm_source=chatgpt.com"]')
    link = "[Материалы](https://example.invalid/open?utm_source="
    bare = "https://example.invalid/open"
    return [
        ("authored-utm-underscore", link + "openai_).", link + "openai_).", {}),
        ("authored-utm-tilde", link + "openai~)!", link + "openai~)!", {}),
        ("authored-utm-dot", link + "openai.)", link + "openai.)", {}),
        ("known-markdown-utm", link + "openai).", "[Материалы](" + bare + ").", {"utm": 1}),
        ("bare-utm-punctuation", "~~" + bare + "?utm_source=openai~~. " + bare + "?utm_source=chatgpt.com!",
         "~~" + bare + "~~. " + bare + "!", {"utm": 2}),
        ("json-only", block, block, {}),
        ("surrounding-crlf", DIRTY + "\r\n" + crlf + "\r\n" + DIRTY,
         CLEAN + "\r\n" + crlf + "\r\n" + CLEAN, {"homoglyph": 2}),
        ("exact-blind-crlf", DIRTY + "\r\n" + crlf, CLEAN + "\r\n" + crlf, {"homoglyph": 1}),
        ("code-invisibles", fence(dirty_body, "JSON", mark="~~~~"),
         fence(expected_body, "JSON", mark="~~~~"), {"invisible": 1}),
        ("guard-code-url", guarded, guarded, {}),
        ("url-and-inline", DIRTY + " " + url + "&utm_source=chatgpt.com " + inline,
         CLEAN + " " + url + " " + inline, {"homoglyph": 1, "utm": 1}),
        ("prose-tag", fence('"' + DIRTY + '"', "text"), fence('"' + CLEAN + '"', "text"),
         {"homoglyph": 1}),
        ("mislabelled-prose", fence(DIRTY + ' "только утром"'),
         fence(CLEAN + ' "только утром"'), {"homoglyph": 1}),
        ("not-json-string", fence("'" + DIRTY + "'"), fence("'" + CLEAN + "'"),
         {"homoglyph": 1}),
    ]


# Node judges against authored expectations, not the Python cleaner's output.
NODE_TEST = r"""
const assert = require("assert").strict;
const fs = require("fs");
const cleanPaste = require(process.argv[1]).cleanPaste;
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
for (const [name, source, expected, counts] of cases) {
    const got = cleanPaste(source);
    assert.strictEqual(got.text, expected, name + ": cleaned text");
    assert.deepStrictEqual(got.counts, counts, name + ": counts");
    if (name === "json-only" || name === "exact-blind-crlf") {
        const row = got.text.split(/\r?\n/).find(line => line.startsWith("{"));
        assert.deepStrictEqual(Object.entries(JSON.parse(row)), [
            ["заказ", "первый"], ["з\u0061каз", "второй"]
        ], name + ": distinct keys and values");
    }
}
"""


class PreserveCode(unittest.TestCase):
    def test_clean_cli(self):
        for name, source, expected, counts in samples():
            with self.subTest(case=name):
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", str(CLI), "-", "--json"],
                    input=source.encode("utf-8"), capture_output=True, timeout=30,
                )
                self.assertEqual(proc.returncode, int(bool(counts)), proc.stderr)
                result = json.loads(proc.stdout.decode("utf-8"))
                self.assertEqual(result["text"], expected)
                self.assertIs(result["changed"], bool(counts))
                self.assertEqual(result["counts"], counts)
                if name in ("json-only", "exact-blind-crlf"):
                    obj = next(line for line in result["text"].splitlines() if line.startswith("{"))
                    self.assertEqual(json.loads(obj, object_pairs_hook=list), EXPECTED_PAIRS)

    def test_site_engine(self):
        proc = subprocess.run(
            ["node", "-e", NODE_TEST, str(ENGINE)],
            input=json.dumps(samples()).encode("ascii"), capture_output=True, timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))


if __name__ == "__main__":
    unittest.main()
