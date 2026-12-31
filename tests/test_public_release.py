"""Public release proof: a real push and matching assets, independently of archive coverage."""
# START_MODULE_CONTRACT
# PURPOSE: Exercise public_admit through the same API boundary used on the host.
# SCOPE: Synthetic files in a fresh directory; no service, local credentials or corpora.
# DEPENDS: test_release_bundle, unittest.
# LINKS: M-RC-BUNDLE; R-PUBLIC-RELEASE.identity; R-PUBLIC-RELEASE.assets.
# KEYWORDS: immutable, withdrawal, manifest, Pages, draft.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# PublicAdmission: build fixtures and exercise positive and mismatched identities.
# END_MODULE_MAP
import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from test_release_bundle import B, C, REPO, fake_bundle, fake_run, r


class PublicAdmission(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.dest = self.root / "accepted"
        files = self.root / "source"
        files.mkdir()
        _, manifest = fake_bundle(files)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for f in files.iterdir():
                z.writestr(f.name, f.read_bytes())
        self.archive = out.getvalue()
        self.run, self.jobs = fake_run()
        self.run["repository"]["id"] = self.run["head_repository"]["id"] = 22
        self.artifact = {"id": 19, "name": f"humanizer-35-1-{C}-{manifest}",
                         "expired": False, "size_in_bytes": len(self.archive),
                         "digest": "sha256:" + r.sha(self.archive),
                         "workflow_run": {"id": 35, "head_sha": C, "head_branch": "main",
                                          "repository_id": 22, "head_repository_id": 22}}
        self.release = {"id": 42, "tag_name": r.TAG, "target_commitish": C,
                        "draft": False, "prerelease": False, "immutable": True}
        self.assets = [{"name": f.name, "state": "uploaded", "size": f.stat().st_size,
                        "digest": "sha256:" + r.sha(f.read_bytes())} for f in files.iterdir()]
        self.branch = {"name": "main", "protected": True, "commit": {"sha": C}}
        self.statuses = []
        self.activity = [{"after": C, "before": B, "ref": "refs/heads/main", "activity_type": "pr_merge"}]
        self.routes = {
            "branches/main": self.branch,
            "activity?ref=refs/heads/main&per_page=100": self.activity,
            f"actions/workflows/ci.yml/runs?event=push&branch=main&head_sha={C}&per_page=100":
                {"total_count": 1, "workflow_runs": [self.run]},
            "actions/runs/35": self.run,
            "actions/runs/35/attempts/1/jobs?per_page=100": self.jobs,
            "actions/runs/35/artifacts?per_page=100": {"total_count": 1, "artifacts": [self.artifact]},
            "actions/artifacts/19": self.artifact,
            f"commits/{C}/statuses?per_page=100": self.statuses,
            "releases/latest": self.release, "releases?per_page=100": [self.release],
            "releases/42": self.release, "releases/42/assets?per_page=100": self.assets,
            "git/ref/tags/" + r.TAG: {"object": {"type": "commit", "sha": C}},
        }
        self.after = lambda: None
        self.downloads = 0

    def download(self, repo, aid, path):
        self.assertEqual((repo, str(aid)), (REPO, "19"))
        self.downloads += 1
        path.write_bytes(self.archive)
        self.after()

    def run_gate(self, phase):
        output = io.StringIO()
        env = {"GITHUB_REPOSITORY": REPO, "GITHUB_SHA": C}
        with patch.dict(os.environ, env, clear=True), patch.object(r, "download", self.download), \
                patch.object(r, "api", lambda repo, path: self.routes[path]), contextlib.redirect_stdout(output):
            proof = r.public_admit(self.dest, phase)
        self.assertEqual(json.loads(output.getvalue()), proof)
        return proof

    def test_candidate_without_archive(self):
        result = self.run_gate("candidate")
        self.assertEqual(result["admission"], "humanizer-public-v1")
        self.assertEqual(result["archive"], "not-evaluated")
        self.assertNotIn("external_receipt", result)
        self.assertNotIn("protected_run", result)
        self.assertEqual((result["run"], result["artifact"], result["commit"], result["base"]), ("35", "19", C, B))
        self.assertEqual({p.name for p in self.dest.iterdir()}, r.FILES)
        self.assertEqual(self.downloads, 1)

    def test_immutable_latest(self):
        result = self.run_gate("published")
        self.assertEqual(result["release"], "42")
        self.assertEqual(result["phase"], "published")

    def test_draft(self):
        self.release.update(draft=True, immutable=False)
        self.assertEqual(self.run_gate("draft")["release"], "42")

    def test_admission_fails_closed(self):
        cases = [(self.branch, "protected", False), (self.run, "event", "pull_request"),
                 (self.run, "run_attempt", 2), (self.jobs["jobs"][0], "conclusion", "skipped"),
                 (self.activity[0], "before", "e" * 40), (self.artifact, "name", "another release"),
                 (self.artifact["workflow_run"], "head_repository_id", 23), (self.artifact, "expired", True),
                 (self.artifact, "digest", "sha256:" + "d" * 64), (self.release, "immutable", False),
                 (self.routes["git/ref/tags/" + r.TAG]["object"], "sha", B),
                 (self.assets[-1], "digest", "sha256:" + "e" * 64)]
        for target, field, bad in cases:
            with self.subTest(field=field), patch.dict(target, {field: bad}):
                with self.assertRaises(ValueError):
                    self.run_gate("published")
                self.assertFalse(self.dest.exists())

    def test_revocation_and_races(self):
        for change in (lambda: self.statuses.append({"context": "humanizer/external-v2", "state": "failure"}),
                       lambda: self.branch["commit"].update(sha=B),
                       lambda: self.routes["releases/latest"].update(id=41)):
            with self.subTest(change=change), patch.dict(self.branch["commit"]), patch.dict(self.release):
                self.statuses.clear()
                self.after = change
                previous = self.downloads
                with self.assertRaises(ValueError):
                    self.run_gate("published")
                self.assertEqual(self.downloads, previous + 1)
                self.assertFalse(self.dest.exists())

    def test_conflicting_archive_status_is_not_missing(self):
        self.statuses.append({"context": "humanizer/isolated-archive-v2", "state": "failure"})
        with self.assertRaises(ValueError):
            self.run_gate("candidate")
        self.assertEqual(self.downloads, 0)
        self.assertFalse(self.dest.exists())
