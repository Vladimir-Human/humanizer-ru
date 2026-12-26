"""Offline cleanup contract for a bare link versus an explicit Markdown destination."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "skills/humanizer-ru/scripts/clean_paste.py"
ENGINE = ROOT / "site/check/engine.js"
HOST_PATH = "Docs.Example.invalid:8443/A%2fb/Кoлoc"
TAG = "utm_source=openai"
U = "HTTPS://" + HOST_PATH
L = "https://" + HOST_PATH
CASES = (
    # Same bytes, different ownership of the scheme spelling.
    ("bare", "См. " + U + "?" + TAG + ".", "См. " + L + ".", 1),
    ("destination", "[ref](" + U + "?" + TAG + ")", "[ref](" + U + ")", 1),
    ("autolink", "<" + U + "?" + TAG + ">", "<" + U + ">", 1),
    ("mixed-case-http", "**hTtP://" + HOST_PATH + "?" + TAG + "**!",
     "**http://" + HOST_PATH + "**!", 1),
    ("surviving-fields", U + "?a=%2F&amp;b=X&" + TAG + "&amp;c=Y#Frag%2f",
     L + "?a=%2F&amp;b=X&amp;c=Y#Frag%2f", 1),
    ("titled-empty-fragment", '[map](  ' + U + '?a=A&amp;b=B&' + TAG + '# "route")',
     '[map](  ' + U + '?a=A&amp;b=B# "route")', 1),
    ("several-tags", U + "?" + TAG + "&utm_source=claude.ai#Frag", L + "#Frag", 2),
    ("www-not-a-scheme", "WWW.Site.invalid:8080/A?" + TAG, "WWW.Site.invalid:8080/A", 1),
    ("author-only", U + "?utm_source=owner#Top", U + "?utm_source=owner#Top", 0),
    ("untracked", U, U, 0),
    ("literal-stop", "<" + U + "?" + TAG + ".>", "<" + U + "?" + TAG + ".>", 0),
    ("inline-code", "`" + U + "?" + TAG + "`", "`" + U + "?" + TAG + "`", 0),
)


NODE = r"""
const fs = require("fs"), {cleanPaste} = require(process.argv[1]);
const texts = JSON.parse(fs.readFileSync(0, "utf8"));
process.stdout.write(JSON.stringify(texts.map(text => {
  const first = cleanPaste(text);
  return [first, cleanPaste(first.text)];
})));
"""


class CleanupSchemeContract(unittest.TestCase):
    def check_cli(self, source, expected, n):
        p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(CLI), "-", "--json"],
                           input=source.encode("utf-8"), capture_output=True, timeout=30)
        self.assertEqual(p.returncode, int(bool(n)), p.stderr.decode("utf-8", "replace"))
        row = json.loads(p.stdout.decode("utf-8"))
        self.assertEqual(row["text"], expected)
        self.assertEqual(row["counts"], {"utm": n} if n else {})
        self.assertIs(row["changed"], bool(n))
        return row["text"]

    def test_cli_cleanup_and_second_pass(self):
        for label, source, expected, n in CASES:
            with self.subTest(case=label):
                once = self.check_cli(source, expected, n)
                self.check_cli(once, expected, 0)

    def test_site_engine_cleanup_and_second_pass(self):
        node = shutil.which("node")
        self.assertIsNotNone(node, "preinstalled Node is required for this offline gate")
        texts = [source for _, source, _, _ in CASES]
        p = subprocess.run([node, "-e", NODE, str(ENGINE)],
                           input=json.dumps(texts).encode("ascii"), capture_output=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr.decode("utf-8", "replace"))
        rows = json.loads(p.stdout.decode("utf-8"))
        self.assertEqual(len(rows), len(CASES))
        for (label, _, expected, n), (first, again) in zip(CASES, rows):
            with self.subTest(case=label):
                self.assertEqual(first, {"text": expected, "counts": {"utm": n} if n else {}})
                self.assertEqual(again, {"text": expected, "counts": {}})


if __name__ == "__main__":
    unittest.main()
