"""Owner-authorized single-version PUBLIC-ONLY Pages publication.

ARCHIVE QUALITY NOT VERIFIED. No archive status, release admission or future
exception. The existing release and Pages gates are unchanged.

START_MODULE_CONTRACT: M-PAGES-462-PUBLIC / R-PAGES-462-PUBLIC.fixed
PURPOSE: one exact public Pages artifact, explicit absent archive evidence.
SCOPE: v4.6.2 only; owner approval remains mandatory; no release admission/status.
DEPENDS: byte-pinned M-RC-BUNDLE public functions and read-only GitHub API.
END_MODULE_CONTRACT
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

REPO = "Vladimir-Human/humanizer-ru"
REPO_ID = 1139128402
OWNER_ID = 39053957
WORKFLOW = ".github/workflows/pages-v462-public-once.yml"
COMMIT = "7b6b83b458a92219bee6d079e3c0141530836429"
BASE = "867d595dadcac0d1c6203e7eeb5f28937457bda4"
RUN = "52155860045"
ARTIFACT = "17994896287"
RELEASE = "499937780"
MANIFEST = "aa4f8187dd32ae6020b315e1c441d53aa27a4a4a382ea11ac484781970896db0"
ARCHIVE = "b0e0de3f10dd60a98a7622b0b0cdbdc180ddf93564c8542b27688a4b5e1f812a"
PAGES_TAR = "afd28d6500d181a016a07ed9b4564d4434d7de107008ce3425ca506258eea229"
STOCK_SHA = "e559eabb19fdf67fec52ca1daa642897957a10850e7dfe5cd5f53b1372baaba4"
ACTIVITY = 56999598926
NOTICE = "ARCHIVE QUALITY NOT VERIFIED — Pages v4.6.2 only (public evidence)."


def need(condition, label):
    if not condition:
        raise ValueError(label)


def read_api(route):
    data = subprocess.check_output(
        ["gh", "api", "repos/" + REPO + "/" + route], timeout=60)
    return json.loads(data)


def download(artifact, dest):
    need(type(artifact) is int and artifact > 0, "artifact id")
    with dest.open("xb") as out:
        subprocess.run(["gh", "api", "repos/" + REPO + "/actions/artifacts/"
                        + str(artifact) + "/zip"], stdout=out, check=True, timeout=180)


def stock_module():
    # Byte-pin the stock PUBLIC reader; never execute anything from an archive.
    p = Path(__file__).resolve().with_name("release_bundle.py")
    need(p.is_file() and not p.is_symlink() and hashlib.sha256(p.read_bytes()).hexdigest()
         == STOCK_SHA, "stock public verifier differs")
    spec = importlib.util.spec_from_file_location("pinned_release_bundle", p)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    need(module.VERSION == "4.6.2", "stock version")
    return module


def verify_metadata(api, stock):
    identity = stock.ident(COMMIT, RUN, "1", BASE)
    run = api("actions/runs/" + RUN)
    jobs = api("actions/runs/" + RUN + "/attempts/1/jobs?per_page=100")
    stock.check_run(run, jobs, REPO, identity)
    need(run["repository"]["id"] == run["head_repository"]["id"] == REPO_ID
         and run["repository"]["owner"]["id"] == OWNER_ID
         and run["repository"]["owner"]["type"] == "User", "public repository identity")
    meta = api("actions/artifacts/" + ARTIFACT)
    wr = meta["workflow_run"]
    need(meta["id"] == int(ARTIFACT) and meta["expired"] is False
         and meta["name"] == "humanizer-462-" + RUN + "-1-" + COMMIT
         and meta["digest"] == "sha256:" + ARCHIVE
         and type(meta["size_in_bytes"]) is int and 0 < meta["size_in_bytes"] <= stock.LIMIT
         and wr["id"] == int(RUN)
         and wr["repository_id"] == wr["head_repository_id"] == REPO_ID
         and wr["head_sha"] == COMMIT and wr["head_branch"] == "main", "CI artifact identity")
    activity = [r for r in api("activity?ref=refs/heads/main&per_page=100")
                if r.get("after") == COMMIT and r.get("ref") == "refs/heads/main"]
    need(len(activity) == 1 and activity[0]["id"] == ACTIVITY
         and activity[0]["activity_type"] == "pr_merge"
         and activity[0]["before"] == BASE, "official event base")
    need(stock.tag_target(api) == COMMIT, "release tag moved")
    need(api("releases/latest")["id"] == int(RELEASE), "newer release exists")
    releases = api("releases?per_page=100")
    target = [x for x in releases if x["id"] == int(RELEASE)]
    need(isinstance(releases, list) and len(releases) < 100 and len(target) == 1
         and target[0]["tag_name"] == "v4.6.2"
         and target[0]["published_at"] == "2026-12-27T19:50:41Z"
         and not target[0]["draft"] and not target[0]["prerelease"]
         and all(x["draft"] or (isinstance(x["published_at"], str)
                 and x["published_at"] <= target[0]["published_at"]) for x in releases),
         "later published release or incomplete list")
    # This authorization is for an UNCONFIRMED archive, not a rejected or revoked
    # archive or other newly attested state. In that event stop and use the
    # ordinary investigation/admission path. This GET never writes a status.
    statuses = api("commits/" + COMMIT + "/statuses?per_page=100")
    need(isinstance(statuses, list) and len(statuses) < 100
         and not any(str(s.get("context")).casefold() in
                     {"humanizer/external-v2", "humanizer/isolated-archive-v2"}
                     for s in statuses), "closed status now exists")
    return identity, meta


def verify_release_inputs(api, stock, archive, output):
    """Validate exact ZIP and all eight public assets; emit only artifact.tar."""
    identity, meta = verify_metadata(api, stock)
    need(not output.exists() and not output.is_symlink(), "fresh output required")
    need(archive.is_file() and not archive.is_symlink()
         and archive.stat().st_size == meta["size_in_bytes"]
         and stock.sha(archive.read_bytes()) == ARCHIVE, "exact Actions ZIP")
    with tempfile.TemporaryDirectory() as td:
        staged = Path(td)
        with zipfile.ZipFile(archive) as z:
            listed = z.namelist()
            need(len(listed) == len(stock.FILES) and set(listed) == stock.FILES
                 and sum(i.file_size for i in z.infolist()) <= stock.LIMIT, "exact CI file set")
            for name, size, reader in stock.zip_entries(z):
                need(0 <= size <= stock.LIMIT, "ZIP member limit")
                raw = reader()
                need(len(raw) == size, "ZIP member size")
                with (staged / name).open("xb") as f:
                    f.write(raw)
        # Stock verify validates canonical manifest, all nested member hashes and
        # bounds, rejects unsafe paths, duplicate names, links and special files.
        stock.verify(staged, identity, MANIFEST)
        rel = api("releases/" + RELEASE)
        assets = api("releases/" + RELEASE + "/assets?per_page=100")
        stock.check_release(rel, RELEASE, "published", staged, assets, commit=COMMIT)
        need(stock.sha((staged / "artifact.tar").read_bytes()) == PAGES_TAR, "exact Pages tar")
        need(verify_metadata(api, stock) == (identity, meta), "public metadata changed")
        need(not output.exists() and not output.is_symlink(), "output appeared")
        output.mkdir()
        with (output / "artifact.tar").open("xb") as f:
            f.write((staged / "artifact.tar").read_bytes())
    need({p.name for p in output.iterdir()} == {"artifact.tar"}
         and stock.sha((output / "artifact.tar").read_bytes()) == PAGES_TAR, "upload bytes")


def runtime_context(api, env):
    """Require the owner-triggered, current protected main, first-attempt run."""
    need(env.get("GITHUB_REPOSITORY") == REPO and env.get("GITHUB_REF") == "refs/heads/main"
         and env.get("GITHUB_REF_PROTECTED") == "true"
         and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
         and env.get("GITHUB_RUN_ATTEMPT") == "1"
         and re.fullmatch(r"[1-9][0-9]*", env.get("GITHUB_RUN_ID", ""))
         and re.fullmatch(r"[0-9a-f]{40}", env.get("GITHUB_SHA", "")), "workflow context")
    rid = int(env["GITHUB_RUN_ID"])
    row = api("actions/runs/" + str(rid))
    need(row["id"] == rid and row["path"] == WORKFLOW and row["event"] == "workflow_dispatch"
         and row["head_branch"] == "main" and row["head_sha"] == env["GITHUB_SHA"]
         and row["run_attempt"] == 1 and row["status"] == "in_progress"
         and row["repository"]["id"] == row["head_repository"]["id"] == REPO_ID
         and row["repository"]["owner"]["id"] == OWNER_ID
         and row["actor"]["id"] == row["triggering_actor"]["id"] == OWNER_ID,
         "owner dispatch identity")
    ref = api("git/ref/heads/main")["object"]
    need(ref["type"] == "commit" and ref["sha"] == row["head_sha"], "main has advanced")
    # Fail closed on a missing/manual-review-free environment. GET is read-only.
    environment = api("environments/github-pages")
    rules = environment["protection_rules"]
    reviews = [r for r in rules if r["type"] == "required_reviewers"]
    need(environment["name"] == "github-pages" and len(reviews) == 1
         and reviews[0]["prevent_self_review"] is False
         and len(reviews[0]["reviewers"]) == 1
         and reviews[0]["reviewers"][0]["type"] == "User"
         and reviews[0]["reviewers"][0]["reviewer"]["id"] == OWNER_ID,
         "manual owner reviewer no longer configured")
    policy = environment["deployment_branch_policy"]
    branches = api("environments/github-pages/deployment-branch-policies")
    need(policy["protected_branches"] is False and policy["custom_branch_policies"] is True
         and branches["total_count"] == len(branches["branch_policies"]) == 1
         and branches["branch_policies"][0]["name"] == "main"
         and branches["branch_policies"][0]["type"] == "branch"
         and api("pages")["build_type"] == "workflow", "Pages/branch policy changed")
    # One successful publication only. Never retry a previous uncertain deploy.
    history = api("actions/workflows/pages-v462-public-once.yml/runs?branch=main&event=workflow_dispatch&per_page=100")
    rows = history["workflow_runs"]
    need(history["total_count"] == len(rows)
         and len({x["id"] for x in rows}) == len(rows)
         and sum(x["id"] == rid for x in rows) == 1, "incomplete dispatch history")
    for old in rows:
        need(type(old["id"]) is int and old["workflow_id"] == row["workflow_id"], "dispatch history identity")
        if old["id"] >= rid:
            continue
        need(old["run_attempt"] == 1 and old["status"] == "completed"
             and old["conclusion"] == "failure", "prior dispatch outcome unsafe")
        old_jobs = api("actions/runs/" + str(old["id"]) + "/attempts/1/jobs?per_page=100")
        j = old_jobs["jobs"]
        need(old_jobs["total_count"] == len(j) == 2
             and {x["name"] for x in j} == {"admit", "deploy"}
             and all(x["run_id"] == old["id"] and x["status"] == "completed" for x in j)
             and {x["name"]: x["conclusion"] for x in j}
             == {"admit": "failure", "deploy": "skipped"}, "prior deployment not ruled out")
    return rid


def approved_environment(api, rid):
    """Require actual authenticated owner approval, not just configured reviewers."""
    environment = api("environments/github-pages")
    eid = environment["id"]
    history = api("actions/runs/" + str(rid) + "/approvals")
    need(isinstance(history, list) and len(history) < 100, "approval history")
    matching = [r for r in history if any(e["id"] == eid and e["name"] == "github-pages"
                                         for e in r["environments"])]
    need(len(matching) == 1 and matching[0]["state"] == "approved"
         and matching[0]["user"]["id"] == OWNER_ID, "actual owner approval missing")


def uploaded_tar(api, stock, rid, head, temp):
    """After manual environment approval, verify immutable one-file upload."""
    name = "pages-v462-public-only-" + str(rid) + "-1"
    rows = api("actions/runs/" + str(rid) + "/artifacts?per_page=100")
    need(rows["total_count"] == len(rows["artifacts"]) == 1, "sole deployment artifact")
    row = rows["artifacts"][0]
    need(type(row["id"]) is int and row["id"] > 0 and row["name"] == name, "deployment artifact")
    meta = api("actions/artifacts/" + str(row["id"]))
    need(meta["id"] == row["id"] and meta["name"] == name and meta["expired"] is False
         and meta["workflow_run"]["id"] == rid
         and meta["workflow_run"]["repository_id"] == REPO_ID
         and meta["workflow_run"]["head_repository_id"] == REPO_ID
         and meta["workflow_run"]["head_branch"] == "main"
         and meta["workflow_run"]["head_sha"] == head
         and meta["digest"] == row["digest"]
         and re.fullmatch(r"sha256:[a-f0-9]{64}", meta["digest"])
         and 0 < meta["size_in_bytes"] <= stock.LIMIT, "uploaded artifact identity")
    zpath = temp / "uploaded.zip"
    download(meta["id"], zpath)
    need(zpath.stat().st_size == meta["size_in_bytes"]
         and "sha256:" + stock.sha(zpath.read_bytes()) == meta["digest"], "upload ZIP integrity")
    with zipfile.ZipFile(zpath) as z:
        need(z.namelist() == ["artifact.tar"], "upload contains unexpected entries")
        [(label, size, reader)] = list(stock.zip_entries(z))
        need(label == "artifact.tar" and 0 < size <= stock.LIMIT, "uploaded member")
        raw = reader()
        need(len(raw) == size and stock.sha(raw) == PAGES_TAR, "upload differs from pinned tar")


def main(argv):
    try:
        need(sys.flags.isolated and len(argv) == 1 and argv[0] in ("admit", "recheck"), "fixed entry point")
        rid = runtime_context(read_api, os.environ)
        stock = stock_module()
        _, meta = verify_metadata(read_api, stock)
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            archive = t / "ci.zip"
            download(int(ARTIFACT), archive)
            need(archive.stat().st_size == meta["size_in_bytes"], "download size")
            dest = (Path(os.environ["RUNNER_TEMP"]) / "v462-pages-verified"
                    if argv[0] == "admit" else t / "rechecked")
            verify_release_inputs(read_api, stock, archive, dest)
            if argv[0] == "recheck":
                approved_environment(read_api, rid)
                uploaded_tar(read_api, stock, rid, os.environ["GITHUB_SHA"], t)
            need(runtime_context(read_api, os.environ) == rid, "workflow changed")
            if argv[0] == "recheck":
                approved_environment(read_api, rid)
                verify_metadata(read_api, stock)
        line = NOTICE + " Verified immutable public CI and all eight release assets."
        print(line)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf8") as f:
            f.write("## " + NOTICE + "\n\n" + line + " No protected review is asserted.\n")
        return 0
    except (Exception, SystemExit):
        print("Public-only Pages gate failed closed; no archive quality claim.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

