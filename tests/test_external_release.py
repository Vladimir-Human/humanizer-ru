"""R-ADMISSION-V2.attestation: offline publisher boundary with synthetic GitHub data."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

from test_release_v2_entry import sample, entry

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import release_bundle as consumer
    from release_v2_witness import review_index
finally:
    sys.path.pop(0)


class ExternalRelease(unittest.TestCase):
    def setUp(self):
        self.cap, self.w, self.envelope, self.expected = sample()
        e = self.expected
        self.receipt = entry.external_receipt(self.envelope, self.w, e, 97, "f"*64)
        self.assertLessEqual(len(self.receipt), 140)
        self.env = dict(ARCHIVE_ATTESTOR_ID="17", ARCHIVE_SECOND_ATTESTOR_ID="18",
                        ARCHIVE_POLICY_SHA256=e["policy_sha"])
        self.identity = consumer.ident(e["candidate"], str(e["run"]), "1", e["base"])
        self.run = dict(repository=dict(id=731, owner=dict(type="User", id=1)),
                        head_repository=dict(id=731), actor=dict(id=2), triggering_actor=dict(id=3))
        self.status = [dict(state="success", creator=dict(id=i), description=self.receipt,
                            context="humanizer/external-v2/" + role)
                       for i, role in ((17, "policy"), (18, "audit"))]
        self.meta = dict(id=97, expired=False, digest="sha256:"+"f"*64,
                         workflow_run=dict(id=e["run"], head_sha=e["candidate"]))

    def api(self, path):
        if path.endswith("statuses?per_page=100"):
            return self.status
        if path == "actions/artifacts/97":
            return self.meta
        self.assertEqual(path, "commits/" + self.expected["candidate"])
        return dict(sha=self.expected["candidate"], author=dict(id=4), committer=dict(id=5))

    def gate(self):
        return consumer.external_status(self.api, self.env, self.identity,
                                        self.expected["manifest"], "97", self.run)

    def test_nonzero_with_complete_independent_evidence(self):
        self.assertEqual(self.expected["strict_rc"], 1)
        self.assertEqual(self.gate(), (self.receipt, self.meta["digest"]))

    def test_revoke_each_even_when_older_success_exists(self):
        for row in self.status[:]:
            for update in (dict(state="failure"), dict(creator=dict(id=19)),
                           dict(description="a"*64+":"+"b"*64), dict(state="pending")):
                self.status.insert(0, dict(row, **update))
                with self.assertRaises(ValueError):
                    self.gate()
                self.status.pop(0)
        self.status.pop()
        with self.assertRaises(ValueError):
            self.gate()

    def test_self_approval_and_same_principal(self):
        for actor in (1, 2, 3, 4, 5, 17):
            self.env["ARCHIVE_SECOND_ATTESTOR_ID"] = str(actor)
            self.status[1]["creator"]["id"] = actor
            with self.assertRaises(ValueError):
                self.gate()

    def test_bind_every_public_input(self):
        for obj, key, val in ((self.env, "ARCHIVE_POLICY_SHA256", "0"*64),
                              (self.identity, "base", "d"*40),
                              (self.expected, "manifest", "0"*64),
                              (self.meta, "digest", "sha256:"+"0"*64),
                              (self.meta, "expired", True), (self.meta, "id", 98)):
            old = obj[key]
            obj[key] = val
            with self.assertRaises(ValueError):
                self.gate()
            obj[key] = old
        self.run["repository"]["id"] = self.run["head_repository"]["id"] = 732
        with self.assertRaises(ValueError):
            self.gate()

    def test_no_receipt_on_incomplete_or_unapproved(self):
        for change in ("reviews", "approved", "gate"):
            env = deepcopy(self.envelope)
            if change == "reviews":
                env["reviews"].pop()
            elif change == "approved":
                env["authority"]["policy_approved"] = False
            else:
                env["authority"]["gates"]["py_js_parity"] = False
            with self.assertRaises(ValueError):
                entry.external_receipt(env, self.w, self.expected, 97, "f"*64)

    def test_index_keeps_all_changed_occurrences_without_prose(self):
        index = review_index(self.cap)
        self.assertEqual(len(index["rows"]), 1)
        self.assertEqual(index["contexts"], 1)
        row, = index["rows"]
        self.assertEqual(set(row), {"pair", "lane", "components", "group"})
        self.assertEqual(row["lane"], "RAW")
        self.assertEqual(len(row["components"]), 1)
        self.assertNotIn("текст", str(index))
        self.cap.totals["raw_changed"] = 2
        with self.assertRaises(ValueError):
            review_index(self.cap)
