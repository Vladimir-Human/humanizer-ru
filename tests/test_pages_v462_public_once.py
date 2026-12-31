"""Offline tests of the fixed one-off gate. No private inputs, network or writes."""
import copy
import hashlib
import io
import os
import subprocess
import tarfile
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import zipfile

P = Path(__file__).resolve().parents[1] / "scripts" / "pages_v462_public_once.py"
spec = importlib.util.spec_from_file_location("pages_once", P)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class FakeAPI:
    def __init__(self, data):
        self.data = data

    def __call__(self, route):
        return copy.deepcopy(self.data[route])


class PublicOneOffTest(unittest.TestCase):
    def setUp(self):
        self.rid = gate.PREDEPLOY_RUN + 1
        self.head = "c" * 40
        self.env = dict(GITHUB_REPOSITORY=gate.REPO, GITHUB_REF="refs/heads/main",
                        GITHUB_REF_PROTECTED="true", GITHUB_EVENT_NAME="workflow_dispatch",
                        GITHUB_RUN_ATTEMPT="1", GITHUB_RUN_ID=str(self.rid), GITHUB_SHA=self.head)
        repo = {"id": gate.REPO_ID, "owner": {"id": gate.OWNER_ID, "type": "User"}}
        owner = {"id": gate.OWNER_ID}
        row = {"id": self.rid, "path": gate.WORKFLOW, "event": "workflow_dispatch",
               "head_branch": "main", "head_sha": self.head, "run_attempt": 1,
               "repository": repo, "head_repository": repo, "actor": owner,
               "triggering_actor": owner, "workflow_id": gate.FAILED_WORKFLOW, "status": "in_progress"}
        prior = {**row, "id": gate.FAILED_RUN, "head_sha": gate.FAILED_HEAD,
                 "status": "completed", "conclusion": "failure"}
        self.prior_route = "actions/runs/" + str(gate.FAILED_RUN)
        self.prior_jobs = self.prior_route + "/attempts/1/jobs?per_page=100"
        self.status_route = "deployments/" + str(gate.FAILED_DEPLOYMENT) + "/statuses?per_page=100"
        self.pages_route = "pages/deployments/" + gate.FAILED_HEAD
        old_log = ("https://github.com/" + gate.REPO + "/actions/runs/" + str(gate.FAILED_RUN)
                   + "/job/" + str(gate.FAILED_DEPLOY_JOB))
        failed_deploy = {"id": gate.FAILED_DEPLOYMENT, "sha": gate.FAILED_HEAD,
            "environment": "github-pages", "ref": "main", "task": "deploy", "creator": owner,
            "performed_via_github_app": {"id": 15368}}
        second = {**prior, "id": gate.PREDEPLOY_RUN, "head_sha": gate.PREDEPLOY_HEAD}
        second_deploy = {**failed_deploy, "id": gate.PREDEPLOY_DEPLOYMENT, "sha": gate.PREDEPLOY_HEAD}
        self.second_route = "actions/runs/" + str(gate.PREDEPLOY_RUN)
        self.second_jobs = self.second_route + "/attempts/1/jobs?per_page=100"
        self.second_status = "deployments/" + str(gate.PREDEPLOY_DEPLOYMENT) + "/statuses?per_page=100"
        self.second_pages = "pages/deployments/" + gate.PREDEPLOY_HEAD
        second_log = ("https://github.com/" + gate.REPO + "/actions/runs/" + str(gate.PREDEPLOY_RUN)
                      + "/job/" + str(gate.PREDEPLOY_JOB))
        self.run_route = "actions/runs/" + str(self.rid)
        self.history = "actions/workflows/pages-v462-public-once.yml/runs?branch=main&event=workflow_dispatch&per_page=100"
        self.approvals = self.run_route + "/approvals"
        self.api = FakeAPI({
            self.run_route: row,
            "git/ref/heads/main": {"object": {"type": "commit", "sha": self.head}},
            "environments/github-pages": {"id": 4, "name": "github-pages",
                "protection_rules": [{"type": "required_reviewers",
                                      "prevent_self_review": False,
                                      "reviewers": [{"type": "User", "reviewer": owner}]}],
                "deployment_branch_policy": {"protected_branches": False, "custom_branch_policies": True}},
            "environments/github-pages/deployment-branch-policies":
                {"total_count": 1, "branch_policies": [{"name": "main", "type": "branch"}]},
            "pages": {"build_type": "workflow"},
            self.history: {"total_count": 3, "workflow_runs": [prior, second, row]},
            self.second_route: second,
            self.second_jobs: {"total_count": 2, "jobs": [
                {"name": "admit", "id": gate.PREDEPLOY_ADMIT_JOB, "run_id": gate.PREDEPLOY_RUN,
                 "status": "completed", "conclusion": "success", "steps": [
                    {"name": "Run actions/upload-pages-artifact@7b1f4a764d45c48632c6b24a0339c27f5614fb0b", "conclusion": "success"},
                 ]},
                {"name": "deploy", "id": gate.PREDEPLOY_JOB, "run_id": gate.PREDEPLOY_RUN,
                 "status": "completed", "conclusion": "failure", "steps": [
                    {"name": "Recheck after manual approval — ARCHIVE QUALITY NOT VERIFIED", "conclusion": "failure"},
                    {"name": "Run actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346", "conclusion": "skipped"},
                 ]},
            ]},
            "deployments?sha=" + gate.PREDEPLOY_HEAD + "&environment=github-pages&per_page=100": [second_deploy],
            "deployments/" + str(gate.PREDEPLOY_DEPLOYMENT): second_deploy,
            self.second_status: [{"id": gate.PREDEPLOY_STATUS, "state": "failure", "log_url": second_log}],
            self.second_pages: {"status": ""},
            self.prior_route: prior,
            self.prior_jobs: {"total_count": 2, "jobs": [
                {"name": "admit", "id": gate.FAILED_ADMIT_JOB, "run_id": gate.FAILED_RUN,
                 "status": "completed", "conclusion": "success"},
                {"name": "deploy", "id": gate.FAILED_DEPLOY_JOB, "run_id": gate.FAILED_RUN,
                 "status": "completed", "conclusion": "failure", "steps": [
                    {"name": "Recheck after manual approval — ARCHIVE QUALITY NOT VERIFIED", "conclusion": "success"},
                    {"name": "Run actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346", "conclusion": "failure"},
                 ]},
            ]},
            "deployments?sha=" + gate.FAILED_HEAD + "&environment=github-pages&per_page=100": [failed_deploy],
            "deployments/" + str(gate.FAILED_DEPLOYMENT): failed_deploy,
            self.status_route: [{"id": gate.FAILED_STATUS, "state": "failure", "log_url": old_log}],
            self.pages_route: {"status": "deployment_failed"},
            "deployments?environment=github-pages&per_page=100": [second_deploy, failed_deploy],
            self.approvals: [{"state": "approved", "user": owner,
                              "environments": [{"id": 4, "name": "github-pages"}]}],
        })

    def test_owner_context_and_actual_approval(self):
        self.assertEqual(gate.runtime_context(self.api, self.env), self.rid)
        gate.approved_environment(self.api, self.rid)

    def test_wrong_branch_unprotected_or_rerun(self):
        for key, value in (("GITHUB_REF", "refs/heads/feature"),
                           ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_REF_PROTECTED", "false")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.runtime_context(self.api, {**self.env, key: value})

    def test_wrong_owner_stale_main_and_missing_reviewer(self):
        for route, new in (
            (self.run_route, {**self.api.data[self.run_route], "actor": {"id": 99}}),
            ("git/ref/heads/main", {"object": {"type": "commit", "sha": "d" * 40}}),
            ("environments/github-pages", {**self.api.data["environments/github-pages"],
                                           "protection_rules": []}),
            ("environments/github-pages/deployment-branch-policies",
             {"total_count": 1, "branch_policies": [{"name": "*", "type": "branch"}]}),
            ("pages", {"build_type": "legacy"}),
        ):
            with self.subTest(route=route), patch.dict(self.api.data, {route: new}):
                with self.assertRaises(ValueError):
                    gate.runtime_context(self.api, self.env)

    def test_real_owner_approval_required(self):
        approved = self.api.data[self.approvals][0]
        for wrong in ([], [{**approved, "state": "rejected"}],
                      [{**approved, "user": {"id": 12}}],
                      [{**approved, "environments": [{"id": 9, "name": "github-pages"}]}]):
            with self.subTest(wrong=wrong), patch.dict(self.api.data, {self.approvals: wrong}):
                with self.assertRaises(ValueError):
                    gate.approved_environment(self.api, self.rid)

    def test_no_repeat_after_success_or_uncertain_deploy(self):
        prior = self.api.data[self.prior_route]
        current = self.api.data[self.run_route]
        second = self.api.data[self.second_route]
        self.assertEqual(gate.runtime_context(self.api, self.env), self.rid)
        for k, new in (
            (self.history, {"total_count": 4, "workflow_runs": [prior, second, current, {**current, "id": self.rid + 1}]}),
            (self.history, {"total_count": 1, "workflow_runs": [current]}),
            (self.prior_route, {**prior, "head_sha": "e" * 40}),
            (self.prior_route, {**prior, "conclusion": "success"}),
            (self.pages_route, {"status": "deployment_succeeded"}),
            (self.pages_route, {"status": "deployment_in_progress"}),
            (self.status_route, [{**self.api.data[self.status_route][0], "state": "success"}]),
            (self.status_route, [{**self.api.data[self.status_route][0], "id": 1}]),
        ):
            with self.subTest(route=k), patch.dict(self.api.data, {k: new}), self.assertRaises(ValueError):
                gate.runtime_context(self.api, self.env)

    def test_full_newest_first_page_with_exact_anchor(self):
        key = "deployments?environment=github-pages&per_page=100"
        second, prior = self.api.data[key]
        self.api.data[key] = [second, prior] + [{"id": prior["id"] - i} for i in range(1, 99)]
        self.assertEqual(gate.runtime_context(self.api, self.env), self.rid)
        self.api.data[key].reverse()
        with self.assertRaises(ValueError):
            gate.runtime_context(self.api, self.env)

    def test_current_pending_deployment_not_confused_with_intervening(self):
        key = "deployments?environment=github-pages&per_page=100"
        second, prior = self.api.data[key]
        pending = {**second, "id": gate.PREDEPLOY_DEPLOYMENT + 1, "sha": self.head}
        self.api.data[key] = [pending, second, prior]
        self.api.data["actions/runs/" + str(self.rid) + "/attempts/1/jobs?per_page=100"] = {
            "total_count": 2, "jobs": [
                {"name": "admit", "run_id": self.rid, "id": 499, "status": "completed"},
                {"name": "deploy", "run_id": self.rid, "id": 500, "status": "in_progress"},
            ]}
        status_key = "deployments/" + str(pending["id"]) + "/statuses?per_page=100"
        self.api.data[status_key] = [{"state": "in_progress", "log_url": (
            "https://github.com/" + gate.REPO + "/actions/runs/" + str(self.rid) + "/job/500")}]
        self.assertEqual(gate.runtime_context(self.api, self.env), self.rid)
        for wrong in ("success", "failure"):
            with patch.dict(self.api.data, {status_key: [{**self.api.data[status_key][0], "state": wrong}]}):
                with self.assertRaises(ValueError):
                    gate.runtime_context(self.api, self.env)
        pending["sha"] = "e" * 40
        with self.assertRaises(ValueError):
            gate.runtime_context(self.api, self.env)

    def test_volatile_old_pages_status_only_with_durable_failure(self):
        # Red reproduction: the previously nonempty Pages endpoint goes blank
        # after the second environment deployment. Durable failure remains real.
        self.api.data[self.pages_route] = {"status": ""}
        self.assertEqual(gate.runtime_context(self.api, self.env), self.rid)
        with patch.dict(self.api.data, {self.status_route:
                                        [{**self.api.data[self.status_route][0], "state": "success"}]}):
            with self.assertRaises(ValueError):
                gate.runtime_context(self.api, self.env)
        for bad in ("deployment_succeeded", "deployment_in_progress", None):
            with patch.dict(self.api.data, {self.pages_route: {"status": bad}}):
                with self.assertRaises(ValueError):
                    gate.runtime_context(self.api, self.env)

    def test_second_must_have_skipped_actual_deploy(self):
        jobs = self.api.data[self.second_jobs]["jobs"]
        self.assertEqual(gate.runtime_context(self.api, self.env), self.rid)
        for value in ("success", "failure"):
            altered = copy.deepcopy(jobs)
            altered[1]["steps"][1]["conclusion"] = value
            with patch.dict(self.api.data, {self.second_jobs: {"total_count": 2, "jobs": altered}}):
                with self.assertRaises(ValueError):
                    gate.runtime_context(self.api, self.env)
        for route, value in (
            (self.second_pages, {"status": "deployment_failed"}),
            (self.second_status, [{**self.api.data[self.second_status][0], "id": 1}]),
            (self.second_route, {**self.api.data[self.second_route], "conclusion": "success"}),
        ):
            with patch.dict(self.api.data, {route: value}):
                with self.assertRaises(ValueError):
                    gate.runtime_context(self.api, self.env)

    def test_two_known_environment_records_must_be_contiguous(self):
        key = "deployments?environment=github-pages&per_page=100"
        second, prior = self.api.data[key]
        self.api.data[key] = [second, {"id": prior["id"]+1}, prior]
        with self.assertRaises(ValueError):
            gate.runtime_context(self.api, self.env)

    def test_failure_diagnostics_never_emit_dynamic_exception(self):
        with patch.object(gate.sys, "flags", SimpleNamespace(isolated=1)):
            with patch.object(gate, "runtime_context", side_effect=RuntimeError("not a public label")):
                with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                    self.assertEqual(gate.main(["admit"]), 2)
                    self.assertIn("runtime-context", stderr.getvalue())
                    self.assertNotIn("not a public label", stderr.getvalue())
            with patch.object(gate, "runtime_context", side_effect=gate.GateError("workflow context")):
                with patch("sys.stderr", new_callable=io.StringIO) as stderr:
                    self.assertEqual(gate.main(["admit"]), 2)
                    self.assertIn("workflow context", stderr.getvalue())

    def public_fixture(self):
        repo = self.api.data[self.run_route]["repository"]
        meta = {"id": int(gate.ARTIFACT), "expired": False,
                "name": "humanizer-462-" + gate.RUN + "-1-" + gate.COMMIT,
                "digest": "sha256:" + gate.ARCHIVE, "size_in_bytes": 11,
                "workflow_run": {"id": int(gate.RUN), "repository_id": gate.REPO_ID,
                                 "head_repository_id": gate.REPO_ID,
                                 "head_sha": gate.COMMIT, "head_branch": "main"}}
        target = {"id": int(gate.RELEASE), "tag_name": "v4.6.2",
                  "draft": False, "prerelease": False, "published_at": "2026-12-27T19:50:41Z"}
        actual = {"id": int(gate.RUN), "repository": repo, "head_repository": repo,
                  "event": "push", "run_attempt": 1, "conclusion": "success"}
        def check_run(r, j, name, ident):
            gate.need(r == actual and j == {"fixture": True}, "stock CI fixture")
            self.assertEqual(name, gate.REPO)
            self.assertEqual(ident, (gate.COMMIT, gate.RUN, "1", gate.BASE))
        stock = SimpleNamespace(ident=lambda *x: x, check_run=check_run, LIMIT=128 << 20,
                                tag_target=lambda api: api("tag")["sha"],
                                sha=lambda b: hashlib.sha256(b).hexdigest())
        data = {
            "actions/runs/" + gate.RUN: actual,
            "actions/runs/" + gate.RUN + "/attempts/1/jobs?per_page=100": {"fixture": True},
            "actions/artifacts/" + gate.ARTIFACT: meta,
            "activity?ref=refs/heads/main&per_page=100": [{"id": gate.ACTIVITY,
                 "after": gate.COMMIT, "before": gate.BASE, "ref": "refs/heads/main", "activity_type": "pr_merge"}],
            "tag": {"sha": gate.COMMIT},
            "releases/latest": target,
            "releases?per_page=100": [target],
            "commits/" + gate.COMMIT + "/statuses?per_page=100": [],
        }
        return FakeAPI(data), stock

    def test_fixed_public_metadata_and_negative_routes(self):
        api, stock = self.public_fixture()
        gate.verify_metadata(api, stock)
        for k, new in (
            ("releases/latest", {"id": 9}),
            ("releases?per_page=100", api.data["releases?per_page=100"] + [
                {"id": 10, "draft": False, "prerelease": False, "published_at": "2027-01-01T00:00:00Z"}]),
            ("tag", {"sha": "e" * 40}),
            ("commits/" + gate.COMMIT + "/statuses?per_page=100",
             [{"context": "humanizer/external-v2", "state": "failure"}]),
            ("actions/runs/" + gate.RUN + "/attempts/1/jobs?per_page=100", {"fixture": False}),
        ):
            with self.subTest(route=k), patch.dict(api.data, {k: new}), self.assertRaises(ValueError):
                gate.verify_metadata(api, stock)

    def test_bad_archive_never_emits(self):
        api, stock = self.public_fixture()
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # Exact fixture size but wrong bytes; reader must not open it.
            archive = tmp / "fake.zip"
            archive.write_bytes(b"x" * 11)
            output = tmp / "out"
            with self.assertRaises(ValueError):
                gate.verify_release_inputs(api, stock, archive, output)
            self.assertFalse(output.exists())


class TransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The retired release keeps its original verifier, not the next release’s code.
        supplied = os.environ.get("HUMANIZER_PAGES_STOCK")
        if supplied:
            p = Path(supplied)
        else:
            frozen = tempfile.TemporaryDirectory()
            cls.addClassCleanup(frozen.cleanup)
            p = Path(frozen.name) / "release_bundle.py"
            p.write_bytes(subprocess.check_output([
                "git", "cat-file", "blob", gate.COMMIT + ":scripts/release_bundle.py",
            ], cwd=P.parent))
        if hashlib.sha256(p.read_bytes()).hexdigest() != gate.STOCK_SHA:
            raise AssertionError("wrong stock verifier")
        spec = importlib.util.spec_from_file_location("pages_stock", p)
        cls.stock = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.stock)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.original = self.root / "artifact.tar"
        self.files = {"check/p%d.txt" % i: ("file-%d" % i).encode() for i in range(15)}
        self.files["index.html"] = b"index"
        with tarfile.open(self.original, "w", format=tarfile.USTAR_FORMAT) as t:
            for name, raw in self.files.items():
                self._file(t, name, raw)
        digest = self.stock.sha(self.original.read_bytes())
        self.pin = patch.object(gate, "PAGES_TAR", digest)
        self.pin.start()
        self.addCleanup(self.pin.stop)

    @staticmethod
    def _file(t, name, raw):
        m = tarfile.TarInfo(name)
        m.size = len(raw)
        t.addfile(m, io.BytesIO(raw))

    def transport(self, *, wrong=None, extra=None, duplicate=False, link=False,
                  bare_name=False, missing=False):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as t:
            for d in (".", "./check") + (("./unwanted",) if extra == "directory" else ()):
                m = tarfile.TarInfo(d)
                m.type = tarfile.DIRTYPE
                t.addfile(m)
            for i, (name, raw) in enumerate(self.files.items()):
                if missing and i == 0:
                    continue
                path = ("" if bare_name and i == 0 else "./") + name
                if link and i == 0:
                    m = tarfile.TarInfo(path)
                    m.type = tarfile.SYMTYPE
                    m.linkname = "index.html"
                    t.addfile(m)
                else:
                    self._file(t, path, b"changed" if wrong and i == 0 else raw)
                if duplicate and i == 0:
                    self._file(t, path, raw)
            if extra == "file":
                self._file(t, "./extra", b"surprise")
            if extra == "traversal":
                self._file(t, "./../escape", b"surprise")
        return stream.getvalue()

    def test_safe_extract_and_exact_normalized_contents(self):
        dest = self.root / "site"
        expected = gate.extract_web_tree(self.stock, self.original, dest)
        self.assertEqual(len(expected), 16)
        self.assertEqual(self.stock.tree_records(dest), expected)
        self.assertEqual(gate.verify_transport_tar(self.stock, self.transport(), self.original), expected)
        with self.assertRaises(ValueError):
            gate.extract_web_tree(self.stock, self.original, dest)

    def test_transport_red_cases_including_hidden_trailing_tar(self):
        good = self.transport()
        cases = [self.transport(wrong=True), self.transport(missing=True),
                 self.transport(duplicate=True), self.transport(extra="directory"),
                 self.transport(extra="file"), self.transport(extra="traversal"),
                 self.transport(link=True), self.transport(bare_name=True),
                 good + good, good + b"X"]
        for i, raw in enumerate(cases):
            with self.subTest(i=i), self.assertRaises(ValueError):
                gate.verify_transport_tar(self.stock, raw, self.original)

    def test_uploaded_artifact_requires_default_compressed_transport(self):
        rid, head = 5, "c" * 40
        n = "pages-v462-public-only-5-1"
        for method in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED):
            target = self.root / str(method)
            target.mkdir()
            payload = io.BytesIO()
            with zipfile.ZipFile(payload, "w", compression=method) as z:
                z.writestr("artifact.tar", self.transport())
            raw = payload.getvalue()
            meta = {"id": 222, "name": n, "expired": False,
                    "workflow_run": {"id": rid, "repository_id": gate.REPO_ID,
                        "head_repository_id": gate.REPO_ID, "head_branch": "main", "head_sha": head},
                    "digest": "sha256:" + self.stock.sha(raw), "size_in_bytes": len(raw)}
            api = FakeAPI({"actions/runs/5/artifacts?per_page=100": {"total_count": 1, "artifacts": [meta]},
                           "actions/artifacts/222": meta})
            with patch.object(gate, "download", lambda aid, dst: dst.write_bytes(raw)):
                if method == zipfile.ZIP_DEFLATED:
                    gate.uploaded_tar(api, self.stock, rid, head, target, self.original)
                else:
                    with self.assertRaises(ValueError):
                        gate.uploaded_tar(api, self.stock, rid, head, target, self.original)


if __name__ == "__main__":
    unittest.main()
