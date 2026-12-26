"""Exact link-boundary/UTM regressions for both offline engines; no accepted bundle needed."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
JS = ROOT / "site" / "check" / "facts.js"
U = "https://guide.example.invalid/open"
Q = U + "?view="
TRACK = "utm_source=openai"


def md(url):
    return "[ref](" + url + ")"


def change(name, wrap, old, new):
    return name, wrap(old), wrap(new), old, new


def same(name, old, new):
    return name, old, new, "", ""


CASES = (
    change("wheel counterexample", md, Q + "card_", Q + "card~"),
    change("ordinary destination edit", md, Q + "card", Q + "sheet"),
    change("missing path suffix", md, U + "_", U),
    change("fragment suffix", md, U + "#top~", U + "#top_"),
    change("astral prefix and punctuation inside", lambda u: "\U0001f4ce " + md(u) + ".",
           Q + "card.", Q + "card!"),
    change("spaced destination with title", lambda u: '[ref](  ' + u + ' "note" )', Q + "v.", Q + "v!"),
    change("autolink literal punctuation", lambda u: "<" + u + ">", U + ";", U + ","),
    same("external Markdown punctuation", md(Q + "card_") + ".", md(Q + "card_") + "!"),
    ("bare query plus prose punctuation", Q + "card_,", Q + "card~.", Q + "card_", Q + "card~"),
    same("bare sentence punctuation", U + ".", U + "!"),
    change("literal balanced path close", md, U + "_(notes)", U + "_(note)"),
    same("external parentheses are not data", "(" + U + "_(notes)).", U + "_(notes)"),
    same("tracking after balanced path", md(U + "_(notes)?" + TRACK), md(U + "_(notes)")),
    same("assistant tracking plus author fields",
         md(Q + "card_&" + TRACK + "#top~"), md(Q + "card_#top~")),
    ("data edit despite real tracking", md(Q + "card_&" + TRACK), md(Q + "card~"),
     Q + "card_", Q + "card~"),
    change("author tracking lookalikes", md, U + "?" + TRACK + "_", U + "?" + TRACK + "~"),
    change("literal period in delimited source value", md, U + "?" + TRACK + ".", U),
    ("bare author source versus removed parameter", U + "?" + TRACK + "_", U, U + "?" + TRACK + "_", U),
    same("authored campaign survives encoded separator",
         md(U + "?utm_campaign=autumn&amp;" + TRACK + "#top_"), md(U + "?utm_campaign=autumn#top_")),
    same("bare assistant tracking before sentence stop", U + "?" + TRACK + ".", U + "!"),
    same("emphasis around tracking", "**see " + U + "?" + TRACK + "**.", "**see " + U + "**."),
    same("strike markup around assistant tracking", "~~" + U + "?" + TRACK + "~~.", U),
    same("one underscore belongs to the address", "_" + Q + "card__.", Q + "card_"),
    same("one tilde belongs to the address", "~~" + Q + "card~~~.", Q + "card~"),
)


# Each engine is tested against labeled expectations, not against its peer.
NODE_CHECK = r"""
const fs = require("fs"), assert = require("assert").strict;
const engine = require(process.argv[1]);
const cases = JSON.parse(fs.readFileSync(0, "utf8"));
for (const [name, before, after, lost, added] of cases) {
    const r = engine.compare(before, after);
    const expected = lost ? [["lost", "ссылка", lost], ["added", "ссылка", added]] : [];
    const rows = r.errors.map(e => [e.kind, e.what, e.detail]);
    const key = triples => triples.map(row => JSON.stringify(row)).sort();
    assert.deepStrictEqual(key(rows), key(expected), name + ": URL errors");
    assert.deepStrictEqual(r.checks, [], name + ": checks");
    assert.strictEqual(r.counts.url, 1, name + ": source URL count");
}
process.stdout.write(String(cases.length));
"""


class PreserveURL(unittest.TestCase):
    def test_python_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "after.md"
            for name, before, after, lost, added in CASES:
                with self.subTest(case=name):
                    target.write_bytes(after.encode("utf-8"))
                    run = subprocess.run(
                        [sys.executable, "-I", "-B", "-S", str(PY), "-", str(target), "--json"],
                        input=before.encode("utf-8"), capture_output=True, cwd=tmp, timeout=30)
                    self.assertEqual(run.returncode, int(bool(lost)), run.stderr.decode("utf-8", "replace"))
                    report = json.loads(run.stdout.decode("utf-8"))
                    rows = [(e["kind"], e["what"], e["detail"]) for e in report["errors"]]
                    expected = [("lost", "ссылка", lost), ("added", "ссылка", added)] if lost else []
                    self.assertCountEqual(rows, expected)
                    self.assertEqual(report["checks"], [])
                    self.assertEqual(report["counts"]["url"], 1)

    def test_javascript_engine(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "Node is required for the repository's JavaScript checks")
        run = subprocess.run(
            [node, "-e", NODE_CHECK, str(JS)], capture_output=True, timeout=60,
            input=json.dumps(CASES, ensure_ascii=False).encode("utf-8"))
        self.assertEqual(run.returncode, 0, run.stderr.decode("utf-8", "replace"))
        self.assertEqual(run.stdout, str(len(CASES)).encode("ascii"))


if __name__ == "__main__":
    unittest.main()
