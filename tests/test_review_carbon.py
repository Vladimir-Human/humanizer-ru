# -*- coding: utf-8 -*-
"""Focused regression tests for Carbon cross-lab review fixes (offline stdlib)."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"


def _load(name: str):
    spec = importlib.util.spec_from_file_location("_carbon_" + name, SCRIPTS / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


build_directory = _load("build_directory")
build_zip = _load("build_zip")
gate = _load("check_integrations")
release = _load("release_bundle")


class CarbonReviewRegressions(unittest.TestCase):
    def test_directory_builder_skill_payload_and_sparse_and_full_link_controls(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            out_dir = base / "catalog"
            out_zip = base / "skill.zip"
            names = build_directory.build(out_dir, ROOT)
            self.assertEqual(build_directory.verify(out_dir, ROOT), [])
            self.assertEqual(names, list(build_directory.DIRECTORY_FILES_V1))
            self.assertEqual(len(names), 16)
            for doc in ("README.md", "README.en.md"):
                text = (out_dir / doc).read_text(encoding="utf-8")
                self.assertIn("](https://github.com/Vladimir-Human/humanizer-ru/tree/main/eval/)", text)
                self.assertNotIn("](eval/)", text)
            build_zip.build(out_zip, ROOT / "skills/humanizer-ru")
            # Independent of an unpinned sibling bundle. CI compare-local binds the frozen one.
            with zipfile.ZipFile(out_zip) as z:
                expected = {n.removeprefix("skills/") for n in names if n.startswith("skills/")}
                self.assertEqual(set(z.namelist()), expected)
                for name in expected:
                    self.assertEqual(z.read(name), (out_dir / "skills" / name).read_bytes())

            # This is a generated marker, not a copy of eval or a real protected input.
            synthetic = base / "synthetic checkout"
            marker = synthetic / build_directory.SKILL / "SKILL.md"
            marker.parent.mkdir(parents=True)
            marker.write_bytes(b"# fixture\n")
            def rewrite(link):
                return build_directory.rewrite_links("[x](" + link + ")", "README.md", synthetic,
                                                     "https://github.com/o/r", set(names))
            target = "[x](https://github.com/o/r/tree/main/eval/)"
            self.assertEqual(rewrite("eval/"), target)
            for bad in ("eval", "eval/missing.md", "no/such/path.md", "../outside.md"):
                with self.subTest(bad=bad), self.assertRaises(SystemExit):
                    rewrite(bad)
            ordinary = synthetic / "eval"
            ordinary.write_bytes(b"not a directory")
            with self.assertRaises(SystemExit):
                rewrite("eval/")
            ordinary.unlink()
            ordinary.mkdir()
            self.assertEqual(rewrite("eval/"), target)
            self.assertEqual(rewrite("eval"), target.replace("eval/)", "eval)"))
            # _mode is the existing lstat/reparse guard, used by member(). Do not require
            # Windows link privileges just to exercise the builder's propagation boundary.
            actual_mode = build_directory.skill_files._mode
            def rejected(path):
                if path == ordinary:
                    raise SystemExit("fixture: redirected directory")
                return actual_mode(path)
            with mock.patch.object(build_directory.skill_files, "_mode", side_effect=rejected):
                with self.assertRaisesRegex(SystemExit, "redirected directory"):
                    rewrite("eval/")

    def test_wrong_sha_and_unattested_smoke_or_integration_bundles_rejected(self):
        commit_a = "a" * 40
        commit_b = "b" * 40
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            bundle_dir = base / "bundle"
            bundle_dir.mkdir()
            assets = {}
            for name in sorted(release.ASSETS):
                raw = name.encode("ascii")
                (bundle_dir / name).write_bytes(raw)
                assets[name] = {
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "bytes": len(raw),
                    "version": release.VERSION,
                }
            manifest_bytes = json.dumps({
                "schema": 1,
                "commit": commit_a,
                "version": release.VERSION,
                "assets": assets,
            }).encode("utf-8")
            (bundle_dir / "manifest.json").write_bytes(manifest_bytes)

            # 1. HUMANIZER_REQUIRE_INTEGRATIONS=1 forbids unpinned installed-smoke.
            with mock.patch.dict(os.environ, {"HUMANIZER_REQUIRE_INTEGRATIONS": "1"}):
                with self.assertRaisesRegex(ValueError, "SHA"):
                    release.prepare_smoke_wheels(gate, bundle_dir, base / "s0", None, None)

            # 2. Local rehearsal without --source-commit still rejects bundle if checkout HEAD != manifest commit.
            with mock.patch.dict(os.environ, {"HUMANIZER_REQUIRE_INTEGRATIONS": "0"}), \
                    mock.patch.object(gate, "check_checkout_commit", return_value=commit_b), \
                    mock.patch.object(gate, "wheelhouse", return_value=base):
                with self.assertRaisesRegex(ValueError, "SHA в манифесте"):
                    gate.verify(bundle_dir)
                (base / ".git").mkdir()
                with mock.patch.object(release, "ROOT", base):
                    with self.assertRaisesRegex(ValueError, "SHA в манифесте"):
                        release.prepare_smoke_wheels(gate, bundle_dir, base / "s1", None, None)

            # 3. Asset size and version mismatches in manifest.json are rejected before copy completion.
            for idx, (field, bad_val) in enumerate((("bytes", 999999), ("version", "4.5.0"))):
                tampered = copy.deepcopy(assets)
                first = next(iter(tampered))
                tampered[first][field] = bad_val
                (bundle_dir / "manifest.json").write_bytes(json.dumps({
                    "schema": 1, "commit": commit_a, "version": release.VERSION, "assets": tampered,
                }).encode("utf-8"))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    gate.snapshot(bundle_dir, base / f"bad-{idx}", None, commit_a)

    def test_release_admission_blocks_wrong_target_unskipped_jobs_and_partial_output(self):
        commit_a = "a" * 40
        commit_b = "b" * 40
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            src = base / "src"
            src.mkdir()
            for name in release.ASSETS:
                if name == release.PAGES:
                    with tarfile.open(src / name, "w") as t:
                        ti = tarfile.TarInfo("index.html")
                        ti.size = 2
                        t.addfile(ti, io.BytesIO(b"ok"))
                elif name in release.WHEELS:
                    with zipfile.ZipFile(src / name, "w") as z:
                        z.writestr("u.dist-info/METADATA",
                                   f"Name: {release.WHEELS[name]}\nVersion: {release.VERSION}\n\n")
                elif name in release.EXT:
                    with zipfile.ZipFile(src / name, "w") as z:
                        z.writestr("manifest.json", json.dumps({"version": release.VERSION, "manifest_version": 3}))
                else:
                    with zipfile.ZipFile(src / name, "w") as z:
                        z.writestr("a.txt", b"ok")
            ident = release.ident(commit_a, "35", "1", commit_b)
            mbytes = release.canonical(release.manifest(src, ident))
            (src / "manifest.json").write_bytes(mbytes)
            mdigest = hashlib.sha256(mbytes).hexdigest()

            assets = [
                {"name": q.name, "state": "uploaded", "size": q.stat().st_size,
                 "digest": "sha256:" + release.sha(q.read_bytes())}
                for q in src.iterdir()
            ]
            rel_ok = {"id": 9, "tag_name": release.TAG, "draft": True, "prerelease": False,
                      "immutable": False, "target_commitish": commit_a}
            release.check_release(rel_ok, "9", "draft", src, assets, commit=commit_a)
            release.check_release(dict(rel_ok, target_commitish="main"), "9", "draft", src, assets, commit=commit_a)
            without_target = dict(rel_ok)
            without_target.pop("target_commitish")
            with self.assertRaises(ValueError):
                release.check_release(without_target, "9", "draft", src, assets, commit=commit_a)
            for bad_tc in (commit_b, "legacy-v3", "", None):
                with self.subTest(target_commitish=bad_tc), self.assertRaises(ValueError):
                    release.check_release(dict(rel_ok, target_commitish=bad_tc),
                                          "9", "draft", src, assets, commit=commit_a)

            # Non-list statuses payload raises ValueError cleanly.
            with self.assertRaises(ValueError):
                release.check_archive_status({"message": "error"}, "101", "35", mdigest)

            # Unskipped sibling job in workflow_dispatch protected run must be rejected.
            prun = {
                "id": 88, "run_attempt": 1, "path": ".github/workflows/ci.yml",
                "event": "workflow_dispatch", "head_branch": "main", "head_sha": commit_a,
                "repository": {"full_name": "o/r"}, "head_repository": {"full_name": "o/r"},
                "display_title": f"protected 35 {commit_b} {mdigest}",
                "status": "completed", "conclusion": "success",
            }
            psteps = [{"name": s, "status": "completed", "conclusion": "success"} for s in (
                "Verify sealed input", "Protected parity",
                "Protected baseline and properties", "Protected offline unit modules",
            )]
            pjob = {"name": "protected-archive", "run_id": 88, "runner_group_name": "humanizer-protected",
                    "labels": ["humanizer-offline"], "status": "completed", "conclusion": "success", "steps": psteps}
            skipped_freeze = {"name": "freeze", "run_id": 88, "status": "completed", "conclusion": "skipped"}
            release.check_protected_run(prun, {"total_count": 2, "jobs": [pjob, skipped_freeze]},
                                        "o/r", ident, mdigest, "88")
            with self.assertRaises(ValueError):
                release.check_protected_run(
                    prun, {"total_count": 2, "jobs": [pjob, dict(skipped_freeze, conclusion="success")]},
                    "o/r", ident, mdigest, "88",
                )

            # Failed admit() after artifact download (e.g. revoked attestation) leaves no destination dir.
            container = base / "artifact-container.zip"
            with zipfile.ZipFile(container, "w") as z:
                for q in sorted(src.iterdir()):
                    z.writestr(q.name, q.read_bytes())
            cbytes = container.read_bytes()
            cdigest = "sha256:" + release.sha(cbytes)
            pub_jobs = [
                {"name": n, "status": "completed", "conclusion": "success", "run_id": 35,
                 "labels": [release.RUNNER_LABELS[n]],
                 "steps": [{"name": s, "status": "completed", "conclusion": "success"}
                           for s in release.REQUIRED_STEPS[n]]}
                for n in sorted(release.JOBS)
            ]
            pub_jobs.append({"name": "protected-archive", "status": "completed", "conclusion": "skipped", "run_id": 35})
            pub_run = {
                "id": 35, "run_attempt": 1, "event": "push", "head_branch": "main",
                "path": ".github/workflows/ci.yml", "head_sha": commit_a,
                "status": "completed", "conclusion": "success",
                "repository": {"full_name": "o/r"}, "head_repository": {"full_name": "o/r"},
            }
            status_calls = 0

            def fake_gh(argv, stdout=None, **kwargs):
                nonlocal status_calls
                route = argv[-1]
                if route.endswith("/zip"):
                    stdout.write(cbytes)
                    return subprocess.CompletedProcess(argv, 0)
                if route.endswith("/statuses?per_page=100"):
                    status_calls += 1
                    state = "success" if status_calls == 1 else "failure"
                    return json.dumps([{
                        "context": "humanizer/isolated-archive", "state": state,
                        "creator": {"id": 101}, "description": f"run=35 manifest={mdigest} proof=88",
                    }]).encode("utf-8")
                if route.endswith("/actions/runs/35"):
                    return json.dumps(pub_run).encode("utf-8")
                if route.endswith("/actions/runs/35/attempts/1/jobs?per_page=100"):
                    return json.dumps({"total_count": len(pub_jobs), "jobs": pub_jobs}).encode("utf-8")
                if route.endswith("/actions/runs/88"):
                    return json.dumps(prun).encode("utf-8")
                if route.endswith("/actions/runs/88/attempts/1/jobs?per_page=100"):
                    return json.dumps({"total_count": 1, "jobs": [pjob]}).encode("utf-8")
                if route.endswith("/actions/artifacts/77"):
                    return json.dumps({
                        "id": 77, "name": f"humanizer-460-35-1-{commit_a}", "expired": False,
                        "size_in_bytes": len(cbytes), "digest": cdigest,
                        "workflow_run": {"id": 35, "head_sha": commit_a, "head_branch": "main"},
                    }).encode("utf-8")
                raise AssertionError("Unexpected route: " + route)

            dest = base / "accepted-out"
            env = {
                "GITHUB_REPOSITORY": "o/r", "ACCEPT_RUN": "35", "ACCEPT_ARTIFACT": "77",
                "ACCEPT_SHA": commit_a, "ACCEPT_BASE": commit_b, "ACCEPT_MANIFEST": mdigest,
                "ARCHIVE_ATTESTOR_ID": "101",
            }
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(subprocess, "check_output", side_effect=fake_gh), \
                    mock.patch.object(subprocess, "run", side_effect=fake_gh):
                with self.assertRaises(ValueError):
                    release.admit(dest, "candidate")
            self.assertFalse(dest.exists())

    def test_frozen_extension_matches_independent_build_for_both_browsers(self):
        names = [gate.EXT, "humanizer-ru-extension-firefox.zip"]
        with tempfile.TemporaryDirectory() as td:
            a, b = Path(td) / "frozen", Path(td) / "rebuilt"
            a.mkdir()
            b.mkdir()
            for name in names:
                for output in (a, b):
                    with zipfile.ZipFile(output / name, "w") as z:
                        meta = zipfile.ZipInfo("example.txt", date_time=(2020, 1, 1, 0, 0, 0))
                        z.writestr(meta, b"same")
            gate.compare_extension_build(a, b)
            for changed in names:
                original = (a / changed).read_bytes()
                (a / changed).write_bytes(original + b"not byte-identical")
                with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "Frozen extension"):
                    gate.compare_extension_build(a, b)
                (a / changed).write_bytes(original)

    def test_ci_workflow_guards_against_silent_skips_sparse_seal_and_asserts(self):
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertIn("unexpected_skips", ci)
        self.assertIn("result.expectedFailures", ci)
        self.assertIn("result.testsRun < 500", ci)
        self.assertIn("result.testsRun != len(planned)", ci)
        self.assertNotIn('case.id().startswith(("test_bump_version.", "test_build_facts."))', ci)
        self.assertIn("why != allowed_reasons[case.id()]", ci)
        self.assertIn("test -s /tmp/index-state", ci)
        self.assertNotIn('grep -v "^H " || true', ci)
        self.assertIn("git ls-files -v", ci)
        self.assertIn("git diff --cached --quiet", ci)
        self.assertIn('git merge-base --is-ancestor "$3" "$1"', ci)
        self.assertNotIn("assert hashlib.sha256", ci)
        self.assertIn('doc.get("commit") != os.environ["COMMIT"]', ci)


if __name__ == "__main__":
    unittest.main()
