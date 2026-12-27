"""Offline tests of the fixed one-off gate. No private inputs, network or writes."""
import copy
import hashlib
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
        self.rid = 101
        self.head = "c" * 40
        self.env = dict(GITHUB_REPOSITORY=gate.REPO, GITHUB_REF="refs/heads/main",
                        GITHUB_REF_PROTECTED="true", GITHUB_EVENT_NAME="workflow_dispatch",
                        GITHUB_RUN_ATTEMPT="1", GITHUB_RUN_ID=str(self.rid), GITHUB_SHA=self.head)
        repo = {"id": gate.REPO_ID, "owner": {"id": gate.OWNER_ID, "type": "User"}}
        owner = {"id": gate.OWNER_ID}
        row = {"id": self.rid, "path": gate.WORKFLOW, "event": "workflow_dispatch",
               "head_branch": "main", "head_sha": self.head, "run_attempt": 1,
               "repository": repo, "head_repository": repo, "actor": owner,
               "triggering_actor": owner, "workflow_id": 77, "status": "in_progress"}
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
            self.history: {"total_count": 1, "workflow_runs": [row]},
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
        current = self.api.data[self.run_route]
        prior = {**current, "id": 100, "status": "completed", "conclusion": "success"}
        self.api.data[self.history] = {"total_count": 2, "workflow_runs": [prior, current]}
        with self.assertRaises(ValueError):
            gate.runtime_context(self.api, self.env)
        prior["conclusion"] = "failure"
        jroute = "actions/runs/100/attempts/1/jobs?per_page=100"
        jobs = [{"name": "admit", "run_id": 100, "status": "completed", "conclusion": "failure"},
                {"name": "deploy", "run_id": 100, "status": "completed", "conclusion": "skipped"}]
        self.api.data[jroute] = {"total_count": len(jobs), "jobs": jobs}
        self.assertEqual(gate.runtime_context(self.api, self.env), self.rid)
        jobs[1]["conclusion"] = "cancelled"
        with self.assertRaises(ValueError):
            gate.runtime_context(self.api, self.env)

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


if __name__ == "__main__":
    unittest.main()

