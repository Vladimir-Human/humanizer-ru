"""Synthetic, offline release admission tests; no account or network access."""
import copy
import hashlib
import importlib.util
import io
import json
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("hr_release", Path(__file__).resolve().parents[1]/"scripts"/"release_bundle.py")
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
C, B, REPO = "a"*40, "b"*40, "owner/project"


def fake_run():
    run = dict(id=35,run_attempt=1,event="push",head_branch="main",path=".github/workflows/ci.yml",
               head_sha=C,status="completed",conclusion="success",repository={"full_name":REPO},
               head_repository={"full_name":REPO})
    jobs = [{"name": name, "status": "completed", "conclusion": "success", "run_id": 35,
             "labels": [r.RUNNER_LABELS[name]], "steps": [
                 {"name": s, "status": "completed", "conclusion": "success"} for s in r.REQUIRED_STEPS[name]
             ]} for name in sorted(r.JOBS)]
    jobs.append(dict(name="protected-archive", status="completed", conclusion="skipped", run_id=35))
    return run,dict(total_count=len(jobs),jobs=jobs)


def put_zip(path, blobs):
    with zipfile.ZipFile(path,"w") as z:
        for key,data in blobs.items():
            z.writestr(key,data)


def fake_bundle(p):
    for name in r.ASSETS:
        if name == r.PAGES:
            with tarfile.open(p/name,"w") as t:
                info = tarfile.TarInfo("index.html")
                info.size = 2
                t.addfile(info,io.BytesIO(b"ok"))
        elif name in r.WHEELS:
            put_zip(p/name,{"unit.dist-info/METADATA":f"Name: {r.WHEELS[name]}\nVersion: {r.VERSION}\n\n"})
        elif name in r.EXT:
            put_zip(p/name,{"manifest.json":json.dumps(dict(version=r.VERSION,manifest_version=3))})
        else:
            put_zip(p/name,{"public/example.txt":b"example"})
    identity = r.ident(C,"35","1",B)
    raw = r.canonical(r.manifest(p,identity))
    (p/"manifest.json").write_bytes(raw)
    return identity,hashlib.sha256(raw).hexdigest()


class Admission(unittest.TestCase):
    def test_distinct_push_base(self):
        with self.assertRaises(ValueError):
            r.ident(C, "35", "1", C)

    def test_native_dependency_setup_required(self):
        setup = "Подготовить локальные зависимости и Chromium для этого раннера"
        for name in ("windows-3.12", "linux-3.12"):
            for state in ("missing", "skipped", "failure", "duplicate"):
                with self.subTest(name=name, state=state):
                    run, jobs = fake_run()
                    steps = next(job["steps"] for job in jobs["jobs"] if job["name"] == name)
                    steps[:] = [s for s in steps if s["name"] != setup]
                    if state == "duplicate":
                        steps.extend([dict(name=setup, status="completed", conclusion="success")] * 2)
                    elif state != "missing":
                        steps.append(dict(name=setup, status="completed", conclusion=state))
                    with self.assertRaises(ValueError):
                        r.check_run(run, jobs, REPO, r.ident(C, "35", "1", B))

    def test_push_vs_pr_or_successor(self):
        run,jobs = fake_run()
        i = r.ident(C,"35","1",B)
        r.check_run(run,jobs,REPO,i)
        for k,v in [("event","pull_request"),("id",36),("run_attempt",2),("head_sha","c"*40),
                    ("head_branch","release"),("status","in_progress"),("conclusion","cancelled"),
                    ("repository",{"full_name":"other/project"}),("path",".github/workflows/other.yml")]:
            with self.subTest(field=k),self.assertRaises(ValueError):
                r.check_run(dict(run,**{k:v}),jobs,REPO,i)

    def test_windows_is_mandatory(self):
        run,jobs = fake_run()
        for state in ("removed","skipped","cancelled","failure"):
            changed = copy.deepcopy(jobs)
            win = next(row for row in changed["jobs"] if row["name"] == "windows-3.12")
            if state == "removed":
                changed["jobs"].remove(win)
                changed["total_count"] -= 1
            else:
                win["conclusion"] = state
            with self.subTest(state=state),self.assertRaises(ValueError):
                r.check_run(run,changed,REPO,r.ident(C,"35","1",B))

    def test_good_bundle_and_independent_expected_digest(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            ident,digest = fake_bundle(p)
            r.verify(p,ident,digest)
            for wrong in (dict(ident,commit="c"*40),dict(ident,base="d"*40),dict(ident,run="36")):
                with self.assertRaises(ValueError):
                    r.verify(p,wrong,digest)
            put_zip(p/r.SKILL,{"public/example.txt":b"examp1e"})
            with self.assertRaises(ValueError):
                r.verify(p,ident,digest)
            (p/"manifest.json").write_bytes(r.canonical(r.manifest(p,ident)))
            with self.assertRaises(ValueError):
                r.verify(p,ident,digest)

    def test_wrong_wheel_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            i,h = fake_bundle(p)
            wheel = next(iter(r.WHEELS))
            put_zip(p/wheel,{"a.dist-info/METADATA":"Name: humanizer-ru-tools\nVersion: 4.5.0\n\n"})
            with self.assertRaisesRegex(ValueError,"wheel"):
                r.inspect_asset(p/wheel)
            (p/wheel).unlink()
            with self.assertRaises(ValueError):
                r.verify(p,i,h)

    def test_published_replay_never_accepts_new_draft_or_mutated_asset(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            fake_bundle(p)
            assets = [dict(name=q.name,state="uploaded",size=q.stat().st_size,digest="sha256:"+r.sha(q.read_bytes()))
                      for q in p.iterdir()]
            record = dict(id=4,tag_name=r.TAG,draft=True,prerelease=False,immutable=False)
            r.check_release(record,"4","draft",p,assets)
            published = dict(record,draft=False,immutable=True)
            r.check_release(published,"4","published",p,assets)
            for row,files,phase in [(record,assets,"published"),(dict(published,immutable=False),assets,"published"),
                                    (dict(published,tag_name="v4.5.0"),assets,"published"),(record,assets[:-1],"draft"),
                                    (published,assets[:-1]+[dict(assets[-1],digest="sha256:"+"0"*64)],"published")]:
                with self.assertRaises(ValueError):
                    r.check_release(row,"4",phase,p,files)

    def test_annotated_tag_is_peeled_to_commit(self):
        data = {"git/ref/tags/"+r.TAG:{"object":{"type":"tag","sha":"f"*40}},
                "git/tags/"+"f"*40:{"object":{"type":"commit","sha":C}}}
        self.assertEqual(r.tag_target(data.__getitem__),C)
        data["git/tags/"+"f"*40]["object"]["sha"] = B
        self.assertNotEqual(r.tag_target(data.__getitem__),C)

    def test_private_gate_binds_actor_manifest_and_latest_result(self):
        rec = dict(context="humanizer/isolated-archive-v2",creator={"id":101},state="success",
                   description="run=35 manifest="+"e"*64+" proof=88")
        self.assertEqual(r.check_archive_status([rec],"101","35","e"*64), "88")
        for state in ("failure", "success"):
            newer = dict(rec, context=rec["context"].upper(), state=state)
            with self.assertRaises(ValueError):
                r.check_archive_status([newer, rec], "101", "35", "e"*64)
        with self.assertRaises(ValueError):
            r.check_archive_status([dict(rec, description="run=35 manifest="+"e"*64)], "101", "35", "e"*64)
        for rows,actor,run,digest in [([rec],"102","35","e"*64),([rec],"101","36","e"*64),
                                      ([rec],"101","35","f"*64),([],"101","35","e"*64),
                                      ([dict(rec,state="failure"),rec],"101","35","e"*64)]:
            with self.assertRaises(ValueError):
                r.check_archive_status(rows,actor,run,digest)

    def test_private_proof_requires_both_gates_and_exact_inputs(self):
        ident = r.ident(C,"35","1",B)
        digest = "e"*64
        run = dict(fake_run()[0],id=88,event="workflow_dispatch",display_title="protected 35 "+B+" "+digest)
        labels = ["self-hosted", "humanizer-offline"]
        names = ("Verify sealed input", "Protected parity", "Protected baseline and properties",
                 "Protected offline unit modules", "Protected V2 admission")
        row = dict(name="protected-archive",run_id=88,runner_group_name="humanizer-protected",labels=labels,
                   status="completed",conclusion="success",
                   steps=[dict(name=n,status="completed",conclusion="success") for n in names])
        def verify(w=run, job=row):
            r.check_protected_run(w,dict(total_count=1,jobs=[job]),REPO,ident,digest,"88")
        verify()
        for k,v in (("event","pull_request"),("head_sha",B),("display_title","protected 36 "+B+" "+digest),
                    ("display_title","protected 35 "+C+" "+digest),("display_title","protected 35 "+B+" "+"0"*64),
                    ("run_attempt",2),("conclusion","failure")):
            with self.subTest(k=k),self.assertRaises(ValueError):
                verify(dict(run,**{k:v}))
        for k,v in (("runner_group_name","Default"),("labels",[]),("conclusion","skipped")):
            with self.subTest(k=k),self.assertRaises(ValueError):
                verify(job=dict(row,**{k:v}))
        for n in names:
            for state in ("skipped","failure","cancelled","missing","duplicate"):
                changed = copy.deepcopy(row)
                s = next(s for s in changed["steps"] if s["name"] == n)
                if state == "missing":
                    changed["steps"].remove(s)
                elif state == "duplicate":
                    changed["steps"].append(dict(s))
                else:
                    s["conclusion"] = state
                with self.subTest(n=n, state=state),self.assertRaises(ValueError):
                    verify(job=changed)

    def test_no_private_work_in_push_receipt(self):
        run,jobs = fake_run()
        private = next(j for j in jobs["jobs"] if j["name"] == "protected-archive")
        for state in ("success","failure"):
            private["conclusion"] = state
            with self.assertRaises(ValueError):
                r.check_run(run,jobs,REPO,r.ident(C,"35","1",B))

    def test_archive_members_are_portable_and_unique(self):
        for bad in ("../x","/x",r"C:\x","ok//z","CON.txt","a/.","ok/dir."):
            with self.subTest(name=bad),self.assertRaises(ValueError):
                r.safe(bad)
        with self.assertRaises(ValueError):
            r.records([("a",1,lambda:b"x"),("A",1,lambda:b"y")])


if __name__ == "__main__":
    unittest.main()
