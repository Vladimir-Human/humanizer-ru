"""Synthetic in-memory controls for release_v2; no real protected inputs."""
from copy import deepcopy
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import release_v2 as P
finally:
    sys.path.pop(0)


def row(detail):
    return {"kind": "lost", "what": "number", "detail": detail}


def report(errors=(), checks=(), **extra):
    r = {"errors": list(errors), "checks": list(checks), "service": [],
         "counts": {k: int(k == "number") for k in P.COUNT_FIELDS}}
    r.update(extra)
    return r


def refresh(authority, observations, reviews):
    """Fixture ONLY: simulate external authentication of supplied review records.
    Never use this function with real data; the actual trust adapter is independent.
    The caller must explicitly recompute the comparison witness for new observations.
    """
    authority["active_attestations"] = [P.sha(r) for r in reviews]


def approvals(authority, observations):
    out = []
    inv = {r["pair"]: r for r in authority["inventory"]}
    for obs in observations:
        records = P._component_records(obs["old"], obs["new"])
        if not records:
            continue
        for reviewer in ("reviewer-a", "reviewer-b"):
            items = []
            for cid, d in records.items():
                reason, related = "verified_other_field_correction", None
                if d["channel"] != "field":
                    if d["sign"] == "+":
                        reason = ("true_semantic_detection" if d["channel"] == "errors"
                                  else "supported_manual_check")
                    else:
                        targets = [x for x, part in records.items()
                                   if part["channel"] == d["channel"] and part["sign"] == "+"]
                        if d["survives"]:
                            reason = "verified_duplicate_removed"
                        elif targets:
                            reason, related = "verified_replacement", targets[0]
                        else:
                            reason = "prior_false_alarm_removed"
                items.append({"id": cid, "verdict": "intended", "reason": reason,
                              "criterion": "fixture-rule",
                              "criterion_sha": authority["criteria"]["fixture-rule"],
                              "related": related,
                              "evidence": P.sha(["fixture-component-review", reviewer,
                                                 obs["pair"], obs["lane"], cid]),
                              "controls": P.sha(["fixture-controls", reviewer, cid]),
                              "controls_pass": True})
            out.append({"pair": obs["pair"], "lane": obs["lane"],
                        "binding": P.report_binding(authority["context"], inv[obs["pair"]], obs),
                        "reviewer": reviewer, "whole_verdict": "intended",
                        "whole_evidence": P.sha(["fixture-whole", reviewer, obs["pair"], obs["lane"]]),
                        "scope_clear": True, "note_evidence_complete": True,
                        "components": items})
    return out


def fixture(mode="changed"):
    inventory, obs = [], []
    for cohort in sorted(P.COHORTS):
        i = "fixture-" + cohort
        base = {"pair": i, "cohort": cohort,
                "source": P.sha(["dummy-source", i]), "raw": P.sha(["dummy-raw", i]),
                "article": P.sha(["dummy-article", i]), "notes": P.sha(["dummy-notes", i])}
        inventory.append(base)
        for lane in P.LANES:
            r = {"pair": i, "lane": lane, "source": base["source"],
                 "answer": base[lane.lower()], "notes": base["notes"],
                 "old": report(), "new": report()}
            if mode == "changed" and (cohort, lane) == ("other", "ARTICLE"):
                r["new"] = report(errors=[row("fictional-new-detection")])
            if mode == "changed" and (cohort, lane) == ("h4", "RAW"):
                r["old"] = report(errors=[row("fictional-old")], receipt_hint=1)
                r["new"] = report(errors=[row("fictional-replacement")], receipt_hint=True)
            if mode == "duplicate" and (cohort, lane) == ("other", "ARTICLE"):
                r["old"] = report(errors=[row("fictional-duplicate")] * 2)
                r["new"] = report(errors=[row("fictional-duplicate")])
            obs.append(r)
    ctx = {"policy": P.POLICY_VERSION, "policy_sha": "1" * 64,
           "base": "2" * 40, "candidate": "3" * 40, "artifact": "4" * 64,
           "manifest": "5" * 64, "splitter": "6" * 64,
           "run": 10, "protected_run": 11, "attempt": 1,
           "inventory": P.inventory_digest(inventory),
           "comparison": P.observation_digest(obs)}
    authority = {"context": ctx, "policy_approved": True, "inventory": inventory,
                 "gates": {k: True for k in P.REQUIRED_GATES},
                 "strict": {"rc": 0 if mode == "none" else 1, "properties_failures": 0,
                            "complete": True, "raw_pairs": len(inventory),
                            "article_pairs": len(inventory)},
                 "authors": ["fixture-author"], "reviewers": ["reviewer-a", "reviewer-b"],
                 "criteria": {"fixture-rule": "7" * 64}, "active_attestations": []}
    reviews = approvals(authority, obs)
    refresh(authority, obs, reviews)
    return authority, obs, reviews


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.a, self.o, self.r = fixture()

    def decision(self, sign=True):
        if sign:
            refresh(self.a, self.o, self.r)
        return P.evaluate(self.a, self.o, self.r)

    def test_verified_nonzero_and_strict_result_preserved(self):
        d = self.decision()
        self.assertTrue(d["valid"])
        self.assertTrue(d["admitted"])
        self.assertEqual((d["strict_rc"], d["decision"], d["changed_reports"], d["intended"],
                          d["report_intended"]), (1, "PASS_INTENDED_DELTA", 2, 4, 2))

    def test_zero_delta_no_reviewer_receipts(self):
        a, o, r = fixture("none")
        self.assertEqual(r, [])
        d = P.evaluate(a, o, r)
        self.assertTrue(d["admitted"])
        self.assertEqual((d["strict_rc"], d["decision"]), (0, "PASS_NO_DELTA"))

    def test_property_failures_and_all_mandatory_gates_veto(self):
        for name in P.REQUIRED_GATES:
            with self.subTest(gate=name):
                self.a["gates"][name] = False
                self.assertFalse(self.decision()["admitted"])
                self.a["gates"][name] = True
        self.a["policy_approved"] = False
        self.assertFalse(self.decision()["admitted"])
        self.a["policy_approved"] = True
        self.a["strict"]["properties_failures"] = 1
        self.assertFalse(self.decision()["admitted"])

    def test_exit_two_incomplete_and_false_exit_code(self):
        self.a["strict"]["rc"] = 2
        self.assertFalse(self.decision()["admitted"])
        self.a["strict"]["rc"] = 1
        self.a["strict"]["complete"] = False
        self.assertFalse(self.decision()["admitted"])
        self.a["strict"]["rc"] = 0
        self.assertFalse(self.decision()["valid"])
        a, o, r = fixture("none")
        a["strict"]["rc"] = 1
        self.assertFalse(P.evaluate(a, o, r)["valid"])

    def test_missing_entire_report_review_and_missing_component(self):
        saved = deepcopy(self.r)
        self.r = [r for r in self.r if r["pair"] != "fixture-h4"]
        self.assertEqual(self.decision()["decision"], "UNKNOWN")
        self.r = saved
        self.r[0]["components"].pop()
        self.assertFalse(self.decision()["valid"])

    def test_regression_disposition_and_whole_report_contradiction(self):
        c = self.r[0]["components"][0]
        c.update(verdict="regression", reason="candidate_false_alarm", related=None)
        self.assertEqual(self.decision()["decision"], "REGRESSION")
        self.a, self.o, self.r = fixture()
        self.r[0]["whole_verdict"] = "regression"
        d = self.decision()
        self.assertEqual((d["decision"], d["regression"], d["report_regression"]),
                         ("REGRESSION", 0, 1))

    def test_clear_scope_and_note_evidence_indispensable(self):
        for flag in ("scope_clear", "note_evidence_complete"):
            with self.subTest(flag=flag):
                self.r[0][flag] = False
                self.assertEqual(self.decision()["decision"], "UNKNOWN")
                self.r[0][flag] = True
        self.r[0]["whole_verdict"] = "unknown"
        self.assertEqual(self.decision()["decision"], "UNKNOWN")

    def test_candidate_false_alarm_cannot_be_intended_scope_notice(self):
        for r in self.r:
            if r["pair"] == "fixture-other":
                r["components"][0]["reason"] = "verified_scope_notice"
        self.assertFalse(self.decision()["valid"])

    def test_duplicate_with_survivor_and_false_duplicate(self):
        a, o, r = fixture("duplicate")
        self.assertTrue(P.evaluate(a, o, r)["admitted"])
        # In fixture 'changed' the removed error does not have identical survivor.
        for r in self.r:
            for c in r["components"]:
                if c["reason"] == "verified_replacement":
                    c.update(reason="verified_duplicate_removed", related=None)
        self.assertFalse(self.decision()["valid"])

    def test_replacement_must_link_existing_added_same_channel(self):
        for r in self.r:
            for c in r["components"]:
                if c["reason"] == "verified_replacement":
                    c["related"] = c["id"]  # missing old finding cannot link to itself
        self.assertFalse(self.decision()["valid"])
        self.a, self.o, self.r = fixture()
        for r in self.r:
            for c in r["components"]:
                if c["reason"] == "verified_replacement":
                    c["related"] = next(x["id"] for x in r["components"]
                                        if x["reason"] == "verified_other_field_correction")
        self.assertFalse(self.decision()["valid"])

    def test_control_or_evidence_not_independent_blocks(self):
        self.r[0]["components"][0]["controls_pass"] = False
        self.assertEqual(self.decision()["decision"], "UNKNOWN")
        self.a, self.o, self.r = fixture()
        self.r[0]["whole_evidence"] = self.r[1]["whole_evidence"]
        self.assertEqual(self.decision()["decision"], "UNKNOWN")
        self.a, self.o, self.r = fixture()
        self.r[0]["components"][0]["evidence"] = self.r[1]["components"][0]["evidence"]
        self.assertEqual(self.decision()["decision"], "UNKNOWN")

    def test_criterion_mismatch_unknown_not_bland_approval(self):
        self.a["criteria"]["other-fixture-rule"] = "9" * 64
        self.r[0]["components"][0].update(criterion="other-fixture-rule", criterion_sha="9" * 64)
        self.assertEqual(self.decision()["decision"], "UNKNOWN")
        self.r[0]["components"][0]["criterion_sha"] = "8" * 64
        self.assertFalse(self.decision()["valid"])

    def test_stale_binding_and_entire_comparison_witness(self):
        for field in ("base", "candidate", "manifest", "artifact", "splitter", "policy_sha"):
            with self.subTest(field=field):
                old = self.a["context"][field]
                self.a["context"][field] = "a" * len(old)
                self.assertFalse(self.decision()["valid"])
                self.a["context"][field] = old
        self.o[-1]["new"]["extra"] = "new-report-field"
        self.a["context"]["comparison"] = P.observation_digest(self.o)
        self.assertFalse(self.decision()["valid"])

    def test_author_or_reviewer_duplicate_impersonation_invalid(self):
        self.r[0]["reviewer"] = "fixture-author"
        self.assertFalse(self.decision()["valid"])
        self.a, self.o, self.r = fixture()
        self.r[0]["reviewer"] = self.r[1]["reviewer"]
        self.assertFalse(self.decision()["valid"])

    def test_active_attestation_closed_world(self):
        self.r.pop()  # externally live receipt missing
        self.assertFalse(self.decision(sign=False)["valid"])
        self.a, self.o, self.r = fixture()
        self.r[0]["whole_verdict"] = "regression"  # unauthenticated modification
        self.assertFalse(self.decision(sign=False)["valid"])
        self.a, self.o, self.r = fixture()
        self.a["active_attestations"].append(self.a["active_attestations"][0])
        self.assertFalse(self.decision(sign=False)["valid"])

    def test_exact_inventory_source_answer_and_notes_identity(self):
        last = self.o.pop()
        self.a["context"]["comparison"] = P.observation_digest(self.o)
        self.assertFalse(self.decision()["valid"])
        self.o.append(last)
        self.o[-1]["notes"] = "8" * 64
        self.a["context"]["comparison"] = P.observation_digest(self.o)
        self.assertFalse(self.decision()["valid"])
        self.a, self.o, self.r = fixture()
        self.a["inventory"] = [x for x in self.a["inventory"] if x["cohort"] != "h5"]
        self.a["context"]["inventory"] = P.inventory_digest(self.a["inventory"])
        self.assertFalse(self.decision()["valid"])

    def test_full_report_equality_ignores_only_diagnostic_order(self):
        self.assertEqual(P.components(report(errors=[row("a"), row("b")]),
                                      report(errors=[row("b"), row("a")])), ())
        self.assertEqual(len(P.components(report(errors=[row("a"), row("a")]),
                                          report(errors=[row("a")]))), 1)
        self.assertEqual(len(P.components(report(errors=[row("a")]),
                                          report(errors=[row("b")]))), 2)
        self.assertEqual(len(P.components(report(extra=None), report())), 1)
        self.assertEqual(len(P.components(report(extra=1), report(extra=True))), 1)
        x, y = row("a"), dict(row("a"), extra=True)
        self.assertEqual(len(P.components(report(errors=[x]), report(errors=[y]))), 2)
        self.assertEqual(len(P.components(report(checks=[row("a")]),
                                          report(checks=[row("b")]))), 2)

    def test_identical_malformed_core_reports_fail_closed(self):
        for field, value in (("service", None), ("service", "not-list"),
                             ("service", [{}]), ("counts", None),
                             ("counts", []), ("counts", {"number": 1}),
                             ("counts", dict.fromkeys(P.COUNT_FIELDS, True)),
                             ("counts", dict.fromkeys(P.COUNT_FIELDS, -1))):
            with self.subTest(field=field, value=value):
                a, o, r = fixture("none")
                o[0]["old"][field] = deepcopy(value)
                o[0]["new"][field] = deepcopy(value)
                a["context"]["comparison"] = P.observation_digest(o)
                self.assertFalse(P.evaluate(a, o, r)["admitted"])
        for field in ("errors", "checks", "service", "counts"):
            a, o, r = fixture("none")
            del o[0]["old"][field]
            del o[0]["new"][field]
            a["context"]["comparison"] = P.observation_digest(o)
            self.assertFalse(P.evaluate(a, o, r)["admitted"])

    def test_missing_or_unknown_gate_not_a_pass(self):
        del self.a["gates"]["properties"]
        self.assertFalse(self.decision()["valid"])
        self.a, self.o, self.r = fixture()
        self.a["gates"]["unknown_gate"] = True
        self.assertFalse(self.decision()["valid"])

    def test_review_of_unchanged_report_not_a_blanket_approval(self):
        self.r[0]["pair"] = "fixture-h5"
        self.assertFalse(self.decision()["valid"])

    def test_reviewed_unknown_and_mixed_component(self):
        c = self.r[0]["components"][0]
        c.update(verdict="unknown", reason="evidence_missing", related=None,
                 criterion=None, criterion_sha=None)
        self.assertEqual(self.decision()["decision"], "UNKNOWN")
        self.assertFalse(self.decision()["admitted"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
