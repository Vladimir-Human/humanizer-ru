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
import io
import tarfile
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
FAILED_RUN = 52183241964
FAILED_HEAD = "4f43d2884b316f8a470c07ffb08b04c7e9139600"
FAILED_WORKFLOW = 470851024
FAILED_ADMIT_JOB = 161365422939
FAILED_DEPLOY_JOB = 161365553337
FAILED_DEPLOYMENT = 8889866110
FAILED_STATUS = 25970593851
# Before the second dispatch the Pages API explicitly returned deployment_failed
# for FAILED_HEAD. It is a volatile status endpoint and can then return blank
# after another environment deployment. The exact durable GitHub records remain.
PREDEPLOY_RUN = 52184394743
PREDEPLOY_HEAD = "694f3d23eaf2d69cec25287fc74198a884f44107"
PREDEPLOY_ADMIT_JOB = 161369156552
PREDEPLOY_JOB = 161369342105
PREDEPLOY_DEPLOYMENT = 8890003733
PREDEPLOY_STATUS = 25971041607
UPLOAD_PAGES_ACTION = "7b1f4a764d45c48632c6b24a0339c27f5614fb0b"
NOTICE = "ARCHIVE QUALITY NOT VERIFIED — Pages v4.6.2 only (public evidence)."


class GateError(ValueError):
    """A source-controlled public diagnostic, not an arbitrary API exception."""


def need(condition, label):
    if not condition:
        raise GateError(label)


def read_api(route):
    data = subprocess.check_output(
        ["gh", "api", "repos/" + REPO + "/" + route], stderr=subprocess.DEVNULL, timeout=60)
    return json.loads(data)


def download(artifact, dest):
    need(type(artifact) is int and artifact > 0, "artifact id")
    with dest.open("xb") as out:
        subprocess.run(["gh", "api", "repos/" + REPO + "/actions/artifacts/"
                        + str(artifact) + "/zip"], stdout=out, stderr=subprocess.DEVNULL, check=True, timeout=180)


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
    # Exactly the two documented failures, then one fresh final attempt only.
    need(rid not in {FAILED_RUN, PREDEPLOY_RUN}
         and row["head_sha"] not in {FAILED_HEAD, PREDEPLOY_HEAD}
         and row["workflow_id"] == FAILED_WORKFLOW, "fresh final recovery revision required")
    history = api("actions/workflows/pages-v462-public-once.yml/runs?branch=main&event=workflow_dispatch&per_page=100")
    rows = history["workflow_runs"]
    need(history["total_count"] == len(rows) == 3
         and {x["id"] for x in rows} == {FAILED_RUN, PREDEPLOY_RUN, rid}
         and all(x["workflow_id"] == FAILED_WORKFLOW for x in rows), "unexpected dispatch history")
    for old_run, old_head in ((FAILED_RUN, FAILED_HEAD), (PREDEPLOY_RUN, PREDEPLOY_HEAD)):
        prior = next(x for x in rows if x["id"] == old_run)
        need(prior["head_sha"] == old_head and prior["status"] == "completed"
             and prior["run_attempt"] == 1 and prior["conclusion"] == "failure",
             "recorded prior dispatch changed")
    verify_prior_failure(api)
    verify_predeploy_failure(api)
    no_intervening_deployment(api, rid, row["head_sha"])
    return rid


def verify_prior_failure(api):
    """The sole retry exception: an exact failed attempt proven terminal by both APIs."""
    prior = api("actions/runs/" + str(FAILED_RUN))
    need(prior["id"] == FAILED_RUN and prior["workflow_id"] == FAILED_WORKFLOW
         and prior["path"] == WORKFLOW and prior["head_sha"] == FAILED_HEAD
         and prior["head_branch"] == "main" and prior["event"] == "workflow_dispatch"
         and prior["repository"]["id"] == prior["head_repository"]["id"] == REPO_ID
         and prior["actor"]["id"] == prior["triggering_actor"]["id"] == OWNER_ID
         and prior["status"] == "completed" and prior["run_attempt"] == 1
         and prior["conclusion"] == "failure", "wrong failed run")
    jobs = api("actions/runs/" + str(FAILED_RUN) + "/attempts/1/jobs?per_page=100")
    rows = jobs["jobs"]
    need(jobs["total_count"] == len(rows) == 2
         and {j["name"] for j in rows} == {"admit", "deploy"}
         and all(j["run_id"] == FAILED_RUN and j["status"] == "completed" for j in rows),
         "wrong failed jobs")
    admit = next(j for j in rows if j["name"] == "admit")
    deploy = next(j for j in rows if j["name"] == "deploy")
    need(admit["id"] == FAILED_ADMIT_JOB and admit["conclusion"] == "success"
         and deploy["id"] == FAILED_DEPLOY_JOB and deploy["conclusion"] == "failure",
         "failed job identity")
    checks = {s["name"]: s["conclusion"] for s in deploy["steps"]}
    need(checks.get("Recheck after manual approval — ARCHIVE QUALITY NOT VERIFIED") == "success"
         and checks.get("Run actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346") == "failure",
         "failure not in Pages deployment")
    deployments = api("deployments?sha=" + FAILED_HEAD + "&environment=github-pages&per_page=100")
    need(isinstance(deployments, list) and len(deployments) == 1
         and deployments[0]["id"] == FAILED_DEPLOYMENT, "ambiguous earlier deployment")
    d = api("deployments/" + str(FAILED_DEPLOYMENT))
    need(d["id"] == FAILED_DEPLOYMENT and d["sha"] == FAILED_HEAD and d["ref"] == "main"
         and d["task"] == "deploy" and d["environment"] == "github-pages"
         and d["creator"]["id"] == OWNER_ID
         and d["performed_via_github_app"]["id"] == 15368, "wrong earlier deployment")
    statuses = api("deployments/" + str(FAILED_DEPLOYMENT) + "/statuses?per_page=100")
    log = ("https://github.com/" + REPO + "/actions/runs/" + str(FAILED_RUN)
           + "/job/" + str(FAILED_DEPLOY_JOB))
    need(isinstance(statuses, list) and 0 < len(statuses) < 100
         and statuses[0]["id"] == FAILED_STATUS and statuses[0]["state"] == "failure"
         and all(x["log_url"] == log and x["state"] in
                 {"failure", "waiting", "queued", "in_progress"} for x in statuses),
         "earlier durable deployment not demonstrably terminal failure")
    # Blank is accepted ONLY for this exact old deployment whose nonempty
    # terminal Pages state was explicitly verified before the second dispatch.
    # The durable run, job, deployment and terminal status above are mandatory;
    # a blank status is not itself proof of failure.
    need(api("pages/deployments/" + FAILED_HEAD)["status"] in {"deployment_failed", ""},
         "earlier Pages status contradicts documented terminal failure")


def verify_predeploy_failure(api):
    """Second attempt failed before deploy-pages, an exact separately proven case."""
    prior = api("actions/runs/" + str(PREDEPLOY_RUN))
    need(prior["id"] == PREDEPLOY_RUN and prior["workflow_id"] == FAILED_WORKFLOW
         and prior["path"] == WORKFLOW and prior["head_sha"] == PREDEPLOY_HEAD
         and prior["head_branch"] == "main" and prior["event"] == "workflow_dispatch"
         and prior["repository"]["id"] == prior["head_repository"]["id"] == REPO_ID
         and prior["actor"]["id"] == prior["triggering_actor"]["id"] == OWNER_ID
         and prior["status"] == "completed" and prior["run_attempt"] == 1
         and prior["conclusion"] == "failure", "wrong predeploy run")
    jobs = api("actions/runs/" + str(PREDEPLOY_RUN) + "/attempts/1/jobs?per_page=100")
    rows = jobs["jobs"]
    need(jobs["total_count"] == len(rows) == 2
         and {j["name"] for j in rows} == {"admit", "deploy"}
         and all(j["run_id"] == PREDEPLOY_RUN and j["status"] == "completed" for j in rows),
         "wrong predeploy jobs")
    admit = next(j for j in rows if j["name"] == "admit")
    deploy = next(j for j in rows if j["name"] == "deploy")
    need(admit["id"] == PREDEPLOY_ADMIT_JOB and admit["conclusion"] == "success"
         and deploy["id"] == PREDEPLOY_JOB and deploy["conclusion"] == "failure", "predeploy job identity")
    checks = {s["name"]: s["conclusion"] for s in deploy["steps"]}
    uploads = {s["name"]: s["conclusion"] for s in admit["steps"]}
    need(uploads.get("Run actions/upload-pages-artifact@7b1f4a764d45c48632c6b24a0339c27f5614fb0b") == "success"
         and checks.get("Recheck after manual approval — ARCHIVE QUALITY NOT VERIFIED") == "failure"
         and checks.get("Run actions/deploy-pages@368f82528645a54fb793d4d04e342629a3f51346") == "skipped",
         "second attempt may have actually deployed")
    deployments = api("deployments?sha=" + PREDEPLOY_HEAD + "&environment=github-pages&per_page=100")
    need(isinstance(deployments, list) and len(deployments) == 1
         and deployments[0]["id"] == PREDEPLOY_DEPLOYMENT, "ambiguous predeploy record")
    d = api("deployments/" + str(PREDEPLOY_DEPLOYMENT))
    need(d["id"] == PREDEPLOY_DEPLOYMENT and d["sha"] == PREDEPLOY_HEAD and d["ref"] == "main"
         and d["task"] == "deploy" and d["environment"] == "github-pages"
         and d["creator"]["id"] == OWNER_ID
         and d["performed_via_github_app"]["id"] == 15368, "wrong predeploy deployment")
    statuses = api("deployments/" + str(PREDEPLOY_DEPLOYMENT) + "/statuses?per_page=100")
    log = ("https://github.com/" + REPO + "/actions/runs/" + str(PREDEPLOY_RUN)
           + "/job/" + str(PREDEPLOY_JOB))
    need(isinstance(statuses, list) and 0 < len(statuses) < 100
         and statuses[0]["id"] == PREDEPLOY_STATUS and statuses[0]["state"] == "failure"
         and all(x["log_url"] == log and x["state"] in
                 {"failure", "waiting", "queued", "in_progress"} for x in statuses)
         and api("pages/deployments/" + PREDEPLOY_HEAD)["status"] == "",
         "second predeploy terminal proof missing or contradictory")


def no_intervening_deployment(api, rid, head):
    entries = api("deployments?environment=github-pages&per_page=100")
    need(isinstance(entries, list) and 0 < len(entries) <= 100
         and all(type(x["id"]) is int for x in entries)
         and all(a["id"] > b["id"] for a, b in zip(entries, entries[1:]))
         and sum(x["id"] == FAILED_DEPLOYMENT for x in entries) == 1
         and sum(x["id"] == PREDEPLOY_DEPLOYMENT for x in entries) == 1,
         "deployment history unavailable")
    # The exact anchor is present in the newest-first page. Older entries
    # beyond that anchor are irrelevant, even if there are further pages.
    start = next(i for i, x in enumerate(entries) if x["id"] == PREDEPLOY_DEPLOYMENT)
    need(start + 1 < len(entries) and entries[start + 1]["id"] == FAILED_DEPLOYMENT,
         "another deployment between known failures")
    newer = entries[:start]
    if not newer:
        return
    # After approval GitHub itself created the *current* deployment record;
    # allow only that exact run's still-pending environment record.
    need(len(newer) == 1 and newer[0]["sha"] == head
         and newer[0]["environment"] == "github-pages" and newer[0]["ref"] == "main"
         and newer[0]["task"] == "deploy" and newer[0]["creator"]["id"] == OWNER_ID,
         "intervening Pages deployment")
    jobs = api("actions/runs/" + str(rid) + "/attempts/1/jobs?per_page=100")
    deploy = [j for j in jobs["jobs"] if j["name"] == "deploy" and j["run_id"] == rid]
    need(jobs["total_count"] == len(jobs["jobs"]) == 2 and len(deploy) == 1
         and deploy[0]["status"] in {"queued", "in_progress"}, "current deploy job not pending")
    log = ("https://github.com/" + REPO + "/actions/runs/" + str(rid)
           + "/job/" + str(deploy[0]["id"]))
    states = api("deployments/" + str(newer[0]["id"]) + "/statuses?per_page=100")
    need(isinstance(states, list) and 0 < len(states) < 100
         and all(x["log_url"] == log and x["state"] in {"waiting", "queued", "in_progress"}
                 for x in states), "current deployment already terminal or unrelated")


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


def release_inventory(stock, original):
    """Verify the release tar itself and get stock-verified exact member records."""
    need(original.is_file() and not original.is_symlink()
         and 0 < original.stat().st_size <= stock.LIMIT
         and stock.sha(original.read_bytes()) == PAGES_TAR, "original Pages tar changed")
    members = stock.inspect_asset(original)["members"]
    need(len(members) == 16, "original member count")
    return members


def extract_web_tree(stock, original, dest):
    """Never extractall: open only the exact already verified regular file entries."""
    expected = release_inventory(stock, original)
    need(not dest.exists() and not dest.is_symlink(), "new transport input tree required")
    dest.mkdir(mode=0o755)
    dest.chmod(0o755)
    with tarfile.open(original, "r:") as t:
        for m in t:
            need(m.isreg() and not m.sparse and not m.linkname and m.name in expected,
                 "unsafe original member")
            # Stock inspect has validated Windows-safe, collision-free relative names.
            name = stock.safe(m.name)
            f = dest.joinpath(*name.split("/"))
            need(dest.resolve() in f.resolve().parents, "extraction escape")
            f.parent.mkdir(parents=True, exist_ok=True)
            for d in f.parents:
                if d == dest:
                    break
                d.chmod(0o755)
            raw = t.extractfile(m).read()
            need(len(raw) == expected[name]["bytes"] and stock.sha(raw) == expected[name]["sha256"],
                 "source member changed")
            with f.open("xb") as handle:
                handle.write(raw)
            f.chmod(0o644)
    need(stock.tree_records(dest) == expected, "transport input tree differs")
    return expected


def verify_transport_tar(stock, raw, original):
    """Verify official GNU tar '.' envelope by normalized path and content only."""
    expected = release_inventory(stock, original)
    need(0 < len(raw) <= stock.LIMIT, "transport tar size")
    parents = {"."}
    for n in expected:
        parts = n.split("/")
        parents.update("/".join(parts[:i]) for i in range(1, len(parts)))
    seen_dirs = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as t:
        def entries():
            for m in t:
                need(not m.sparse and not m.linkname and not m.pax_headers, "transport links or extended attributes")
                if m.isdir():
                    n = "." if m.name in (".", "./") else (
                        m.name[2:] if m.name.startswith("./") else "")
                    need(n in parents and n not in seen_dirs and m.size == 0, "unsafe transport directory")
                    seen_dirs.add(n)
                    continue
                need(m.isreg() and m.name.startswith("./"), "transport must contain regular ./ paths")
                n = stock.safe(m.name[2:])
                need(n in expected, "unexpected file in transport")
                yield n, m.size, lambda i=m: t.extractfile(i).read()
        actual = stock.records(entries())
        tail = raw[t.offset:]
        need(len(raw) % 512 == 0 and len(tail) >= 1024 and not any(tail),
             "transport trailing data or missing end markers")
    need(seen_dirs == parents and actual == expected, "transport normalized content differs")
    return actual


def uploaded_tar(api, stock, rid, head, temp, original):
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
        need(z.infolist()[0].compress_type == zipfile.ZIP_DEFLATED, "official compressed transport required")
        [(label, size, reader)] = list(stock.zip_entries(z))
        need(label == "artifact.tar" and 0 < size <= stock.LIMIT, "uploaded member")
        raw = reader()
        need(len(raw) == size, "transport ZIP member size")
        verify_transport_tar(stock, raw, original)


def main(argv):
    stage = "entry"
    try:
        need(sys.flags.isolated and len(argv) == 1 and argv[0] in ("admit", "recheck"), "fixed entry point")
        stage = "runtime-context"
        rid = runtime_context(read_api, os.environ)
        stage = "stock-verifier"
        stock = stock_module()
        stage = "public-metadata"
        _, meta = verify_metadata(read_api, stock)
        with tempfile.TemporaryDirectory() as td:
            t = Path(td)
            archive = t / "ci.zip"
            stage = "source-download"
            download(int(ARTIFACT), archive)
            need(archive.stat().st_size == meta["size_in_bytes"], "download size")
            dest = (Path(os.environ["RUNNER_TEMP"]) / "v462-pages-verified"
                    if argv[0] == "admit" else t / "rechecked")
            stage = "public-bundle"
            verify_release_inputs(read_api, stock, archive, dest)
            if argv[0] == "admit":
                stage = "transport-tree"
                extract_web_tree(stock, dest / "artifact.tar",
                                 Path(os.environ["RUNNER_TEMP"]) / "v462-pages-tree")
            else:
                stage = "owner-approval"
                approved_environment(read_api, rid)
                stage = "transport-upload"
                uploaded_tar(read_api, stock, rid, os.environ["GITHUB_SHA"], t, dest / "artifact.tar")
            stage = "runtime-recheck"
            need(runtime_context(read_api, os.environ) == rid, "workflow changed")
            if argv[0] == "recheck":
                stage = "approval-recheck"
                approved_environment(read_api, rid)
                stage = "metadata-recheck"
                verify_metadata(read_api, stock)
        stage = "public-summary"
        line = NOTICE + " Verified immutable public CI and all eight release assets."
        if argv[0] == "recheck":
            line += " All 16 website member paths and hashes match the original release tar; only the Pages transport envelope changed."
        print(line)
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf8") as f:
            f.write("## " + NOTICE + "\n\n" + line + " No protected review is asserted.\n")
        return 0
    except GateError as exc:
        # Every label originates at a fixed need(..., "literal") call above.
        print("Public-only Pages gate failed closed [" + stage + "]: " + str(exc), file=sys.stderr)
        return 2
    except (Exception, SystemExit):
        print("Public-only Pages gate failed closed [" + stage + "]: public input or API unavailable.",
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

