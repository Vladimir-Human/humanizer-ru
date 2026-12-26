"""Offline regression tests for release-consumer input binding (stdlib + local Git)."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


GATE = load("check_integrations")
RELEASE = load("release_bundle")
COMMIT = "c" * 40


def bundle(folder):
    folder.mkdir()
    assets = {}
    for name in sorted(RELEASE.ASSETS):
        data = name.encode("ascii")
        (folder / name).write_bytes(data)
        assets[name] = {"sha256": hashlib.sha256(data).hexdigest()}
    raw = json.dumps({"schema": 1, "commit": COMMIT, "version": RELEASE.VERSION,
                      "assets": assets}).encode("ascii")
    (folder / "manifest.json").write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


class SmokeBindingTest(unittest.TestCase):
    def test_consumers_get_private_copies_not_original_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            source, dest = base / "bundle", base / "accepted"
            digest = bundle(source)
            with mock.patch.object(GATE, "check_checkout_commit") as check_head, \
                    mock.patch.object(GATE, "inspect_wheel") as inspect:
                paths = RELEASE.prepare_smoke_wheels(GATE, source, dest, digest, COMMIT)
            check_head.assert_called_once_with(COMMIT)
            self.assertEqual([call.args[0] for call in inspect.call_args_list], paths)
            self.assertEqual({p.name for p in paths}, set(RELEASE.WHEELS))
            for copy in paths:
                self.assertEqual(copy.parent, dest)
                (source / copy.name).write_bytes(b"changed-after-copy")
                self.assertEqual(copy.read_bytes(), copy.name.encode("ascii"))

    def test_mismatch_stops_before_wheel_consumption(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            source = base / "bundle"
            digest = bundle(source)
            with mock.patch.object(GATE, "check_checkout_commit"), \
                    mock.patch.object(GATE, "inspect_wheel") as inspect:
                for i, (sha, commit) in enumerate(((digest, None), (None, COMMIT),
                                                   ("0" * 64, COMMIT), (digest, "d" * 40))):
                    with self.subTest(i=i), self.assertRaises(ValueError):
                        RELEASE.prepare_smoke_wheels(GATE, source, base / str(i), sha, commit)
                (source / next(iter(RELEASE.WHEELS))).write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    RELEASE.prepare_smoke_wheels(GATE, source, base / "changed", digest, COMMIT)
                inspect.assert_not_called()


class CheckoutBindingTest(unittest.TestCase):
    def test_missing_modified_and_index_only_changes_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                       GIT_CONFIG_COUNT="0", GIT_ALLOW_PROTOCOL="file")
            for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR"):
                env.pop(key, None)
            def git(*args):
                return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "user.name=Fixture",
                                       "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgSign=false",
                                       *args], cwd=root, env=env, check=True, capture_output=True).stdout
            git("init", "-q", "--template=")
            rel = "test driver.py"
            path = root / rel
            path.write_bytes(b"# accepted\n")
            git("add", "--", rel)
            git("commit", "-qm", "fixture")
            head = git("rev-parse", "HEAD").decode("ascii").strip()
            GATE.verify_public_checkout(root, [rel], env, head)
            git("update-index", "--assume-unchanged", "--", rel)
            path.write_bytes(b"# different\n")
            with self.assertRaises(ValueError):
                GATE.verify_public_checkout(root, [rel], env, head)
            git("update-index", "--no-assume-unchanged", "--", rel)
            git("add", "--", rel)
            path.write_bytes(b"# accepted\n")
            with self.assertRaises(ValueError):
                GATE.verify_public_checkout(root, [rel], env, head)
            git("reset", "-q", "HEAD", "--", rel)
            path.unlink()
            with self.assertRaises(OSError):
                GATE.verify_public_checkout(root, [rel], env, head)


if __name__ == "__main__":
    unittest.main()
