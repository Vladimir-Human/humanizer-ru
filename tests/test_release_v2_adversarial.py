"""Independent synthetic Relay acceptance of successor policy v2; no real authority.
Use only synthetic digests and generated reports. Run python -B test_release_v2_adversarial.py.
"""
from copy import deepcopy
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import release_v2 as v
finally:
    sys.path.pop(0)


def finding(detail, what="число", kind="lost"):
    return {"kind": kind, "what": what, "detail": detail}


def report(*errors, checks=(), **extra):
    return dict(errors=list(errors), checks=list(checks), service=[], counts={"number": 2,"date":0,"name":0,"url":0,"phone":0,"quote":0,"negation":0}, **extra)


def digest(label):
    return v.sha(["synthetic-E-only", repr(label)])


def attest(auth, reviews):
    auth["active_attestations"] = [v.sha(review) for review in reviews]


def recalc(auth, obs):
    auth["context"]["comparison"] = v.observation_digest(obs)


def fixture(old=None, new=None, reason="true_semantic_detection"):
    old = report() if old is None else old
    new = report(finding("42")) if new is None else new
    inv = [{"pair": f"E{i:03d}", "cohort": ("other","h4","h5","leap")[i-1], "source": digest(f"s{i}"),
            "raw": digest(f"r{i}"), "article": digest(f"a{i}"), "notes": digest(f"note{i}")}
           for i in (1,2,3,4)]
    obs = []
    for r in inv:
        for lane, column in (("RAW", "raw"), ("ARTICLE", "article")):
            is_change = r["pair"] == "E001" and lane == "ARTICLE"
            obs.append({"pair": r["pair"], "lane": lane, "source": r["source"],
                        "answer": r[column], "notes": r["notes"],
                        "old": deepcopy(old if is_change else report()),
                        "new": deepcopy(new if is_change else report())})
    ctx = {"policy": v.POLICY_VERSION, "policy_sha": digest("approved-policy"),
           "base": digest("base")[:40], "candidate": digest("candidate")[:40],
           "run": 1301, "attempt": 1, "protected_run": 2107,
           "manifest": digest("manifest"), "artifact": digest("artifact"),
           "splitter": digest("splitter"), "inventory": v.sha(sorted(inv, key=lambda r:r["pair"])),
           "comparison": v.observation_digest(obs)}
    criterion = "public-criterion-E"
    auth = {"context": ctx, "policy_approved": True, "inventory": inv,
            "gates": dict.fromkeys(v.REQUIRED_GATES, True),
            "strict": {"rc": 1 if v.components(old,new) else 0, "properties_failures": 0,
                       "complete": True,"raw_pairs": 4,"article_pairs": 4},
            "authors":["author-E"],"reviewers":["reviewer-E1","reviewer-E2"],
            "criteria":{criterion: digest("frozen-independent-public-test")}, "active_attestations": []}
    rev = []
    if v.components(old,new):
        row = inv[0]
        ob = next(o for o in obs if (o["pair"],o["lane"]) == (row["pair"],"ARTICLE"))
        for reviewer in auth["reviewers"]:
            rev.append({"pair":row["pair"],"lane":"ARTICLE","binding":v.report_binding(ctx,row,ob),
                        "reviewer":reviewer,"whole_verdict":"intended","whole_evidence":digest(("whole",reviewer)),
                        "scope_clear":True,"note_evidence_complete":True,
                        "components":[{"id":c,"verdict":"intended","reason":reason,"related":None,
                                       "criterion":criterion,"criterion_sha":auth["criteria"][criterion],
                                       "evidence":digest(("row",reviewer,c)),"controls":digest(("control",reviewer,c)),
                                       "controls_pass":True} for c in v.components(old,new)]})
    attest(auth,rev)
    return auth,obs,rev


class Adversarial(unittest.TestCase):
    def pass_exact(self, args, rc=1):
        out = v.evaluate(*args)
        self.assertTrue(out["valid"], out)
        self.assertTrue(out["admitted"], out)
        self.assertEqual(out["strict_rc"], rc, out)
        self.assertTrue(out["decision"].startswith("PASS_"), out)
        self.assertFalse(out["regression"] or out["unknown"], out)
        return out

    def block(self, args):
        out = v.evaluate(*args)
        self.assertFalse(out["admitted"], out)
        self.assertFalse(out["decision"].startswith("PASS_"), out)
        return out

    def test_actual_intended_nonzero_pass_and_zero_control(self):
        out = self.pass_exact(fixture())
        self.assertEqual(out["changed_reports"],1)
        self.pass_exact(fixture(report(),report()),rc=0)

    def test_fixed_mandatory_and_strict_state(self):
        for field,value in (("rc",2),("rc",0),("complete",False),("properties_failures",1),("raw_pairs",3)):
            with self.subTest(field=field,value=value):
                auth,obs,rev=fixture(); auth["strict"][field]=value; self.block((auth,obs,rev))
        for gate in v.REQUIRED_GATES:
            for value in (False,"PASS",1):
                with self.subTest(gate=gate,value=value):
                    auth,obs,rev=fixture(); auth["gates"][gate]=value; self.block((auth,obs,rev))
        auth,obs,rev=fixture(); auth["policy_approved"]=False; self.block((auth,obs,rev))
        auth,obs,rev=fixture(); auth["gates"].pop(next(iter(v.REQUIRED_GATES))); self.block((auth,obs,rev))
        auth,obs,rev=fixture(report(),report()); auth["strict"]["rc"]=1; self.block((auth,obs,rev))

    def test_exact_coverage_and_both_lanes(self):
        for mutation in ("missing", "duplicate", "substitute", "cross-lane", "input-substitute", "raw-only"):
            with self.subTest(mutation=mutation):
                auth,obs,rev=fixture()
                if mutation=="missing": obs.pop()
                elif mutation=="duplicate": obs[-1]=deepcopy(obs[0])
                elif mutation=="substitute": obs[-1]["pair"]="E999"
                elif mutation=="cross-lane": obs[-1]["lane"]="RAW"
                elif mutation=="input-substitute": obs[-1]["answer"]=digest("changed canonical answer")
                else: obs=[o for o in obs if o["lane"]=="RAW"]
                # Even if a new comparison digest is externally supplied, identity coverage must fail.
                recalc(auth,obs); self.block((auth,obs,rev))

    def test_context_and_comparison_binding_stale_review(self):
        for field in ("policy_sha","base","candidate","manifest","artifact","splitter","comparison"):
            with self.subTest(field=field):
                auth,obs,rev=fixture(); auth["context"][field]=digest("changed-"+field)[:40 if field in ("base","candidate") else 64]
                self.block((auth,obs,rev))
        for field,value in (("run",1399),("protected_run",2199),("attempt",2)):
            with self.subTest(field=field):
                auth,obs,rev=fixture(); auth["context"][field]=value; self.block((auth,obs,rev))
        auth,obs,rev=fixture(); obs[-1]["new"]=report(finding("new unrelated asserted fact")); recalc(auth,obs)
        self.block((auth,obs,rev))

    def test_exact_components_multiplicity_types_and_presence(self):
        a,b=finding("25"),finding("26")
        self.assertEqual(v.components(report(a,b),report(b,a)),())
        self.assertTrue(v.components(report(a,a),report(a)))
        self.assertEqual(len(v.components(report(a),report(b))),2)
        self.assertTrue(v.components(report(a,aux=None),report(a)))
        self.assertTrue(v.components(report(a,aux=True),report(a,aux=1)))
        self.assertTrue(v.components(report(dict(a,ext=False)),report(dict(a,ext=0))))
        # Same number of changed rows, different detail after review; trusted comparison rebinding alone is insufficient.
        auth,obs,rev=fixture(); x=next(o for o in obs if o["pair"]=="E001" and o["lane"]=="ARTICLE")
        x["new"]=report(finding("99")); recalc(auth,obs)
        for r in rev: r["binding"]=v.report_binding(auth["context"],auth["inventory"][0],x)
        attest(auth,rev); self.block((auth,obs,rev))

    def test_incomplete_disposition_and_aggregate_only(self):
        auth,obs,rev=fixture(report(),report(finding("10"),finding("11")))
        self.pass_exact((auth,obs,rev))
        for mutation in ("missing", "duplicate", "unrelated", "bulk"):
            with self.subTest(mutation=mutation):
                a,o,r=deepcopy((auth,obs,rev))
                for reviewer in r:
                    comps=reviewer["components"]
                    if mutation=="missing": comps.pop()
                    elif mutation=="duplicate": comps[1]=deepcopy(comps[0])
                    elif mutation=="unrelated": comps[1]["id"]=digest("not an exact delta")
                    else: reviewer["components"]=[]
                attest(a,r); self.block((a,o,r))
        a,o,r=fixture(); r=[]; attest(a,r); self.block((a,o,r))

    def test_adverse_or_unknown_is_not_netted_out(self):
        for verdict,reason in (("regression","candidate_false_alarm"),("unknown","evidence_missing")):
            with self.subTest(verdict=verdict):
                auth,obs,rev=fixture(report(),report(finding("10"),finding("11")))
                for r in rev:
                    r["components"][1]["verdict"]=verdict; r["components"][1]["reason"]=reason
                    r["whole_verdict"]=verdict
                attest(auth,rev); self.block((auth,obs,rev))
        auth,obs,rev=fixture(); rev[0]["whole_verdict"]="regression"
        attest(auth,rev); self.block((auth,obs,rev))

    def test_real_independence_and_authorization(self):
        for mutation in ("one", "duplicate-reviewer", "implementation-author", "stale-receipt", "inactive", "scope", "note-evidence", "controls", "criterion", "criterion-sha", "same-evidence"):
            with self.subTest(mutation=mutation):
                auth,obs,rev=fixture()
                if mutation=="one": rev.pop()
                elif mutation=="duplicate-reviewer": rev[1]["reviewer"]=rev[0]["reviewer"]
                elif mutation=="implementation-author": auth["authors"].append(rev[0]["reviewer"])
                elif mutation=="scope": rev[0]["scope_clear"]=False
                elif mutation=="note-evidence": rev[0]["note_evidence_complete"]=False
                elif mutation=="controls": rev[0]["components"][0]["controls_pass"]=False
                elif mutation=="criterion": rev[0]["components"][0]["criterion"]="not approved"
                elif mutation=="criterion-sha": rev[0]["components"][0]["criterion_sha"]=digest("new criterion")
                elif mutation=="same-evidence":
                    rev[1]["whole_evidence"]=rev[0]["whole_evidence"]
                    rev[1]["components"][0]["evidence"]=rev[0]["components"][0]["evidence"]
                attest(auth,rev)
                if mutation=="stale-receipt": auth["active_attestations"].append(digest("stale review"))
                elif mutation=="inactive": auth["active_attestations"].pop()
                self.block((auth,obs,rev))

    def test_reason_direction_no_scope_excuse_or_duplicate_disappearance(self):
        self.block(fixture(report(),report(finding("42")),"verified_scope_notice"))
        self.block(fixture(report(),report(finding("42")),"supported_manual_check"))
        self.block(fixture(report(finding("42")),report(),"verified_duplicate_removed"))
        self.pass_exact(fixture(report(finding("42"),finding("42")),report(finding("42")),"verified_duplicate_removed"))
        self.block(fixture(report(finding("42")),report(),"verified_replacement"))
        self.block(fixture(report(),report(finding("42")),"prior_false_alarm_removed"))

    def test_exact_replacement_pairing_and_real_loss(self):
        a,b,c=finding("13"),finding("14"),finding("15")
        old,new=report(a),report(b)
        add=v.components(report(),new)[0]; remove=v.components(old,report())[0]
        auth,obs,rev=fixture(old,new)
        for review in rev:
            for row in review["components"]:
                if row["id"]==remove:
                    row["reason"]="verified_replacement"; row["related"]=add
        attest(auth,rev); self.pass_exact((auth,obs,rev))
        # An independently attested real prior finding lost is not balanced by a new genuine detection.
        for review in rev:
            for row in review["components"]:
                if row["id"]==remove:
                    row["verdict"]="regression"; row["reason"]="real_finding_lost"; row["related"]=None
        attest(auth,rev); out=self.block((auth,obs,rev)); self.assertGreater(out["regression"],0)
        # Two removed supported errors cannot point at one new error.
        auth,obs,rev=fixture(report(a,c),new)
        for review in rev:
            for row in review["components"]:
                if row["id"]!=add:
                    row["reason"]="verified_replacement"; row["related"]=add
        attest(auth,rev); self.block((auth,obs,rev))
        # A check cannot replace a removed hard error.
        new=report(checks=(b,)); add=v.components(report(),new)[0]
        auth,obs,rev=fixture(old,new)
        for review in rev:
            for row in review["components"]:
                if row["id"]==remove:
                    row["reason"]="verified_replacement"; row["related"]=add
                else: row["reason"]="supported_manual_check"
        attest(auth,rev); self.block((auth,obs,rev))
        self.pass_exact(fixture(report(),new,"verified_scope_notice"))

    def test_identically_missing_or_malformed_core_report_is_not_clean(self):
        for field,bad in (("service",None),("counts",None),("service","invalid"),("counts",[]),("errors",None),("checks",None)):
            with self.subTest(field=field,bad=bad):
                auth,obs,rev=fixture(report(),report())
                for side in ("old","new"):
                    obs[0][side][field]=bad
                recalc(auth,obs); self.block((auth,obs,rev))
        for fault in ("missing_count", "bool_count", "negative_count", "string_count", "service_row_without_detail", "service_row_nonstring_kind"):
            with self.subTest(fault=fault):
                auth,obs,rev=fixture(report(),report())
                for side in ("old","new"):
                    r=obs[0][side]
                    if fault=="missing_count": r["counts"].pop("quote")
                    elif fault=="bool_count": r["counts"]["quote"]=False
                    elif fault=="negative_count": r["counts"]["quote"]=-1
                    elif fault=="string_count": r["counts"]["quote"]="0"
                    elif fault=="service_row_without_detail": r["service"]=[{"kind":"lost","what":"число"}]
                    else: r["service"]=[dict(finding("1"),kind=1)]
                recalc(auth,obs); self.block((auth,obs,rev))
        for field in ("service","counts"):
            with self.subTest(missing=field):
                auth,obs,rev=fixture(report(),report())
                for side in ("old","new"): obs[0][side].pop(field)
                recalc(auth,obs); self.block((auth,obs,rev))

    def test_untrusted_marker_cannot_escape_aggregate(self):
        auth,obs,rev=fixture(report(),report(finding("NOT_FOR_PUBLIC_OUTPUT_E_107")))
        result=self.pass_exact((auth,obs,rev))
        self.assertNotIn("NOT_FOR_PUBLIC_OUTPUT_E_107",str(result))
        result=self.block((auth,obs,[]))
        self.assertNotIn("NOT_FOR_PUBLIC_OUTPUT_E_107",str(result))


if __name__ == "__main__":
    unittest.main(verbosity=2)
