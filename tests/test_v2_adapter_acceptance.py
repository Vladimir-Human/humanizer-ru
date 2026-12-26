"""Test the combined externally-bound policy and observed raw/ARTICLE witness, offline."""
import sys
import unittest
from copy import deepcopy
from pathlib import Path

# START_MODULE_CONTRACT
# PURPOSE: distinguish intended, fully witnessed drift from same-count or incomplete inputs.
# SCOPE: offline trust-consumer logic with synthetic records; does not commission a runner.
# DEPENDS: release_v2_entry.decide; public synthetic fixtures.
# LINKS: M-RC-BUNDLE, R-RC-DISTRIBUTION.artifacts
# END_MODULE_CONTRACT
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import release_v2 as policy
    import release_v2_entry as entry
finally:
    sys.path.pop(0)
from test_release_v2_adversarial import fixture, report, finding


def inputs(changed=True):
    """Service credentials and private corpus are neither needed nor simulated."""
    a, obs, reviews = fixture() if changed else fixture(report(), report())
    context = a["context"]
    envelope = dict(schema=1, repository=622, authority=a, observations=obs, reviews=reviews)
    witness = {k: context[k] for k in ("base", "candidate", "manifest", "artifact",
                                       "splitter", "inventory", "comparison")}
    witness.update(schema=1, strict=deepcopy(a["strict"]),
                   totals=dict(raw_changed=0, article_changed=int(changed),
                               raw_clean_error=0, raw_error_clean=0,
                               article_clean_error=int(changed), article_error_clean=0))
    expected = {k: context[k] for k in ("base", "candidate", "run", "protected_run", "manifest", "policy_sha")}
    expected.update(repository=envelope["repository"], strict_rc=a["strict"]["rc"])
    return envelope, witness, expected


class V2AdapterAcceptance(unittest.TestCase):
    def assert_blocked(self, e, w, ctx):
        try:
            result = entry.decide(e, w, ctx)
        except ValueError:
            return
        self.assertIs(result["admitted"], False, result)

    def test_nonzero_and_unchanged_public_fixtures(self):
        for changed in (False, True):
            with self.subTest(changed=changed):
                d = entry.decide(*inputs(changed))
                self.assertIs(d["admitted"], True, d)
                self.assertEqual((d["strict_rc"], d["decision"], d["changed_reports"]),
                                 (int(changed), "PASS_INTENDED_DELTA" if changed else "PASS_NO_DELTA",
                                  int(changed)))

    def test_comparison_digest_matches_strict_multiset_equality(self):
        # An independent replay may deliver an unordered diagnostic multiset in a
        # different order. Preserve identities, channels, all fields and duplicates.
        first = report(finding("alpha"), finding("beta"), finding("beta"))
        a, obs, _ = fixture(first, deepcopy(first))
        again = deepcopy(obs)
        x = next(r for r in again if r["old"]["errors"])
        x["new"]["errors"].reverse()
        self.assertEqual(a["context"]["comparison"], policy.observation_digest(again))
        x["new"]["errors"][0]["detail"] = "replacement"
        self.assertNotEqual(a["context"]["comparison"], policy.observation_digest(again))

    def test_same_counts_wrong_track_same_track_wrong_transition(self):
        for totals in (
            dict(raw_changed=1, article_changed=0, raw_clean_error=1, article_clean_error=0),
            dict(article_clean_error=0, article_error_clean=1),
            dict(raw_changed=1),  # extra change in already failing report; no extra flip
            dict(article_changed=True),  # JSON booleans are not integer counts
        ):
            with self.subTest(totals=totals):
                e, w, ctx = inputs()
                w["totals"].update(totals)
                self.assert_blocked(e, w, ctx)

    def test_fresh_independent_run_and_actual_policy_binding(self):
        for name in ("repository", "base", "candidate", "manifest", "run", "protected_run", "policy_sha", "strict_rc"):
            with self.subTest(name=name):
                e, w, ctx = inputs()
                ctx[name] = ("8" * len(ctx[name]) if isinstance(ctx[name], str)
                             else 0 if name == "strict_rc" else ctx[name] + 1)
                self.assert_blocked(e, w, ctx)

    def test_observed_report_universe_must_match_reviewed_bytes(self):
        for change in ("wrong_pair", "missing_track", "wrong_full_report", "duplicate_lane",
                       "notes_replaced", "missing_receipt", "property_failure", "no_quality", "no_inventory"):
            with self.subTest(change=change):
                e, w, ctx = inputs()
                if change == "wrong_pair":
                    e["observations"][-1]["pair"] = "unrelated-synthetic"
                elif change == "missing_track":
                    e["observations"].pop()
                elif change == "wrong_full_report":
                    o = next(r for r in e["observations"] if r["new"]["errors"])
                    o["new"]["errors"][0]["detail"] = "different invented example"
                elif change == "duplicate_lane":
                    e["observations"][-1] = deepcopy(e["observations"][-2])
                elif change == "notes_replaced":
                    e["observations"][0]["notes"] = "7" * 64
                elif change == "missing_receipt":
                    e["reviews"].pop()
                elif change == "property_failure":
                    w["strict"]["properties_failures"] = e["authority"]["strict"]["properties_failures"] = 1
                elif change == "no_quality":
                    e["authority"]["gates"]["independent_quality"] = False
                else:
                    e["authority"]["inventory"].pop()
                self.assert_blocked(e, w, ctx)

    def test_untrusted_candidate_cannot_self_approve_by_attaching_authority(self):
        e, w, ctx = inputs()
        w["authority"] = deepcopy(e["authority"])  # unexpected key in candidate input
        self.assert_blocked(e, w, ctx)
        e.pop("authority")
        self.assert_blocked(e, w, ctx)


if __name__ == "__main__":
    unittest.main()
