"""Synthetic offline tests; no historical files, live reviews, signatures or admission."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import release_v2 as P
    import release_v2_batch as B
finally:
    sys.path.pop(0)


def text_sha(s):
    return sha256(s.encode("utf-8")).hexdigest()


def inputs():
    base = dict(errors=[], checks=[], service=[], counts=dict.fromkeys(P.COUNT_FIELDS, 0))
    err = dict(kind="added", what="number", detail="3", origin="synthetic")
    marked = dict(base, errors=[err.copy(), err.copy()])
    inventory, observations = [], []
    for cohort, n in (("h4", 3), ("h5", 1), ("leap", 1), ("other", 1)):
        for num in range(n):
            ident = cohort + "-" + str(num)
            inv = dict(pair=ident, cohort=cohort, source=text_sha("We have two."),
                       raw=text_sha("We have three."), article=text_sha("We have three."),
                       notes=text_sha(""))
            inventory.append(inv)
            for lane in P.LANES:
                observations.append(dict(pair=ident, lane=lane, source=inv["source"],
                                         answer=inv[lane.lower()], notes=inv["notes"],
                                         old=deepcopy(base), new=deepcopy(marked if cohort == "h4" else base)))
    ctx = dict(policy=P.POLICY_VERSION, policy_sha="1"*64, base="2"*40, candidate="3"*40,
               run=9, attempt=1, protected_run=10, manifest="4"*64, artifact="5"*64,
               splitter="6"*64, inventory=P.inventory_digest(inventory),
               comparison=P.observation_digest(observations))
    return dict(context=ctx, policy_approved=True, inventory=inventory,
                gates=dict.fromkeys(P.REQUIRED_GATES, True),
                strict=dict(rc=1, properties_failures=0, complete=True,
                            raw_pairs=len(inventory), article_pairs=len(inventory)),
                authors=["author"], reviewers=["Alice", "Bob"], criteria={"numbers": "7"*64},
                active_attestations=[]), observations


# Authored test literals stand for four *separate* reviewer/occurrence observations;
# no derivation of missing evidence from case IDs, reviewer names, or other evidence.
# The common control is deliberately referenced verbatim in each explicit slot.
ARTS = {
    "whole-A": b"Artificial Alice whole-report record: flagged repeats; both lanes read.",
    "whole-B": b"Artificial Bob whole-report record: inspected both scopes and duplicate count.",
    "A-0": b"Artificial first opinion: first added-number occurrence matches the changed text.",
    "A-1": b"Artificial first opinion: second occurrence is present in full diagnostic bag.",
    "B-0": b"Artificial second opinion: checked first occurrence against the old report.",
    "B-1": b"Artificial second opinion: checked repeated occurrence against the new report.",
    "ctl": b"Artificial recorded control: occurrence multiplicity two, expected two.",
}
REFS = {k: sha256(v).hexdigest() for k, v in ARTS.items()}
STORE = {REFS[k]: data for k, data in ARTS.items()}


def opinions(occ, person):
    s = {"Alice": "A", "Bob": "B"}[person]
    return dict(whole_verdict="intended", whole_evidence=REFS["whole-" + s],
                note_evidence_complete=True, scope_clear=True,
                components=[dict(id=item["id"], reason="true_exact_detection", verdict="intended",
                                 criterion="numbers", criterion_sha="7"*64, related=None,
                                 evidence=REFS[s + "-" + str(item["index"])],
                                 controls_pass=True, controls=REFS["ctl"]) for item in occ])


def completed(plan):
    c, = plan["cases"]
    sheets = []
    for name in ("Alice", "Bob"):
        s = B.worksheet(plan, name)
        e, = s["entries"]
        e["reviewed_members"] = deepcopy(c["members"])
        e.update(opinions(c["occurrences"], name))
        sheets.append(s)
    return sheets


def legacy_reference(authority, observations):
    """Independent row assembly against the existing policy; no batch output as oracle."""
    legacy = []
    inv = {r["pair"]: r for r in authority["inventory"]}
    for r in observations:
        if not P.components(r["old"], r["new"]):
            continue
        diag = r["new"]["errors"][0]
        content = P.sha(P.canonical(diag).decode("ascii"))
        occ = sorted([dict(id=P.sha(["errors", "+", content, n]), index=n)
                      for n in (0, 1)], key=lambda item: item["id"])
        for person in ("Alice", "Bob"):
            legacy.append(dict(pair=r["pair"], lane=r["lane"],
                               binding=P.report_binding(authority["context"], inv[r["pair"]], r),
                               reviewer=person, **opinions(occ, person)))
    return sorted(legacy, key=lambda x: (x["pair"], x["lane"], x["reviewer"]))


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.a, self.o = inputs()
        self.plan = B.prepare(self.a, self.o, cross_lane=True)
        self.sheets = completed(self.plan)

    def expand(self, store=None):
        return B.expand(self.a, self.o, self.plan, self.sheets, STORE if store is None else store)

    def test_end_to_end_reduction_exact_rows_and_old_decision(self):
        counts = self.plan["counts"]
        self.assertEqual((counts["changed_reports"], counts["changed_components"],
                          counts["legacy_whole_judgments"], counts["batch_whole_judgments"],
                          counts["legacy_component_judgments"], counts["batch_component_judgments"]),
                         (6, 12, 12, 2, 24, 4))
        expected = legacy_reference(self.a, self.o)
        rows = self.expand()
        self.assertEqual(P.canonical(rows), P.canonical(expected))
        self.assertEqual(len(rows), 12)
        self.assertFalse(P.evaluate(self.a, self.o, rows)["valid"])
        self.assertEqual(self.a["active_attestations"], [])
        # TEST DOUBLE only. Independent legacy rows determine synthetic active set
        # BEFORE comparing the untrusted expansion; not a production authentication.
        simulated = dict(self.a, active_attestations=[P.sha(x) for x in expected])
        d = P.evaluate(simulated, self.o, rows)
        self.assertEqual((d["decision"], d["intended"], d["report_intended"]),
                         ("PASS_INTENDED_DELTA", 12, 6))
        self.assertFalse(P.evaluate(simulated, self.o, rows[:-1])["valid"])
        with self.assertRaises(ValueError):
            B.prepare(simulated, self.o)

    def test_default_lane_split_and_display(self):
        c = B.prepare(self.a, self.o)["cases"]
        self.assertEqual({x["scope"] for x in c}, {"RAW", "ARTICLE"})
        for x in c:
            self.assertEqual(len(x["members"]), 3)
            self.assertEqual({m["lane"] for m in x["members"]}, {x["scope"]})
            self.assertEqual({r["index"] for r in x["occurrences"]}, {0, 1})
            for r in x["occurrences"]:
                self.assertEqual(r["diagnostic"], x["new"]["errors"][0])
        self.assertEqual(len({m["binding"] for case in c for m in case["members"]}), 6)

    def test_blank_worksheet_never_accepts_and_does_not_choose_members(self):
        s = B.worksheet(self.plan, "Alice")
        e, = s["entries"]
        self.assertEqual(e["reviewed_members"], [])
        self.assertTrue(all(e[k] is None for k in B.WHOLE))
        self.assertTrue(all(i[k] is None for i in e["components"] for k in B.ITEM if k != "id"))
        self.sheets[0] = s
        with self.assertRaises(ValueError):
            self.expand()

    def test_case_splits_for_other_cohort_and_other_lane_input(self):
        selected = next(x for x in self.o if x["pair"] == "h4-0")
        for r in self.o:
            if r["pair"] == "h5-0":
                r["new"] = deepcopy(selected["new"])
        self.a["context"]["comparison"] = P.observation_digest(self.o)
        self.assertEqual(len(B.prepare(self.a,self.o,cross_lane=True)["cases"]),2)
        inv = next(x for x in self.a["inventory"] if x["pair"]=="h4-0")
        inv["article"] = text_sha("Different hidden article.")
        for r in self.o:
            if r["pair"]=="h4-0" and r["lane"]=="ARTICLE":
                r["answer"] = inv["article"]
        self.a["context"]["inventory"] = P.inventory_digest(self.a["inventory"])
        self.a["context"]["comparison"] = P.observation_digest(self.o)
        p = B.prepare(self.a,self.o,cross_lane=True)
        self.assertEqual(len(p["cases"]),4)
        self.assertEqual(sum(x["scope"]=="BOTH" for x in p["cases"]),2)

    def test_literal_report_order_and_types_are_not_coalesced(self):
        selected = [x for x in self.o if x["pair"]=="h4-2"]
        for r in selected:
            r["new"]["errors"] = [dict(r["new"]["errors"][0], marker=t) for t in [True,1]]
        selected[1]["new"]["errors"].reverse()
        self.a["context"]["comparison"] = P.observation_digest(self.o)
        self.assertEqual(len(B.prepare(self.a,self.o,cross_lane=True)["cases"]),3)
        with self.assertRaises(ValueError):
            self.expand()

    def test_shared_controls_are_explicit_and_failure_is_preserved(self):
        self.sheets[0]["entries"][0]["components"][0]["controls_pass"]=False
        rows = self.expand()
        a = dict(self.a, active_attestations=[P.sha(x) for x in rows])  # synthetic evaluator only
        d = P.evaluate(a, self.o, rows)
        self.assertEqual((d["decision"],d["unknown"],d["report_unknown"]),("UNKNOWN",6,6))
        self.sheets[0]["entries"][0]["components"][0]["controls_pass"] = None
        with self.assertRaises(ValueError):
            self.expand()

    def test_dissent_not_overruled(self):
        self.sheets[1]["entries"][0]["whole_verdict"]="regression"
        rows = self.expand()
        a = dict(self.a, active_attestations=[P.sha(x) for x in rows])  # synthetic evaluator only
        d = P.evaluate(a,self.o,rows)
        self.assertEqual((d["decision"],d["regression"],d["report_regression"]),
                         ("REGRESSION",0,6))

    def test_stale_authority_and_plan_data(self):
        self.a["gates"]["artifacts"]=False
        with self.assertRaises(ValueError):
            self.expand()
        self.a["gates"]["artifacts"]=True
        self.plan["counts"]["cases"]=True  # bool != 1 in canonical JSON
        with self.assertRaises(ValueError):
            self.expand()

    def test_missing_material_and_wrong_bytes_and_ambiguous_proof(self):
        for data in (b"", b"not that original", None, REFS["ctl"].encode()):
            store = dict(STORE); store[REFS["ctl"]] = data
            with self.assertRaises(ValueError):
                self.expand(store)
        store=dict(STORE); del store[REFS["whole-A"]]
        with self.assertRaises(ValueError):
            self.expand(store)
        for ref in [REFS["whole-A"],REFS["A-0"],REFS["ctl"]]:
            self.sheets[1]["entries"][0]["whole_evidence"]=ref
            with self.assertRaises(ValueError):
                self.expand()

    def test_no_mutation_and_detached_projections(self):
        snapshot = deepcopy([self.a,self.o,self.plan,self.sheets])
        rows=self.expand()
        rows[0]["components"][0]["verdict"]="unknown"
        self.assertEqual(snapshot,[self.a,self.o,self.plan,self.sheets])
        self.assertTrue(all(x["components"][0]["verdict"]=="intended" for x in rows[1:]))

    def test_bad_strict_coverage_cannot_prepare_review(self):
        for attrs in (dict(complete=False),dict(rc=2)):
            a=deepcopy(self.a)
            a["strict"].update(attrs)
            self.assertTrue(P.evaluate(a,self.o,[])["valid"])  # policy veto is not complete coverage
            with self.assertRaises(ValueError):
                B.prepare(a,self.o)

    def test_one_changed_lane_never_displays_both(self):
        for r in self.o:
            if r["pair"].startswith("h4-") and r["lane"]=="ARTICLE":
                r["new"]=deepcopy(r["old"])
        self.a["context"]["comparison"]=P.observation_digest(self.o)
        c,=B.prepare(self.a,self.o,cross_lane=True)["cases"]
        self.assertEqual((c["scope"],{m["lane"] for m in c["members"]}),("RAW",{"RAW"}))

    def test_crossed_counterparts_do_not_prove_interchangeable_scopes(self):
        # P and Q have equal RAW/ARTICLE text but opposite report outcomes:
        # P.RAW == Q.ARTICLE alone is not enough to permit an inter-lane review.
        for r in self.o:
            if ((r["pair"]=="h4-0" and r["lane"]=="ARTICLE") or
                (r["pair"]=="h4-1" and r["lane"]=="RAW")):
                r["new"]["extra"]="different report"
        self.a["context"]["comparison"]=P.observation_digest(self.o)
        cases=B.prepare(self.a,self.o,cross_lane=True)["cases"]
        for c in cases:
            if any(m["pair"] in ("h4-0","h4-1") for m in c["members"]):
                self.assertNotEqual(c["scope"],"BOTH")
                self.assertEqual({m["lane"] for m in c["members"]},{c["scope"]})

    def test_zero_delta_no_reviews(self):
        for r in self.o:
            r["new"]=deepcopy(r["old"])
        self.a["context"]["comparison"]=P.observation_digest(self.o)
        self.a["strict"]["rc"]=0
        p=B.prepare(self.a,self.o)
        rows=B.expand(self.a,self.o,p,[],{})
        self.assertEqual(rows,[])
        self.assertEqual(P.evaluate(self.a,self.o,rows)["decision"],"PASS_NO_DELTA")

    def test_cli_parser_and_dispatch_in_memory(self):
        files={"a":self.a,"o":self.o}
        def create(name,val):
            if name in files:
                raise FileExistsError
            files[name]=val
        with patch.object(B,"_load",side_effect=files.__getitem__), \
             patch.object(B,"_private_output",side_effect=create), \
             patch.object(B,"_reader",return_value=STORE):
            self.assertEqual(B.main(["prepare","a","o","p","--cross-lane"]),0)
            self.assertEqual(B.main(["worksheet","p","Alice","blank"]),0)
            files["s1"],files["s2"]=completed(files["p"])
            self.assertEqual(B.main(["expand","a","o","p","s1","s2","store","rows"]),0)
            self.assertEqual(files["rows"],legacy_reference(self.a,self.o))
            self.assertEqual(B.main(["expand","a","o","p","blank","s2","store","bad"]),2)
            self.assertNotIn("bad",files)
            self.assertEqual(B.main(["worksheet","p","Bob","blank"]),2)

if __name__=="__main__":
    unittest.main()
