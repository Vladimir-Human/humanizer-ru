"""Public caller tests of both strict and admission. No private file, Git or network read.

R-RC-DISTRIBUTION.artifacts; R-NOTES-NOT-TEXT.article-comparison.
The four generated cases replace only archive I/O, old/new compare and split_notes.
The stock property, full-comparison coverage, optional observer and admission logic run.
"""
from collections import Counter
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import check_scripts as gate
    import release_v2 as policy
    import release_v2_entry as entry
    from release_v2_witness import Capture
finally:
    sys.path.pop(0)
from test_release_v2 import approvals, fixture, refresh, report


def sample(broken=False, missing=False):
    base = "a" * 40
    cohort = {"paper/outputs/c/a.txt": "h4", "register/outputs/c/b.txt": "h5",
              "olds/outputs/a/b/c.txt": "leap", "plain/probes/c/d.txt": "other"}
    rows = [(key, "текст " + str(n), "текст " + str(n) + "\n---\nТест.")
            for n, key in enumerate(cohort)]
    src = {k: v for k, (_, v, _) in zip(("a", "register/sources/b.txt",
                                        "olds/texts/c.txt", "d"), rows)}

    def archive(path, *, probes, inventory=None):
        if not probes:
            return {k: v for k, v in src.items() if not k.startswith("olds/")}, rows[:2]
        c = inventory
        c.joined.update(cohort)
        c.history.update(cohort)
        c.corpus.update(("a", "d"))
        c.registered_h5["register/outputs/c/b.txt"] = "register/sources/b.txt"
        c.registered_leap["olds/outputs/a/b/c.txt"] = "olds/texts/c.txt"
        if missing:
            c.history.add("absent/outputs/lane/missing.txt")
        return src, rows

    def comp(is_new, s, e):
        result = report()
        # Actual full-report-only difference on the RAW lane; clean ARTICLE change
        # is deliberately not simulated inside an identity property control.
        if is_new and e.endswith("Тест.") and s.endswith("0"):
            result["check_version"] = 2
        if broken and is_new and s == e:
            result["errors"] = [{"kind": "lost", "what": "число", "detail": "fixture"}]
        return result

    # Real cleanup module; loading only the public script is safe in sparse CI.
    # Property tests use deliberately clean simple texts, including injected debris.
    paste = gate.load("v2_fixture_paste", gate.SCRIPTS / "clean_paste.py")
    old = SimpleNamespace(compare=lambda s, e: comp(False, s, e))
    new = SimpleNamespace(compare=lambda s, e: comp(True, s, e))
    split = lambda e, s: tuple(e.split("\n---\n", 1))
    opts = SimpleNamespace(isolated=True, against=base, rows=None, audited=[], show=0)
    log1, log2 = [], []
    seen = Capture()
    with ExitStack() as stack:
        for obj, key, value in (
                (gate, "H4_WITNESS", (1, 1)), (gate, "H5_RUN", "register"),
                (gate, "LEAP_RUN", "olds"), (gate, "H5_WITNESS", (1, 1, 1)),
                (gate, "LEAP_WITNESS", (1, 1, 1, 1)), (gate.inputs, "archive", archive),
                (gate.inputs, "corpus_sets", lambda _: {"a": "holdout4", "d": "other"}),
                (gate, "_baseline", lambda ref: old), (gate, "_load_article_splitter", lambda: split),
                (gate, "load", lambda name, _: paste if name == "clean_paste" else new)):
            stack.enter_context(patch.object(obj, key, value))
        plain = gate._verify(opts, log1.append)
        observed = gate._verify(opts, log2.append, witness=seen)
    if (plain, log1) != (observed, log2):
        raise AssertionError("witness changed strict return code or counters")
    if observed == 2:
        return seen, None, None, None
    w = seen.result()
    # Build an independent observation set, without accessing Capture's stored rows.
    obs, inv = [], []
    for key, source, raw in rows:
        body, notes = split(raw, source)
        from hashlib import sha256
        h = lambda value: sha256(value.encode("utf-8")).hexdigest()
        pair = policy.sha(["archive-pair-v1", key])
        r = dict(pair=pair, cohort=cohort[key], source=h(source), raw=h(raw),
                 article=h(body), notes=h(notes))
        inv.append(r)
        for lane, answer in (("RAW", raw), ("ARTICLE", body)):
            obs.append(dict(pair=pair, lane=lane, source=h(source), answer=h(answer),
                            notes=h(notes), old=comp(False, source, answer),
                            new=comp(True, source, answer)))
    auth, _, _ = fixture("none")
    ctx = auth["context"]
    ctx.update(base=base, inventory=policy.inventory_digest(inv),
               comparison=policy.observation_digest(obs))
    auth.update(inventory=inv, strict=deepcopy(w["strict"]))
    reviews = approvals(auth, obs)
    refresh(auth, obs, reviews)
    w.update(schema=1, **{k: ctx[k] for k in ("base", "candidate", "manifest", "artifact", "splitter")})
    expected = {k: ctx[k] for k in ("base", "candidate", "manifest", "policy_sha", "run", "protected_run")}
    expected.update(repository=731, strict_rc=plain)
    envelope = dict(schema=1, repository=731, authority=auth, reviews=reviews, observations=obs)
    return seen, w, envelope, expected


class AdmissionBoundary(unittest.TestCase):
    def test_real_strict_comparator_to_two_independent_reviews(self):
        cap, witness, envelope, expected = sample()
        verdict = entry.decide(envelope, witness, expected)
        self.assertTrue(verdict["admitted"], verdict)
        self.assertEqual((expected["strict_rc"], verdict["strict_rc"], verdict["changed_reports"]),
                         (1, 1, 1))
        self.assertEqual(witness["totals"]["raw_changed"], 1)
        self.assertEqual(witness["totals"]["article_changed"], 0)
        self.assertEqual(witness["strict"]["raw_pairs"], 4)
        self.assertNotIn("текст", json.dumps(witness, ensure_ascii=False))
        line = entry.aggregate(verdict, witness)
        self.assertRegex(line, r"^(?:[a-z_]+=[0-9]+ )*[a-z_]+=[0-9]+$")
        self.assertIn("strict_rc=1 properties_failures=0 raw_pairs=4 article_pairs=4", line)
        self.assertIn("changed_reports=1", line)
        self.assertTrue(line.endswith("admitted=1"))
        self.assertTrue(set(cap.result()) == {"inventory", "comparison", "totals", "strict"})

    def test_property_failure_not_waivable_and_missing_coverage_never_attests(self):
        _, witness, envelope, expected = sample(broken=True)
        self.assertGreater(witness["strict"]["properties_failures"], 0)
        self.assertFalse(entry.decide(envelope, witness, expected)["admitted"])
        cap, _, _, _ = sample(missing=True)
        with self.assertRaises(ValueError):
            cap.result()

    def test_replay_mismatch_and_candidate_self_approval(self):
        _, w, env, x = sample()
        for target, field, value in (("input", "base", "e"*40), ("input", "strict_rc", 0),
                                     ("input", "run", 1001), ("input", "repository", 5),
                                     ("witness", "artifact", "9"*64), ("witness", "splitter", "9"*64),
                                     ("witness", "comparison", "9"*64), ("witness", "inventory", "9"*64),
                                     ("witness", "authority", env["authority"]), ("witness", "schema", True)):
            with self.subTest(field=field):
                ww, xx = deepcopy(w), deepcopy(x)
                (xx if target == "input" else ww)[field] = value
                with self.assertRaises(ValueError):
                    entry.decide(env, ww, xx)
        for key in ("authority", "reviews", "observations"):
            invalid = deepcopy(env)
            invalid.pop(key)
            with self.assertRaises(ValueError):
                entry.decide(invalid, w, x)

    def test_equal_diagnostic_bags_do_not_change_witness(self):
        def row(tag):
            return {"kind": "lost", "what": "number", "detail": tag}

        _, witness, env, _ = sample()
        before = deepcopy(env["observations"])
        target = before[0]["old"]
        target["errors"] = [row("a"), row("b"), row("a")]
        target["service"] = [row("x"), row("y")]
        after = deepcopy(before)
        after[0]["old"]["errors"].reverse()
        after[0]["old"]["errors"] = [row("b"), row("a"), row("a")]
        self.assertEqual(policy.observation_digest(before), policy.observation_digest(after))
        after[0]["old"]["errors"].pop()
        self.assertNotEqual(policy.observation_digest(before), policy.observation_digest(after))
        after = deepcopy(before)
        after[0]["old"]["service"].reverse()
        self.assertNotEqual(policy.observation_digest(before), policy.observation_digest(after))

    def test_json_custody_and_empty_votes(self):
        with self.assertRaises(ValueError):
            entry.strict_json(b'{"schema":1,"schema":1}')
        with self.assertRaises(ValueError):
            entry.strict_json(b'{"value":NaN}')
        _, w, env, x = sample()
        env["reviews"] = []
        self.assertFalse(entry.decide(env, w, x)["admitted"])


if __name__ == "__main__":
    unittest.main()
