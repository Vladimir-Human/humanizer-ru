"""Negative controls for artifact consumption and optional-vs-mandatory discovery."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("integration_gate", ROOT / "scripts/check_integrations.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class ArtifactBoundary(unittest.TestCase):
    def test_wheel_metadata_must_be_at_root_and_unique(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, HUMANIZER_WHEELHOUSE=tmp):
            wheel = Path(tmp) / "bundle-1-py3-none-any.whl"
            with zipfile.ZipFile(wheel, "w") as z:
                z.writestr("pkg/_vendor/lib-1.dist-info/METADATA", "Name: lib\n")
            with self.assertRaises((ValueError, RuntimeError)):
                gate.wheelhouse()
            with zipfile.ZipFile(wheel, "a") as z:
                z.writestr("bundle-1.dist-info/METADATA", "Name: bundle\n")
            self.assertEqual(gate.wheelhouse(), Path(tmp).resolve())
            with zipfile.ZipFile(wheel, "a") as z:
                z.writestr("other-1.dist-info/METADATA", "Name: other\n")
            with self.assertRaises((ValueError, RuntimeError)):
                gate.wheelhouse()

    def test_firefox_bytes_and_permissions_must_match_accepted_chromium(self):
        version = "4.6.0"
        cm = {"version": version, "manifest_version": 3, "background": {"service_worker": "background.js"},
              "permissions": ["activeTab"]}
        fm = dict(cm, background={"scripts": ["background.js"]}, browser_specific_settings={
            "gecko": {"id": "humanizer-ru@vladimir-human.github.io",
                      "data_collection_permissions": {"required": ["none"]}}})
        def put(path, manifest, data, extras=()):
            with zipfile.ZipFile(path, "w") as out:
                out.writestr("manifest.json", json.dumps(manifest))
                out.writestr("background.js", data)
                for name in extras:
                    out.writestr(name, b"extra")
        with tempfile.TemporaryDirectory() as td:
            chrome, firefox = (Path(td) / name for name in ("chrome.zip", "firefox.zip"))
            put(chrome, cm, b"accepted")
            put(firefox, fm, b"accepted")
            gate.verify_extension_pair(chrome, firefox, version)
            for description, manifest, data, extras in (
                ("changed script", fm, b"modified", ()),
                ("changed permission", dict(fm, permissions=["tabs"]), b"accepted", ()),
                ("extra file", fm, b"accepted", ("other.js",)),
                ("wrong version", dict(fm, version="4.5.0"), b"accepted", ())):
                with self.subTest(description):
                    put(firefox, manifest, data, extras)
                    with self.assertRaises(ValueError):
                        gate.verify_extension_pair(chrome, firefox, version)

    def test_independent_manifest_digest_checked_before_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            data = b'{"schema":1,"version":"4.6.0","commit":"other","assets":{}}\n'
            (base / "manifest.json").write_bytes(data)
            with self.assertRaisesRegex(ValueError, "SHA манифеста"):
                gate.snapshot(base, base / "copy", "0" * 64, "a" * 40)
            with self.assertRaisesRegex(ValueError, "SHA в манифесте"):
                gate.snapshot(base, base / "copy", hashlib.sha256(data).hexdigest(), "a" * 40)
            self.assertFalse((base / "copy").exists())

    def test_pages_never_traverses_or_reads_a_link(self):
        for bad in ("../outside.txt", "./X:/bad", "./EXTRA/../file", "./file:stream", "symlink"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                src = root / "input.tar"
                with tarfile.open(src, "w") as tar:
                    entry = tarfile.TarInfo(bad)
                    entry.size = 1
                    if bad == "symlink":
                        entry.type = tarfile.SYMTYPE
                        entry.linkname = "../outside.txt"
                        entry.size = 0
                    tar.addfile(entry, io.BytesIO(b"x"))
                with self.assertRaises(ValueError):
                    gate.unpack_site(src, root / "site")
                self.assertFalse((root / "outside.txt").exists())

    def test_duplicate_fields_and_unexpected_asset_names(self):
        with self.assertRaises(ValueError):
            json.loads('{"assets":{},"assets":{}}', object_pairs_hook=gate.unique)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "manifest.json").write_text('{"schema":1,"version":"4.6.0","assets":{"../../x":{}}}',
                                                encoding="utf-8")
            with self.assertRaises(ValueError):
                gate.snapshot(root, root / "out")
            self.assertFalse((root / "out").exists())

    @unittest.skipUnless(sys.version_info >= (3, 11), "Проверка файла комплекта требует Python 3.11+.")
    def test_changed_byte_rejected_before_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            names = [n + "-4.6.0-py3-none-any.whl" for n in (gate.CORE, gate.MCP)]
            names += ["humanizer-ru-skill.zip", "humanizer-ru-directory.zip", gate.EXT,
                      "humanizer-ru-extension-firefox.zip", gate.PAGES]
            sha = hashlib.sha256(b"x").hexdigest()
            for name in names:
                (base / name).write_bytes(b"x")
            (base / names[0]).write_bytes(b"y")
            (base / "manifest.json").write_text(json.dumps({
                "schema": 1, "version": "4.6.0", "assets": {n: {"sha256": sha} for n in names}
            }), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA"):
                gate.snapshot(base, base / "out")

    def test_stdlib_discovers_hook_test_without_pre_commit(self):
        # -S hides site-packages. Real hook execution belongs in the installed test environment.
        code = """
import sys, unittest
suite = unittest.defaultTestLoader.discover(sys.argv[1], pattern="test_action.py")
def flat(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from flat(t)
        else:
            yield t
case, = [t for t in flat(suite) if t.id().endswith(".test_real_installed_hooks_separate_from_action")]
out = unittest.TestResult()
case.run(out)
if sys.argv[2] == "strict":
    ok = len(out.failures) == 1 and "pre-commit" in out.failures[0][1] and not out.skipped
else:
    ok = len(out.skipped) == 1 and "pre-commit" in out.skipped[0][1] and not out.failures
if not (out.testsRun == 1 and ok and not out.errors):
    raise SystemExit(str(out))
"""
        env = os.environ.copy()
        env.pop("HUMANIZER_REQUIRE_INTEGRATIONS", None)
        for mode in ("basic", "strict"):
            if mode == "strict":
                env["HUMANIZER_REQUIRE_INTEGRATIONS"] = "1"
            subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(ROOT / "tests"), mode],
                           check=True, stdin=subprocess.DEVNULL, env=env, timeout=60)


if __name__ == "__main__":
    unittest.main()
