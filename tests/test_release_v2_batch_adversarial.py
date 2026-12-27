"""Independent, synthetic contract checks for the offline batch preparation helper.

All inputs are invented and in memory. No private witnesses, live evidence,
signatures, credentials or protected admission are used. For the legacy
evaluator's pure-function tests, the test harness computes its synthetic active ID
set from an independent legacy-row oracle, never from the batch tool's output.
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import release_v2 as v
    import release_v2_batch as batch
finally:
    sys.path.pop(0)


def token(*description):
    """Fictional test labels only; not proof of anything outside this test."""
    return v.sha(["unit-test-only", *description])


def finding(d):
    return {"kind": "change", "what": "number", "detail": d}


def report():
    return {"counts": {f: 0 for f in sorted(v.COUNT_FIELDS)},
            "service": [], "checks": [], "errors": []}


def duplicate_delta():
    before, after = report(), report()
    after["errors"] = [finding("synthetic occurrence")] * 2
    return before, after


def world():
    """Two exact RAW duplicates in h4; the other three cohorts are unchanged."""
    inv, obs = [], []
    for pair, cohort in (("one", "h4"), ("two", "h4"), ("three", "h5"),
                         ("four", "leap"), ("five", "other")):
        ir = {"pair": pair, "cohort": cohort,
              **{k: token(k) for k in ("source", "raw", "article", "notes")}}
        inv.append(ir)
        for lane in ("RAW", "ARTICLE"):
            before, after = duplicate_delta() if cohort == "h4" and lane == "RAW" else (report(), report())
            obs.append({"pair": pair, "lane": lane, "source": ir["source"],
                        "answer": ir[lane.lower()], "notes": ir["notes"],
                        "old": before, "new": after})
    ctx = {"policy": v.POLICY_VERSION, "policy_sha": token("policy"),
           "base": "3" * 40, "candidate": "4" * 40, "run": 111, "attempt": 1,
           "protected_run": 112, "manifest": token("manifest"), "artifact": token("artifact"),
           "splitter": token("splitter"), "inventory": "", "comparison": ""}
    a = {"context": ctx, "policy_approved": True, "inventory": inv,
         "strict": {"rc": 1, "properties_failures": 0, "complete": True,
                    "raw_pairs": 5, "article_pairs": 5},
         "reviewers": ["test-A", "test-B"], "authors": ["test-author"],
         "criteria": {"test-rule": token("test-rule")},
         "gates": dict.fromkeys(v.REQUIRED_GATES, True), "active_attestations": []}
    rebind(a, obs)
    return a, obs


def rebind(a, obs):
    a["context"]["inventory"] = v.inventory_digest(a["inventory"])
    a["context"]["comparison"] = v.observation_digest(obs)


def row_for(obs, pair, lane="RAW"):
    return next(x for x in obs if x["pair"] == pair and x["lane"] == lane)


def change_input(a, obs, pair, field, new):
    ir = next(x for x in a["inventory"] if x["pair"] == pair)
    ir[field] = new
    for r in obs:
        if r["pair"] == pair:
            if field in ("source", "notes"):
                r[field] = new
            elif field == r["lane"].lower():
                r["answer"] = new
    rebind(a, obs)


def review_item(a, who, cid):
    return {"id": cid, "verdict": "intended", "reason": "true_semantic_detection",
            "criterion": "test-rule", "criterion_sha": a["criteria"]["test-rule"],
            "evidence": token(who, cid, "fictional-evidence"),
            "controls": token(who, cid, "fictional-controls"), "controls_pass": True,
            "related": None}


def legacy_oracle(a, obs):
    """Create independently expected duplicate-case draft rows, not a release."""
    rows = []
    for o in obs:
        ids = v.components(o["old"], o["new"])
        if not ids:
            continue
        ir = next(i for i in a["inventory"] if i["pair"] == o["pair"])
        for who in a["reviewers"]:
            rows.append({"pair": o["pair"], "lane": o["lane"], "binding": v.report_binding(a["context"], ir, o),
                         "reviewer": who, "whole_verdict": "intended",
                         "whole_evidence": token(who, "whole"), "scope_clear": True,
                         "note_evidence_complete": True, "components": [review_item(a, who, cid) for cid in ids]})
    return rows


class ConservativePartition(unittest.TestCase):
    def groups(self, a, o, **options):
        p = batch.prepare(a, o, **options)
        groups = [frozenset((m["pair"], m["lane"]) for m in case["members"]) for case in p["cases"]]
        # A set-only yes/no test cannot catch an omitted or duplicated report.
        expected = [(r["pair"], r["lane"]) for r in o if v.components(r["old"], r["new"])]
        actual = [(m["pair"], m["lane"]) for c in p["cases"] for m in c["members"]]
        self.assertCountEqual(actual, expected)
        for c in p["cases"]:
            for m in c["members"]:
                ir = next(x for x in a["inventory"] if x["pair"] == m["pair"])
                ob = row_for(o, m["pair"], m["lane"])
                self.assertEqual(m["binding"], v.report_binding(a["context"], ir, ob))
                self.assertCountEqual([r["id"] for r in c["occurrences"]], v.components(ob["old"], ob["new"]))
        return groups

    def test_exact_dedup_preserves_every_duplicate_occurrence(self):
        a, o = world()
        self.assertEqual(self.groups(a, o), [{("one", "RAW"), ("two", "RAW")}])

    def test_one_distinguishing_input_blocks_merge(self):
        for k in ("source", "raw", "article", "notes", "cohort"):
            with self.subTest(k=k):
                a, o = world()
                change_input(a, o, "two", k, "h5" if k == "cohort" else token("near", k))
                self.assertCountEqual(self.groups(a,o), [{("one", "RAW")}, {("two", "RAW")}])

    def test_full_old_and_new_including_untouched_fields(self):
        for side in ("old", "new", "both"):
            for kind in ("type", "presence", "service-order", "text"):
                with self.subTest(side=side, difference=kind):
                    a, o = world()
                    r1, r2 = row_for(o, "one"), row_for(o, "two")
                    for name in (("old", "new") if side == "both" else (side,)):
                        left, right = r1[name], r2[name]
                        if kind == "type":
                            left["extra"], right["extra"] = 1, True
                        if kind == "presence":
                            left["extra"] = None
                        if kind == "service-order":
                            left["service"] = [finding("x"), finding("y")]
                            right["service"] = list(reversed(left["service"]))
                        if kind == "text":
                            left["extra"], right["extra"] = "\u00e9", "e\u0301"
                    rebind(a, o)
                    self.assertCountEqual(self.groups(a, o), [{("one", "RAW")}, {("two", "RAW")}])

    def test_observation_pin_normalizes_diagnostic_order_but_plan_does_not(self):
        a, o = world()
        for pair in ("one", "two"):
            r = row_for(o, pair)
            r["new"]["errors"] = [finding("first"), finding("second")]
        rebind(a,o)
        pin = a["context"]["comparison"]
        row_for(o,"two")["new"]["errors"].reverse()
        # This permutation still passes the old unordered multiset pin.
        self.assertEqual(v.observation_digest(o), pin)
        self.assertCountEqual(self.groups(a,o), [{("one","RAW")},{("two","RAW")}])

    def test_lane_only_by_optin_and_identical_answers(self):
        a, o = world()
        # Add a changed ARTICLE for each of the two duplicate pairs.
        for p in ("one", "two"):
            art = row_for(o, p, "ARTICLE")
            art["old"], art["new"] = duplicate_delta()
        rebind(a, o)
        expected = [{(p, lane) for p in ("one", "two")} for lane in ("RAW", "ARTICLE")]
        self.assertCountEqual(self.groups(a, o), expected)
        self.assertCountEqual(self.groups(a, o, cross_lane=True), expected)
        for p in ("one", "two"):
            change_input(a, o, p, "article", token("raw"))
        self.assertCountEqual(self.groups(a, o), expected)
        self.assertEqual(self.groups(a, o, cross_lane=True), [set.union(*expected)])

    def test_no_cross_pair_crossover_when_own_lane_witnesses_differ(self):
        a,o = world()
        for pair in ("one","two"):
            change_input(a,o,pair,"article",token("raw"))
        # RAW-one and ARTICLE-two are literally equal. The counterpart of
        # each is a different report view; even an opt-in cannot merge them.
        for pair, close_lane in (("one","RAW"),("two","ARTICLE")):
            for lane in ("RAW","ARTICLE"):
                r = row_for(o,pair,lane)
                r["new"]["errors"] = ([finding("x"), finding("y")] if lane == close_lane
                                      else [finding("y"), finding("x")])
        rebind(a,o)
        p = batch.prepare(a,o,cross_lane=True)
        self.assertCountEqual(self.groups(a,o,cross_lane=True),
                              [{(pair,lane)} for pair in ("one","two") for lane in ("RAW","ARTICLE")])
        for c in p["cases"]:
            self.assertEqual(c["scope"],c["members"][0]["lane"])

    def test_only_one_changed_lane_with_identical_input_stays_single_scope(self):
        a,o = world()
        for pair in ("one","two"):
            change_input(a,o,pair,"article",token("raw"))
        p = batch.prepare(a,o,cross_lane=True)
        (case,) = p["cases"]
        self.assertEqual(case["scope"],"RAW")
        self.assertCountEqual(self.groups(a,o,cross_lane=True),[{("one","RAW"),("two","RAW")}])

    def test_never_strip_original_active_reviews_to_start_fresh(self):
        a,o = world()
        a["active_attestations"] = [token("fictional-existing-active-receipt")]
        before = copy.deepcopy(a)
        with self.assertRaises(ValueError):
            batch.prepare(a,o)
        self.assertEqual(a,before)

    def test_incomplete_or_unusable_comparison_not_ready_for_review(self):
        for key,value in (("complete",False),("rc",2)):
            with self.subTest(key=key):
                a,o = world()
                a["strict"][key] = value
                with self.assertRaises(ValueError):
                    batch.prepare(a,o)

    def test_stale_missing_duplicate_wrong_input_witness_is_rejected(self):
        for failure in ("stale", "missing", "duplicate", "answer", "notes"):
            with self.subTest(failure=failure):
                a, o = world()
                if failure == "stale":
                    row_for(o, "two")["old"]["stale"] = True
                elif failure == "missing":
                    o.pop()
                    rebind(a, o)
                elif failure == "duplicate":
                    o[-1] = copy.deepcopy(o[-2])
                    rebind(a, o)
                else:
                    row_for(o, "one")[failure] = token("not-in-inventory")
                    rebind(a, o)
                with self.assertRaises(ValueError):
                    batch.prepare(a, o)


class ExplicitCoverage(unittest.TestCase):
    def test_blank_worksheet_has_no_preselected_decisions(self):
        a, o = world()
        p = batch.prepare(a, o)
        form = batch.worksheet(p, "test-A")
        (entry,) = form["entries"]
        self.assertEqual(entry["reviewed_members"], [])
        for key in ("whole_verdict", "whole_evidence", "scope_clear", "note_evidence_complete"):
            self.assertIsNone(entry[key], key)
        self.assertEqual(len(entry["components"]), 2)
        for component in entry["components"]:
            self.assertTrue(all(x is None for k, x in component.items() if k != "id"))

    def test_tampering_with_complete_plan_cannot_drop_reports(self):
        a, o, plan, sheets, art = complete()
        for mutation in ("whole-case", "member", "occurrence", "wrong-scope", "foreign-binding", "snapshot"):
            with self.subTest(mutation=mutation):
                p = copy.deepcopy(plan)
                if mutation == "whole-case":
                    p["cases"].clear()
                elif mutation == "member":
                    p["cases"][0]["members"].pop()
                elif mutation == "occurrence":
                    p["cases"][0]["occurrences"].pop()
                elif mutation == "wrong-scope":
                    p["cases"][0]["scope"] = "ARTICLE"
                elif mutation == "foreign-binding":
                    p["cases"][0]["members"][0]["binding"] = token("foreign")
                else:
                    p["snapshot"] = token("stale")
                with self.assertRaises(ValueError):
                    batch.expand(a, o, p, sheets, art)

    def test_stale_plan_after_real_input_changes(self):
        for mutation in ("context", "other-answer", "criteria", "observation"):
            with self.subTest(mutation=mutation):
                a, o, p, sheets, art = complete()
                if mutation == "context":
                    a["context"]["protected_run"] += 1
                elif mutation == "other-answer":
                    change_input(a, o, "two", "article", token("stale-article"))
                elif mutation == "criteria":
                    a["criteria"]["test-rule"] = token("revised-criterion")
                else:
                    row_for(o, "one")["new"]["x"] = [1]
                    rebind(a, o)
                with self.assertRaises(ValueError):
                    batch.expand(a,o,p,sheets,art)

    def test_no_automatic_coverage_or_fill(self):
        for mutation in ("all-rows", "member", "member-twice", "injected-member", "wrong-binding",
                         "same-case-twice", "component", "component-twice", "missing-controls",
                         "missing-pass", "missing-scope", "missing-reviewer", "same-reviewer", "author"):
            with self.subTest(mutation=mutation):
                a, o, p, sheets, art = complete()
                s = sheets[0]
                ent = s["entries"][0]
                m = ent["reviewed_members"]
                c = ent["components"]
                if mutation == "all-rows":
                    s["entries"] = []
                elif mutation == "member":
                    m.pop()
                elif mutation == "member-twice":
                    m.append(copy.deepcopy(m[0]))
                elif mutation == "injected-member":
                    m[0]["pair"] = "three"
                elif mutation == "wrong-binding":
                    m[0]["binding"] = token("not-a-binding")
                elif mutation == "same-case-twice":
                    s["entries"].append(copy.deepcopy(ent))
                elif mutation == "component":
                    c.pop()
                elif mutation == "component-twice":
                    c[1] = copy.deepcopy(c[0])
                elif mutation == "missing-controls":
                    del c[0]["controls"]
                elif mutation == "missing-pass":
                    del c[0]["controls_pass"]
                elif mutation == "missing-scope":
                    del ent["scope_clear"]
                elif mutation == "missing-reviewer":
                    sheets.pop()
                elif mutation == "same-reviewer":
                    sheets[0] = copy.deepcopy(sheets[1])
                else:
                    s["reviewer"] = a["authors"][0]
                with self.assertRaises(ValueError):
                    batch.expand(a,o,p,sheets,art)

    def test_lane_mix_requires_review_of_both_lanes(self):
        a, o = world()
        for pair in ("one", "two"):
            change_input(a, o, pair, "article", token("raw"))
            art_row = row_for(o, pair, "ARTICLE")
            art_row["old"], art_row["new"] = duplicate_delta()
        rebind(a, o)
        a, o, p, sheets, art = complete(a,o,cross_lane=True)
        ent = sheets[0]["entries"][0]
        ent["reviewed_members"] = [m for m in ent["reviewed_members"] if m["lane"] == "RAW"]
        with self.assertRaises(ValueError):
            batch.expand(a,o,p,sheets,art)


def specimen(artifacts, *description):
    # Construct conspicuously synthetic bytes for API tests, not real evidence.
    key = token(*description)
    artifacts[key] = v.canonical(["unit-test-only", *description])
    return key


def fill(a, entry, who, artifacts, suffix=()):
    entry.update(whole_verdict="intended",
                 whole_evidence=specimen(artifacts, who, *suffix, "whole"),
                 scope_clear=True, note_evidence_complete=True)
    for comp in entry["components"]:
        cid = comp["id"]
        comp.update(review_item(a, who, cid))
        comp["evidence"] = specimen(artifacts, who, *suffix, cid, "fictional-evidence")
        comp["controls"] = specimen(artifacts, who, *suffix, cid, "fictional-controls")
        comp["controls_pass"] = True


def complete(a=None, obs=None, **options):
    if a is None:
        a, obs = world()
    plan = batch.prepare(a, obs, **options)
    sheets, artifacts = [], {}
    for who in a["reviewers"]:
        sheet = batch.worksheet(plan, who)
        cases = {c["id"]: c for c in plan["cases"]}
        for ent in sheet["entries"]:
            c = cases[ent["case"]]
            ent["reviewed_members"] = copy.deepcopy(c["members"])
            fill(a, ent, who, artifacts)
        sheets.append(sheet)
    return a, obs, plan, sheets, artifacts


def as_row_set(rows):
    return sorted(rows, key=lambda r: (r["pair"], r["lane"], r["reviewer"]))


def with_synthetic_active(a, oracle_rows, obs, candidate_rows):
    """Exercise *unchanged* pure evaluator, not protected authentication."""
    policy_fixture = copy.deepcopy(a)
    policy_fixture["active_attestations"] = [v.sha(r) for r in oracle_rows]
    return v.evaluate(policy_fixture, obs, candidate_rows)


class AdversarialExpansion(unittest.TestCase):
    def test_independent_legacy_oracle_exact_reduction_and_no_authentication(self):
        a,o,p,ss,art = complete()
        original = copy.deepcopy((a,o,p,ss,art))
        oracle = legacy_oracle(a,o)
        rows = batch.expand(a,o,p,ss,art)
        self.assertEqual(as_row_set(rows), as_row_set(oracle))
        self.assertEqual((a,o,p,ss,art), original, "preparation changed inputs")
        self.assertEqual(a["active_attestations"], [])
        self.assertFalse(v.evaluate(a,o,rows)["admitted"])
        self.assertEqual(len(ss[0]["entries"])+len(ss[1]["entries"]), 2)
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum(len(r["components"]) for r in rows), 8)
        self.assertEqual(sum(len(e["components"]) for s in ss for e in s["entries"]), 4)
        counters = p["counts"]
        for k, n in (("changed_reports",2), ("changed_components",4), ("cases",1),
                     ("case_components",2), ("legacy_whole_judgments",4),
                     ("batch_whole_judgments",2), ("legacy_component_judgments",8),
                     ("batch_component_judgments",4)):
            self.assertEqual(counters[k], n, k)
        result = with_synthetic_active(a, oracle, o, rows)
        self.assertEqual(result["decision"], "PASS_INTENDED_DELTA", result)
        self.assertEqual(result["report_intended"],2)
        self.assertEqual(result["intended"],4)

    def test_fabricated_missing_aliased_or_substituted_artifacts(self):
        for kind in ("whole-missing", "controls-missing", "controls-empty", "relabel",
                     "reviewer-evidence", "reviewer-whole",
                     "component-slot", "role", "role-within-reviewer"):
            with self.subTest(kind=kind):
                a,o,p,ss,art = complete()
                x, y = (s["entries"][0] for s in ss)
                if kind == "whole-missing":
                    art.pop(x["whole_evidence"])
                elif kind == "controls-missing":
                    art.pop(x["components"][0]["controls"])
                elif kind == "controls-empty":
                    art[x["components"][0]["controls"]] = b""
                elif kind == "relabel":
                    art[y["whole_evidence"]] = art[x["whole_evidence"]]
                elif kind == "reviewer-evidence":
                    x["components"][0]["evidence"] = y["components"][0]["evidence"]
                elif kind == "reviewer-whole":
                    x["whole_evidence"] = y["whole_evidence"]
                elif kind == "component-slot":
                    x["components"][0]["evidence"] = x["components"][1]["evidence"]
                elif kind == "role":
                    x["whole_evidence"] = y["components"][0]["controls"]
                else:
                    x["components"][0]["controls"] = x["components"][0]["evidence"]
                with self.assertRaises(ValueError):
                    batch.expand(a,o,p,ss,art)

    def test_common_explicit_controls_are_not_independent_review_evidence(self):
        a,o,p,ss,art = complete()
        shared = specimen(art, "common-controls")
        oracle = legacy_oracle(a,o)
        for row in oracle:
            for item in row["components"]:
                item["controls"] = shared
        for sheet in ss:
            for item in sheet["entries"][0]["components"]:
                item["controls"] = shared
        out = batch.expand(a,o,p,ss,art)
        self.assertEqual(as_row_set(out),as_row_set(oracle))
        self.assertEqual(with_synthetic_active(a,oracle,o,out)["decision"], "PASS_INTENDED_DELTA")
        # Reusing control material never supplies the independent human vote.
        sheet["entries"][0]["components"][0]["controls_pass"] = None
        with self.assertRaises(ValueError):
            batch.expand(a,o,p,ss,art)

    def test_subentries_reject_shared_evidence_and_preserve_local_dissent(self):
        a,o,p,ss,art = complete()
        oracle = legacy_oracle(a,o)
        reviewer = ss[0]["reviewer"]
        ent = ss[0]["entries"][0]
        ent2 = copy.deepcopy(ent)
        ent2["reviewed_members"] = [ent["reviewed_members"].pop()]
        ss[0]["entries"].append(ent2)
        # Splitting the packet into independent judgments cannot manufacture
        # another independent evidence slot by reusing the old document.
        with self.assertRaises(ValueError):
            batch.expand(a,o,p,ss,art)
        fill(a, ent2, reviewer, art, suffix=("review-on-second-member",))
        ent2["whole_verdict"] = "regression"
        ent2["components"][0].update(verdict="regression",reason="candidate_false_alarm")
        # Manually map the explicit local judgment to exactly its legacy row.
        (member,) = ent2["reviewed_members"]
        (expected,) = [r for r in oracle if r["pair"]==member["pair"] and r["lane"]==member["lane"]
                       and r["reviewer"]==reviewer]
        expected.update(whole_verdict="regression",whole_evidence=ent2["whole_evidence"],
                        components=copy.deepcopy(ent2["components"]))
        rows = batch.expand(a,o,p,ss,art)
        self.assertEqual(as_row_set(rows),as_row_set(oracle))
        result = with_synthetic_active(a,oracle,o,rows)
        self.assertEqual(result["decision"],"REGRESSION",result)
        self.assertEqual((result["regression"],result["report_regression"],result["report_intended"]),(1,1,1))
        self.assertFalse(with_synthetic_active(a,oracle,o,[r for r in rows if r != expected])["valid"])

    def test_failed_controls_and_unclear_note_scope_are_not_filled(self):
        for key in ("scope_clear", "note_evidence_complete", "controls_pass"):
            with self.subTest(key=key):
                a,o,p,ss,art = complete()
                who = ss[0]["reviewer"]
                entry = ss[0]["entries"][0]
                obj = entry["components"][0] if key == "controls_pass" else entry
                obj[key] = False
                oracle = legacy_oracle(a,o)
                for row in oracle:
                    if row["reviewer"] == who:
                        target = row["components"][0] if key == "controls_pass" else row
                        target[key] = False
                rows = batch.expand(a,o,p,ss,art)
                self.assertEqual(as_row_set(rows),as_row_set(oracle))
                result = with_synthetic_active(a,oracle,o,rows)
                self.assertEqual(result["decision"],"UNKNOWN",result)

    def test_replacement_occurrence_mapping_not_defaulted_or_reused(self):
        a,o = world()
        for pair in ("one", "two"):
            ob = row_for(o,pair)
            ob["old"]["errors"] = [finding("synthetic replaced occurrence")] * 2
        rebind(a,o)
        a,o,p,ss,art = complete(a,o)
        (case,) = p["cases"]
        parts = v._component_records(case["old"],case["new"])
        minus = sorted(cid for cid,r in parts.items() if r["sign"]=="-")
        plus = sorted(cid for cid,r in parts.items() if r["sign"]=="+")
        self.assertEqual((len(minus),len(plus)), (2,2))
        for sh in ss:
            entry = sh["entries"][0]
            by_id = {r["id"]:r for r in entry["components"]}
            for old, new in zip(minus,plus):
                by_id[old].update(reason="verified_replacement",related=new)
        oracle = legacy_oracle(a,o)
        for row in oracle:
            for item in row["components"]:
                if item["id"] in minus:
                    item.update(reason="verified_replacement",related=plus[minus.index(item["id"])])
        valid = batch.expand(a,o,p,ss,art)
        self.assertEqual(as_row_set(valid),as_row_set(oracle))
        self.assertEqual(with_synthetic_active(a,oracle,o,valid)["decision"],"PASS_INTENDED_DELTA")
        for hostile in (None, minus[0], plus[0], token("foreign")):
            with self.subTest(target=hostile):
                sheets = copy.deepcopy(ss)
                for sh in sheets:
                    vote = next(x for x in sh["entries"][0]["components"] if x["id"]==minus[1])
                    vote["related"] = hostile
                # The helper should fail validation; even if it exports an
                # untrusted draft, the untouched evaluator must never admit it.
                try:
                    rows = batch.expand(a,o,p,sheets,art)
                except ValueError:
                    continue
                bad_oracle = copy.deepcopy(oracle)
                for row in bad_oracle:
                    next(x for x in row["components"] if x["id"]==minus[1])["related"] = hostile
                self.assertEqual(as_row_set(rows),as_row_set(bad_oracle))
                self.assertFalse(with_synthetic_active(a,bad_oracle,o,rows)["admitted"])
