"""Offline acceptance of protected release proof receipts (synthetic service responses)."""
import copy
import importlib.util
from pathlib import Path
import unittest

# START_MODULE_CONTRACT
# PURPOSE: exercise the actual release consumer, not merely the workflow's spelling.
# SCOPE: versioned protected receipt and identity; no archive, network or publication.
# DEPENDS: scripts/release_bundle.py; Python stdlib.
# LINKS: M-RC-BUNDLE, R-RC-DISTRIBUTION.artifacts
# END_MODULE_CONTRACT
_spec = importlib.util.spec_from_file_location(
    "v2_proof_consumer", Path(__file__).resolve().parents[1] / "scripts" / "release_bundle.py")
consumer = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(consumer)

REPO = "synthetic/project"
IDENTITY = dict(commit="1" * 40, base="2" * 40, run="341", attempt="1")
MANIFEST = "3" * 64
PROOF = "674"
ACTOR = "82"
V2_STEP = "Protected V2 admission"
STEPS = ("Verify sealed input", "Protected parity", "Protected baseline and properties",
         "Protected offline unit modules", V2_STEP)


def receipt():
    return {"state": "success", "context": "humanizer/isolated-archive-v2",
            "creator": {"id": int(ACTOR)},
            "description": "run={} manifest={} proof={}".format(IDENTITY["run"], MANIFEST, PROOF)}


def proof():
    run = dict(id=int(PROOF), run_attempt=1, path=".github/workflows/ci.yml",
               event="workflow_dispatch", head_branch="main", head_sha=IDENTITY["commit"],
               status="completed", conclusion="success", repository={"full_name": REPO},
               head_repository={"full_name": REPO},
               display_title="protected {run} {base} {manifest}".format(manifest=MANIFEST, **IDENTITY))
    job = dict(name="protected-archive", run_id=int(PROOF), status="completed", conclusion="success",
               runner_group_name="humanizer-protected", labels=["self-hosted", "humanizer-offline"],
               steps=[dict(name=name, status="completed", conclusion="success") for name in STEPS])
    return run, {"total_count": 1, "jobs": [job]}


def verify(statuses, run, jobs):
    ref = consumer.check_archive_status(statuses, ACTOR, IDENTITY["run"], MANIFEST)
    return consumer.check_protected_run(run, jobs, REPO, IDENTITY, MANIFEST, ref)


class ProtectedV2Acceptance(unittest.TestCase):
    def test_current_complete_receipt_and_attempt_match(self):
        verify([receipt()], *proof())

    def test_legacy_receipt_or_legacy_proof_cannot_count_as_v2(self):
        old = dict(receipt(), context="humanizer/isolated-archive")
        with self.assertRaises(ValueError):
            verify([old], *proof())
        run, jobs = proof()
        jobs["jobs"][0]["steps"].pop()  # original four mandatory steps succeeded
        with self.assertRaises(ValueError):
            verify([receipt()], run, jobs)

    def test_revocation_staleness_or_other_actor_block(self):
        for invalid in (dict(receipt(), state="failure"), dict(receipt(), state="pending"),
                        dict(receipt(), creator={"id": 83}), dict(receipt(), description=
                             "run={} manifest={} proof=675".format(IDENTITY["run"], MANIFEST))):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                # Older valid receipt is present for the same candidate and run.
                verify([invalid, receipt()], *proof())

    def test_green_aggregate_cannot_replace_any_missing_failed_or_duplicate_step(self):
        for name in STEPS:
            for fault in ("absent", "not_completed", "failure", "skipped", "duplicate"):
                with self.subTest(name=name, fault=fault), self.assertRaises(ValueError):
                    run, jobs = proof()
                    steps = jobs["jobs"][0]["steps"]
                    item = next(s for s in steps if s["name"] == name)
                    if fault == "absent":
                        steps.remove(item)
                    elif fault == "duplicate":
                        steps.append(copy.deepcopy(item))
                    elif fault == "not_completed":
                        item["status"] = "in_progress"
                    else:
                        item["conclusion"] = fault
                    verify([receipt()], run, jobs)

    def test_binding_covers_exact_repository_base_candidate_and_both_runs(self):
        for fault in ("other_base", "other_candidate", "other_manifest", "other_repo",
                      "same_run", "rerun", "wrong_job_attempt", "wrong_runner"):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                run, jobs = proof()
                item = receipt()
                job = jobs["jobs"][0]
                if fault == "other_base":
                    run["display_title"] = run["display_title"].replace(IDENTITY["base"], "5" * 40)
                elif fault == "other_candidate":
                    run["head_sha"] = "5" * 40
                elif fault == "other_manifest":
                    run["display_title"] = run["display_title"].replace(MANIFEST, "5" * 64)
                elif fault == "other_repo":
                    run["head_repository"] = {"full_name": "synthetic/other"}
                elif fault == "same_run":
                    item["description"] = item["description"].replace("proof=" + PROOF,
                                                                    "proof=" + IDENTITY["run"])
                    run["id"] = job["run_id"] = int(IDENTITY["run"])
                elif fault == "rerun":
                    run["run_attempt"] = 2
                elif fault == "wrong_job_attempt":
                    job["run_id"] += 1
                else:
                    job["runner_group_name"] = "Default"
                verify([item], run, jobs)


if __name__ == "__main__":
    unittest.main()
