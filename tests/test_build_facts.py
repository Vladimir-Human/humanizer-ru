#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Host-run generator tests. Do not require pytest, a network or a model."""

import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
PRODUCT = Path("skills/humanizer-ru/scripts/check_facts.py")
EXPECTED = (
    "00_preamble.py", "10_lexicon.py", "20_normalization_names.py",
    "30_facts_clauses.py", "40_values_dates.py", "50_extract.py",
    "60_text_index_tracking.py", "70_relationships.py", "80_compare.py",
    "90_report_receipt.py", "99_cli.py",
)

# Preserve odd but legal input: an anchor-like comment, Unicode line/paragraph
# separators inside a string, and decorated classes/functions. Strip no bytes.
SOURCE = '''#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

def marked(obj):
    obj.marked = True
    return obj

def decorator(enabled):
    return marked if enabled else (lambda obj: obj)

# START_BLOCK_LEXICON
SEP = " "
EXAMPLE = "кофе\\u2028чай\\u2029мёд"
# END_BLOCK_LEXICON

def _norm(text):
    return text.strip()

@decorator(
    True,
)
class Fact:
    def _ordinal(self):
        return -1

# text: def _ordinal(raw):
def _ordinal(raw):
    return int(raw)

# START_CONTRACT: extract
# END_CONTRACT: extract
@marked
def extract(text):
    return _norm(text)

_CLAUSE_CONJ_WORDS = ("и",)
def _pair_short_dates(left, right):
    return (left, right)

def compare(before, after):
    return before == after

KIND_RU = {"ok": "готово"}

def _read(path):
    return path

if __name__ == "__main__":
    print("Пример")
'''.replace("\\u2028", "\u2028").replace("\\u2029", "\u2029").encode("utf-8")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class BuildFactsTests(unittest.TestCase):
    def setUp(self):
        self.sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(self.sandbox.cleanup)
        self.base = Path(self.sandbox.name)
        self.root = self.base / "Рабочая копия"
        self.generator = self.root / "scripts/build_facts.py"
        self.generator.parent.mkdir(parents=True)
        shutil.copyfile(REPO / "scripts/build_facts.py", self.generator)
        self.product = self.root / PRODUCT
        self.product.parent.mkdir(parents=True)
        self.product.write_bytes(SOURCE)
        self.parts = self.root / "src/facts"
        self.outside = self.base / "отдельно"
        self.outside.mkdir()

    def invoke(self, *args, status=0):
        result = subprocess.run([sys.executable, "-I", "-B", str(self.generator), *args],
                                cwd=str(self.outside), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        return result

    def snapshot(self):
        # Use mtime, not atime: read-only checking may update filesystem atime.
        return {p.relative_to(self.root): (p.stat().st_mtime_ns,
                                           p.read_bytes() if p.is_file() else None)
                for p in self.root.rglob("*")}

    def test_seed_build_check_and_repeat(self):
        out = self.invoke("--split", "--expect-sha256", sha(SOURCE))
        self.assertIn(sha(SOURCE).encode("ascii"), out.stdout)
        self.assertEqual(tuple(sorted(p.name for p in self.parts.iterdir())), EXPECTED)
        parts = [(self.parts / n).read_bytes() for n in EXPECTED]
        self.assertEqual(b"".join(parts), SOURCE)
        self.assertIn(b"# END_BLOCK_LEXICON", parts[1])
        self.assertIn(b"@decorator(\n    True,\n)\nclass Fact:", parts[3])
        self.assertIn(b"# START_CONTRACT: extract", parts[5])
        self.assertIn(b"@marked\ndef extract", parts[5])
        self.product.unlink()
        self.invoke("--check", status=1)
        self.assertFalse(self.product.exists())
        self.invoke()
        self.assertEqual(self.product.read_bytes(), SOURCE)
        first = self.snapshot()
        self.invoke()
        self.invoke("--check")
        self.assertEqual(self.snapshot(), first)

    def test_seed_is_reproducible_in_an_independent_checkout(self):
        self.invoke("--split")
        first = [(self.parts / name).read_bytes() for name in EXPECTED]
        second_root = self.base / "independent"
        generator = second_root / "scripts/build_facts.py"
        product = second_root / PRODUCT
        generator.parent.mkdir(parents=True)
        product.parent.mkdir(parents=True)
        shutil.copyfile(self.generator, generator)
        product.write_bytes(SOURCE)
        args = [sys.executable, "-I", "-B", str(generator)]
        subprocess.run(args + ["--split"], cwd=str(self.outside), check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(first, [(second_root / "src/facts" / name).read_bytes()
                                 for name in EXPECTED])
        product.unlink()
        subprocess.run(args, cwd=str(self.outside), check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        self.assertEqual(product.read_bytes(), SOURCE)

    def test_seed_never_replaces_existing_directory(self):
        self.parts.mkdir(parents=True)
        self.invoke("--split", status=1)
        note = self.parts / "keep"
        note.write_bytes(b"my changes")
        before = self.snapshot()
        self.invoke("--split", status=1)
        self.assertEqual(self.snapshot(), before)

    def test_pinned_seed_mismatch_is_read_only(self):
        before = self.snapshot()
        self.invoke("--split", "--expect-sha256", "0" * 64, status=1)
        self.assertEqual(self.snapshot(), before)
        self.invoke("--split", "--check", status=2)

    def test_fragment_edit_is_explicit_and_buildable(self):
        self.invoke("--split")
        section = self.parts / "40_values_dates.py"
        section.write_bytes(section.read_bytes().replace(b"int(raw)", b"int(raw, 10)"))
        before = self.snapshot()
        self.invoke("--check", status=1)
        self.invoke("--expect-sha256", sha(SOURCE), status=1)
        self.assertEqual(self.snapshot(), before)
        self.invoke()
        self.assertEqual(self.product.read_bytes(), SOURCE.replace(b"int(raw)", b"int(raw, 10)"))
        self.invoke("--check")

    def test_missing_unexpected_names_and_directories(self):
        self.invoke("--split")
        part = self.parts / EXPECTED[1]
        original = part.read_bytes()
        part.unlink()
        self.invoke(status=1)
        part.mkdir()
        self.invoke(status=1)
        part.rmdir()
        part.write_bytes(original)
        extra = self.parts / "05_extra.py"
        extra.write_bytes(b"x = 1\n")
        self.invoke("--check", status=1)
        extra.unlink()
        (self.parts / "__pycache__").mkdir()
        self.invoke(status=1)
        self.assertEqual(self.product.read_bytes(), SOURCE)

    def test_same_combined_bytes_wrong_partition(self):
        self.invoke("--split")
        first = self.parts / EXPECTED[0]
        second = self.parts / EXPECTED[1]
        line, rest = second.read_bytes().split(b"\n", 1)
        first.write_bytes(first.read_bytes() + line + b"\n")
        second.write_bytes(rest)
        self.assertEqual(b"".join((self.parts / n).read_bytes() for n in EXPECTED), SOURCE)
        self.invoke("--check", status=1)

    def test_seed_fails_closed_on_invalid_inputs(self):
        invalid = (
            SOURCE.replace(b"SEP =", b"SPACE ="),
            SOURCE.replace(b"SEP =", b"SEP = None\nSEP ="),
            SOURCE.replace(b"SEP =", b"a = 1; SEP ="),
            SOURCE.replace(b"def _norm(text):", b"def _ordinal(text):")
                  .replace(b"def _ordinal(raw):\n    return", b"def _norm(raw):\n    return"),
            SOURCE.replace(b"\n", b"\r\n"),
            b"\xef\xbb\xbf" + SOURCE,
            SOURCE + b"\xff\n",
            SOURCE + b"\x00\n",
            SOURCE.replace(b"coding: utf-8", b"coding: latin1"),
            SOURCE + b"if True:\n",
            SOURCE + b"return 0\n",
            SOURCE + b"if False:\n    from .private import value\n",
        )
        for candidate in invalid:
            with self.subTest(digest=sha(candidate)):
                self.product.write_bytes(candidate)
                self.invoke("--split", status=1)
                self.assertEqual(self.product.read_bytes(), candidate)
                self.assertFalse(self.parts.exists())

    def test_invalid_fragment_never_replaces_output(self):
        self.invoke("--split")
        section = self.parts / "99_cli.py"
        original = section.read_bytes()
        for bad in (b"\xef\xbb\xbf" + original, original + b"x = (\n", b"", b"\r\n"):
            with self.subTest(modified_size=len(bad)):
                section.write_bytes(bad)
                self.invoke(status=1)
                self.assertEqual(self.product.read_bytes(), SOURCE)

    def test_exclusive_size_cap_on_seed_and_join(self):
        prefix = SOURCE + b"#"
        at_cap = prefix + b"x" * (262144 - len(prefix) - 1) + b"\n"
        self.assertEqual(len(at_cap), 262144)
        self.product.write_bytes(at_cap)
        self.invoke("--split", status=1)
        self.assertFalse(self.parts.exists())
        accepted = at_cap[:-2] + b"\n"
        self.assertEqual(len(accepted), 262143)
        self.product.write_bytes(accepted)
        self.invoke("--split")
        self.invoke("--check")
        tail = self.parts / "99_cli.py"
        tail.write_bytes(tail.read_bytes() + b"\n")
        self.invoke(status=1)
        self.assertEqual(self.product.read_bytes(), accepted)

    def test_preserves_no_final_lf(self):
        data = SOURCE.rstrip(b"\n")
        self.product.write_bytes(data)
        self.invoke("--split")
        self.product.unlink()
        self.invoke()
        self.assertEqual(self.product.read_bytes(), data)

    def test_checks_require_data_without_initializing(self):
        before = self.snapshot()
        self.invoke("--check", status=1)
        self.assertEqual(self.snapshot(), before)

    def test_refuses_linked_fragment(self):
        self.invoke("--split")
        target = self.parts / "40_values_dates.py"
        elsewhere = self.base / "not-a-fragment"
        target.rename(elsewhere)
        try:
            target.symlink_to(elsewhere)
        except (OSError, NotImplementedError) as exc:
            self.skipTest("Symlink creation is unavailable: " + str(exc))
        self.invoke("--check", status=1)
        self.assertEqual(self.product.read_bytes(), SOURCE)

    def test_validate_without_importing_source(self):
        data = SOURCE + b'raise RuntimeError("validation executed the source")\n'
        self.product.write_bytes(data)
        self.invoke("--split")
        self.invoke("--check")
        self.product.unlink()
        self.invoke()
        self.assertEqual(self.product.read_bytes(), data)

    def test_accepted_product_is_portable_after_round_trip(self):
        # This test intentionally does NOT skip when the real standalone is missing.
        accepted = (REPO / PRODUCT).read_bytes()
        self.product.write_bytes(accepted)
        self.invoke("--split", "--expect-sha256", sha(accepted))
        self.product.unlink()
        self.invoke()
        self.assertEqual(self.product.read_bytes(), accepted)
        # The import directory has only the regenerated product. Neither source
        # fragments nor project imports nor a configured PYTHONPATH are required.
        isolated = self.outside / "only-product"
        isolated.mkdir()
        standalone = isolated / "check_facts.py"
        standalone.write_bytes(self.product.read_bytes())
        script = ("import runpy, sys; m = runpy.run_path(sys.argv[1], run_name='isolated_checker'); "
                  "assert callable(m['extract']) and callable(m['compare']); "
                  "r = m['compare']('42', '42'); assert not r['errors'], r")
        result = subprocess.run([sys.executable, "-I", "-B", "-c", script, str(standalone)],
                                cwd=str(isolated), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                timeout=60)
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertEqual(set(p.name for p in isolated.iterdir()), {"check_facts.py"})


if __name__ == "__main__":
    unittest.main()
