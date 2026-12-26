"""Public synthetic contracts for the frozen H4/H5 archive boundary; never open a real archive."""
import collections
import hashlib
import io
import json
import sys
import tempfile
import unittest

from test_article_comparison import plain_article
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path, PurePosixPath as Rel
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import check_inputs as inp
    import check_scripts as scripts
    import check_site_facts as site
finally:
    sys.path.pop(0)

# This is a fabricated run and a dummy immutable-object identifier, not a historical input.
RUN = "holdout5-synthetic-fixture"
TREE = "19" * 20
ROOT = "results/" + RUN + "/"
SENTINEL = "DO_NOT_PRINT_SYNTHETIC"
H4 = "ordinary/outputs/native/toy-four.txt"
PROBE = "ordinary/probes/native/toy-probe.txt"


def blob_id(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode("ascii") + b"\x00" + raw).hexdigest()


def run_cli(mod, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod.main(argv)
    return rc, out.getvalue() + err.getvalue()


class RegisteredH5(unittest.TestCase):
    def setUp(self):
        st = ExitStack()
        self.addCleanup(st.close)
        self.st = st
        # All reads (including failures) resolve under this test-owned temporary directory.
        self.base = Path(st.enter_context(tempfile.TemporaryDirectory())) / "eval"
        self.names = tuple("toy-%02d" % i for i in range(14))
        self.lanes = tuple("toy-lane-%d" % i for i in range(4))
        self.files = {}
        self.entries = {}
        self.local = {}
        self.rows = {}
        self.bytedata("corpus/index.json", json.dumps([{"id": "toy-four", "set": "holdout4"}]).encode())
        self.bytedata("corpus/probes.json", json.dumps([{"id": "toy-probe", "text": "probe source"}]).encode())
        self.bytedata("corpus/texts/toy-four.txt", b"four source")
        self.bytedata("results/" + H4, b"four edit")
        self.bytedata("results/" + PROBE, b"probe edit")
        for idx, name in enumerate(self.names):
            original = SENTINEL + " original " + name + " \u2603"
            src = RUN + "/sources/" + name + ".txt"
            self.bytedata("results/" + src, original.encode())
            for lane_index, lane in enumerate(self.lanes):
                k = RUN + "/outputs/" + lane + "/" + name + ".txt"
                # An enrolled historical blank is still a comparison and must reach both consumers.
                answer = "" if (idx, lane_index) == (0, 0) else "saved " + lane + " " + name
                self.bytedata("results/" + k, answer.encode())
                self.local[k] = src
                self.rows[k] = (original, answer)
        self.bytedata(ROOT + "manifest.json", b'{"frozen":true}\n')
        self.listing = list(Rel(p) for p in self.files if p.startswith(("results/", "corpus/texts/")))
        for key, raw in self.files.items():
            if key.startswith(ROOT):
                self.entries[Rel(key[len(ROOT):])] = ("100644", blob_id(raw))
        self.scopes = {False: set(self.rows) | {H4}, True: set(self.rows) | {H4, PROBE}}
        self.orphans = {False: set(self.rows), True: set(self.rows)}
        # Freezing before corruption is essential: never enroll the observed result being checked.
        self.pins = {flag: self.pin(flag) for flag in (False, True)}
        self.read_inventory = inp._inventory
        st.enter_context(mock.patch.object(inp, "_H5_REGISTRATION", (RUN, TREE, 14, 4)))
        st.enter_context(mock.patch.object(scripts, "LEAP_RUN", None))
        st.enter_context(mock.patch.object(inp, "_inventory", side_effect=lambda base: self.inventory(base)))
        self.read_tree = inp._h5_tree_entries
        self.tree = st.enter_context(mock.patch.object(inp, "_h5_tree_entries", side_effect=self.objects))
        st.enter_context(mock.patch.object(inp, "_scope_pins", side_effect=self.pins.__getitem__))
        # Fail loudly if a code path falls through to a real external program.
        st.enter_context(mock.patch.object(inp.subprocess, "run", side_effect=AssertionError("external process")))

    def bytedata(self, path, data):
        self.files[path] = data
        target = self.base / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def inventory(self, base):
        self.assertEqual(base, self.base)
        return list(self.listing)

    def objects(self, base, run, tree):
        self.assertEqual((base, run, tree), (self.base, RUN, TREE))
        return dict(self.entries)

    def pin(self, probes):
        def digest(keys, shape=False):
            seq = []
            for k in keys:
                name = "results/" + k
                row = name.encode() + b"\x00"
                if shape:
                    raw = self.files[name]
                    raw = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
                    row += str(len(raw)).encode("ascii") + b"\x00"
                seq.append(row)
            return {"count": len(seq), "sha256": hashlib.sha256(b"".join(sorted(seq))).hexdigest()}
        labels = self.scopes[probes]
        return dict(orphans=digest(self.orphans[probes]), answer_shape=digest(labels, True),
                    empty_answers=digest(k for k in labels if not self.files["results/" + k].decode().strip()))

    def expected(self, probes):
        rows = dict(self.rows)
        rows[H4] = ("four source", "four edit")
        if probes:
            rows[PROBE] = ("probe source", "probe edit")
        return rows

    def test_legacy_and_parity_recover_all_lanes_without_global_membership(self):
        for probes in (False, True):
            with self.subTest(probes=probes):
                cov = scripts.ArchiveCoverage()
                sources, pairs = inp.archive(self.base, probes=probes, inventory=cov)
                self.assertEqual(collections.Counter(pairs),
                                 collections.Counter((k, *v) for k, v in self.expected(probes).items()))
                self.assertEqual(len(pairs), 57 + int(probes))
                self.assertEqual(cov.registered_h5, self.local)
                self.assertEqual(cov.joined, self.scopes[probes])
                self.assertEqual(cov.history, self.scopes[probes])
                self.assertTrue(set(self.names).isdisjoint(sources))
                self.assertTrue(set(self.names).isdisjoint(cov.corpus))
                for k, src in self.local.items():
                    self.assertEqual(sources[src], self.rows[k][0])
        self.assertEqual(set(inp.corpus_sets(self.base)), {"toy-four"})
        self.tree.assert_called()

    def rejected(self):
        for probes in (False, True):
            with self.subTest(probes=probes):
                with self.assertRaises((inp.VerificationError, OSError, UnicodeError, ValueError)):
                    inp.archive(self.base, probes=probes, inventory=scripts.ArchiveCoverage())

    def test_changed_source_and_answer_bytes_fail_even_at_same_length(self):
        k = sorted(self.local)[-1]
        for p in ("results/" + self.local[k], "results/" + k):
            with self.subTest(path=p):
                raw = self.files[p]
                self.bytedata(p, b"X" + raw[1:])
                self.rejected()
                self.bytedata(p, raw)

    def test_missing_registered_file_and_sibling_substitute_are_rejected(self):
        key = sorted(self.local)[0]
        for p in ("results/" + self.local[key], "results/" + key):
            with self.subTest(path=p):
                sib = p.replace("results/" + RUN + "/", "results/sibling/", 1)
                self.bytedata(sib, self.files[p])
                (self.base / p).unlink()
                self.rejected()
                self.bytedata(p, self.files[p])

    def test_extra_or_concealed_entries_and_duplicate_inventory(self):
        source = Rel("results/" + self.local[sorted(self.local)[0]])
        self.listing.remove(source)
        self.rejected()
        self.listing.append(source)
        # Duplicates/malformed path spellings must be rejected by the actual inventory
        # parser; a mock returning already-parsed paths is the wrong boundary for that test.
        for raw_name in (source.as_posix(), source.as_posix().replace("/sources/", "/sources/../sources/")):
            raw = b"".join(str(k).encode() + b"\x00" for k in self.listing) + raw_name.encode() + b"\x00"
            def reply(base, *args):
                self.assertEqual(base, self.base)
                if args[0] == "ls-files":
                    return raw
                if args[0] == "diff":
                    return b""
                raise AssertionError("unexpected inventory command")
            with mock.patch.object(inp, "_git_bytes", side_effect=reply), \
                    mock.patch.object(inp, "_inventory", side_effect=self.read_inventory):
                self.rejected()
        for extra in ("sources/spare.txt", "outputs/extra/spare.txt", "sources/nested/spare.txt"):
            with self.subTest(extra=extra):
                path = ROOT + extra
                self.bytedata(path, b"unregistered")
                self.listing.append(Rel(path))
                self.rejected()
                self.listing.pop()
                (self.base / path).unlink()

    def test_pinned_tree_not_flat_stem_or_matching_counts(self):
        src = Rel("sources/" + self.names[0] + ".txt")
        orig = self.entries.pop(src)
        self.entries[Rel("sources/replacement.txt")] = orig
        self.rejected()
        self.entries.pop(Rel("sources/replacement.txt"))
        self.entries[src] = ("120000", orig[1])
        self.rejected()
        self.entries[src] = ("100644", "0" * 40)
        self.rejected()
        self.entries[src] = orig
        # Missing one lane/src cell also fails if BOTH disk and fake immutable tree agree
        # it is absent and even if the independently supplied legacy pins permit that layout.
        k = sorted(self.local)[0]
        p = "results/" + k
        self.entries.pop(Rel(p[len(ROOT):]))
        self.listing.remove(Rel(p))
        (self.base / p).unlink()
        for flag in (False, True):
            self.orphans[flag].remove(k)
            self.scopes[flag].remove(k)
            self.pins[flag] = self.pin(flag)
        self.rejected()

    def test_sibling_with_identical_stem_is_never_joined_by_local_source(self):
        k = sorted(self.local)[0]
        sibling = k.replace(RUN + "/", "sibling/", 1)
        p = "results/" + sibling
        self.bytedata(p, b"sibling edit")
        self.listing.append(Rel(p))
        for probes in (False, True):
            self.orphans[probes].add(sibling)
            self.scopes[probes].add(sibling)
            self.pins[probes] = self.pin(probes)
            cov = scripts.ArchiveCoverage()
            _, pairs = inp.archive(self.base, probes=probes, inventory=cov)
            self.assertIn(sibling, cov.history)
            self.assertNotIn(sibling, cov.registered_h5)
            self.assertNotIn(sibling, cov.joined)
            self.assertNotIn(sibling, {row[0] for row in pairs})
            self.assertEqual(len(pairs), len(self.expected(probes)))

    def test_no_reenrolment_by_subtracting_recovered_orphans_from_pins(self):
        for probes in (False, True):
            self.orphans[probes].clear()
            self.pins[probes] = self.pin(probes)
        self.rejected()

    def test_tree_authentication_uses_head_and_pinned_object_not_replacement_tree(self):
        leaf = b"100644 blob " + b"2" * 40 + b"\t" + b"sources/toy.txt\x00"
        head = ("rev-parse", "--verify", "HEAD:./results/" + RUN)
        stage = ("--literal-pathspecs", "diff", "--cached", "--no-ext-diff", "--no-textconv",
                 "--name-only", "-z", "HEAD", "--", "results/" + RUN)
        ls = ("ls-tree", "--full-tree", "-rz", TREE)
        supplied = {head: (TREE + "\n").encode(), stage: b"", ls: leaf}
        def reply(base, *args):
            self.assertEqual(base, self.base)
            return supplied[args]
        with mock.patch.object(inp, "_git_bytes", side_effect=reply) as calls:
            self.assertEqual(self.read_tree(self.base, RUN, TREE),
                             {Rel("sources/toy.txt"): ("100644", "2" * 40)})
            self.assertEqual(set(tuple(x.args[1:]) for x in calls.call_args_list), set(supplied))
            for key, bad in [(head, b"0" * 40 + b"\n"), (stage, b"results/toy\x00"),
                             (ls, leaf[:-1]), (ls, leaf * 2),
                             (ls, leaf.replace(b"sources/toy", b"../toy")),
                             (ls, leaf.replace(b"sources/toy.txt", b"texts/aUx.name.txt")),
                             (ls, leaf.replace(b"sources/toy.txt", b"texts/lpt1.txt")),
                             (ls, leaf.replace(b"100644 blob", b"160000 commit"))]:
                with self.subTest(key=key), mock.patch.dict(supplied, {key: bad}):
                    with self.assertRaises(inp.VerificationError):
                        self.read_tree(self.base, RUN, TREE)

    def test_disagreement_between_narrow_and_wide_cannot_look_complete(self):
        sources, rows = inp.archive(self.base, probes=False)
        k = sorted(self.rows)[-1]
        corrupt = [(sources, [r for r in rows if r[0] != k]),
                   ({**sources, self.local[k]: "replacement original"}, rows),
                   (sources, [(r[0], "replacement original", r[2]) if r[0] == k else r for r in rows])]
        with mock.patch.object(scripts, "EVAL", self.base), mock.patch.object(scripts, "H5_RUN", RUN):
            for i, legacy in enumerate(corrupt):
                with self.subTest(case=i), self.assertRaises(inp.VerificationError):
                    scripts._full_comparison_snapshot(legacy, scripts.ArchiveCoverage())

    def test_registered_rows_consumed_by_quality_and_site_cli_once_each(self):
        self.check_consumers(self.expected(True), {sorted(self.rows)[-1]})

    def check_consumers(self, all_rows, changed_keys):
        changed_answers = {all_rows[k][1] for k in changed_keys}
        self.assertEqual(len(changed_answers), len(changed_keys))
        seen_old, seen_new = [], []
        def engine(seen, negative):
            def compare(src, edit):
                seen.append((src, edit))
                issue = {"kind": "added", "what": "число", "detail": "55"}
                return {"errors": [issue] if negative and edit in changed_answers else [],
                        "checks": []}
            return SimpleNamespace(compare=compare)
        self.st.enter_context(mock.patch.object(scripts, "_load_article_splitter", return_value=plain_article))
        old = engine(seen_old, False)
        expected = collections.Counter(all_rows.values())
        st = self.st
        st.enter_context(mock.patch.object(scripts, "EVAL", self.base))
        st.enter_context(mock.patch.object(scripts, "H4_WITNESS", (1, 1)))
        st.enter_context(mock.patch.object(scripts, "H5_RUN", RUN))
        st.enter_context(mock.patch.object(scripts, "_baseline", return_value=old))
        st.enter_context(mock.patch.object(scripts, "properties", return_value={}))
        for changed in (False, True):
            seen_old.clear()
            seen_new.clear()
            with mock.patch.object(scripts, "load", return_value=engine(seen_new, changed)):
                rc, log = run_cli(scripts, ["--isolated", "--against", "synthetic"])
            self.assertNotIn(SENTINEL, log)
            self.assertNotIn(RUN, log)
            self.assertEqual(rc, int(changed), log)
            self.assertEqual(collections.Counter(seen_old), expected)
            self.assertEqual(collections.Counter(seen_new), expected)
            if changed:
                self.assertIn("без ошибок → с ошибками %d" % len(changed_keys), log)
            if getattr(self, "leap_links", None):
                for label, total, n in (("h4", 1, 1), ("h5", 56, 2), ("leap", 144, 3)):
                    flips = n if changed else 0
                    self.assertIn("Сравнение [%s]: пар %d; с изменениями %d; без ошибок → с ошибками %d; "
                                  "с ошибками → без ошибок 0." % (label, total, flips, flips), log)
                self.assertIn("Источники [leap]: в реестре 24; линий 6; ответов 144; подтверждено 1.", log)
                for private in (self.leap, "toy-00", "ordinary/", "group-0"):
                    self.assertNotIn(private, log)
        st.enter_context(mock.patch.object(site, "EVAL", self.base))
        st.enter_context(mock.patch.object(inp, "public_cases", return_value=([("pub", "p", "p")], set())))
        st.enter_context(mock.patch.object(site, "test_pairs", return_value=[("unit", "u", "u")]))
        st.enter_context(mock.patch.object(site, "archive_notes", return_value=(301, 0)))
        st.enter_context(mock.patch.object(inp, "load", return_value=object()))
        python_rows = []
        def report(_cf, src, edit):
            python_rows.append((src, edit))
            return {"fixture": True}
        st.enter_context(mock.patch.object(site, "python_report", side_effect=report))
        with mock.patch.object(site, "node_reports", side_effect=lambda seq: [{"fixture": True} for _ in seq]) as js:
            rc, log = run_cli(site, ["--isolated"])
        self.assertEqual(rc, 0, log)
        self.assertNotIn(SENTINEL, log)
        archive_calls = js.call_args[0][0][2:]
        self.assertEqual(collections.Counter(archive_calls),
                         collections.Counter((k, *v) for k, v in all_rows.items()))
        self.assertEqual(collections.Counter(python_rows[2:]), expected)

    def add_leap(self, widths=(3, 3)):
        """Extend THIS synthetic H5 fixture; production refs and data are never opened."""
        self.leap = "parallel-fixture"
        self.leap_tree = "a7" * 20
        self.leap_links, self.leap_rows, self.leap_entries = {}, {}, {}
        prefix = "results/" + self.leap + "/"

        def leaf(tail, data):
            self.bytedata(prefix + tail, data)
            self.listing.append(Rel(prefix + tail))
            self.leap_entries[Rel(tail)] = ("100644", blob_id(data))

        for name in ("config.json", "briefs.json", "summary.md"):
            leaf(name, b"{}\n" if name.endswith(".json") else b"synthetic\n")
        for n in range(24):
            # 14 identical filenames across runs, 14 different original byte strings.
            name = "toy-%02d.txt" % n
            src = self.leap + "/texts/" + name
            original = SENTINEL + " parallel source " + name
            leaf("texts/" + name, original.encode())
            for left, width in enumerate(widths):
                for right in range(width):
                    tail = "outputs/group-%d/lane-%d/%s" % (left, right, name)
                    key = self.leap + "/" + tail
                    answer = SENTINEL + " parallel edit " + tail
                    leaf(tail, answer.encode())
                    self.leap_links[key] = src
                    self.leap_rows[key] = original, answer

        self.scopes[True].update(self.leap_links)
        self.orphans[True].update(self.leap_links)
        self.pins[True] = self.pin(True)
        self.st.enter_context(mock.patch.object(inp, "_WIDE_COMPANIONS", {
            (RUN, TREE, 14, 4): (self.leap, self.leap_tree, 24, (2, 3))}))
        self.st.enter_context(mock.patch.object(scripts, "LEAP_RUN", self.leap))
        self.st.enter_context(mock.patch.object(scripts, "H5_RUN", RUN))
        self.st.enter_context(mock.patch.object(scripts, "H4_WITNESS", (1, 1)))
        objects = {(RUN, TREE): self.entries, (self.leap, self.leap_tree): self.leap_entries}

        def read_objects(base, run, tree):
            self.assertEqual(self.base, base)
            return dict(objects[run, tree])

        self.tree.side_effect = read_objects

    def test_two_registries_authenticated_in_their_own_scopes(self):
        self.add_leap()
        self.assertEqual([self.pins[flag]["orphans"]["count"] for flag in (False, True)], [56, 200])
        for wide in (False, True):
            with self.subTest(wide=wide):
                self.tree.reset_mock()
                cov = scripts.ArchiveCoverage()
                sources, rows = inp.archive(self.base, probes=wide, inventory=cov)
                expected = self.expected(wide)
                if wide:
                    expected.update(self.leap_rows)
                self.assertEqual(collections.Counter(rows), collections.Counter((k, *v) for k, v in expected.items()))
                self.assertEqual(len(rows), len(expected))
                self.assertEqual(cov.history, cov.joined)
                self.assertEqual(cov.joined, set(expected))
                self.assertEqual(cov.registered_h5, self.local)
                self.assertEqual(cov.registered_leap, self.leap_links if wide else {})
                self.assertEqual({k for k in sources if k.startswith(self.leap + "/")},
                                 set(self.leap_links.values()) if wide else set())
                self.assertEqual({(c.args[1], c.args[2]) for c in self.tree.call_args_list},
                                 {(RUN, TREE), (self.leap, self.leap_tree)} if wide else {(RUN, TREE)})
                if wide:
                    for key, source in self.leap_links.items():
                        self.assertEqual(sources[source], self.leap_rows[key][0])
                        self.assertTrue(cov.protected(key))
                    self.assertFalse(cov.protected(self.leap + "/outputs/fake/fake/uncounted.txt"))
                    # A conflicting global index assignment cannot override either qualified identity.
                    cov.index = {"toy-00": "holdout4"}
                    for mapping, group in ((self.leap_links, "leap"), (self.local, "h5")):
                        k = next(k for k in mapping if k.endswith("/toy-00.txt"))
                        self.assertEqual(cov.cohort(k), group)
                    self.assertEqual(cov.cohort("elsewhere/outputs/test/toy-00.txt"), "h4")

    def test_gate_rejects_wide_only_source_or_answer_leaking_into_narrow_snapshot(self):
        self.add_leap()
        self.st.enter_context(mock.patch.object(scripts, "EVAL", self.base))
        sources, rows = inp.archive(self.base, probes=False)
        key = sorted(self.leap_rows)[0]
        source, answer = self.leap_rows[key]
        for bad in (({**sources, self.leap_links[key]: source}, rows),
                    (sources, [*rows, (key, source, answer)])):
            with self.assertRaises(inp.VerificationError):
                scripts._full_comparison_snapshot(bad, scripts.ArchiveCoverage())

    def test_wide_only_sibling_substitution_and_unreported_extra_fail_closed(self):
        self.add_leap()
        key = sorted(self.leap_links)[0]
        source = self.leap_links[key]
        target = self.base / "results" / source
        raw = target.read_bytes()
        twin = self.base / ROOT / "sources" / target.name

        def reject():
            cov = scripts.ArchiveCoverage()
            with self.assertRaises(inp.VerificationError):
                inp.archive(self.base, probes=True, inventory=cov)
            self.assertFalse(cov.joined or cov.history or cov.registered_h5 or cov.registered_leap)

        self.assertTrue(twin.is_file())
        target.unlink()
        reject()
        self.assertEqual(len(inp.archive(self.base, probes=False)[1]), 57)
        target.write_bytes(twin.read_bytes())
        reject()
        target.write_bytes(raw)
        answer = self.base / "results" / key
        data = answer.read_bytes()
        answer.write_bytes(b"X" + data[1:])
        reject()
        answer.write_bytes(data)
        # Invisible to the mock index AND immutable tree, but visible in the on-disk lane.
        spare = answer.with_name("unlisted.txt")
        spare.write_text("synthetic", encoding="utf-8")
        reject()

    def test_six_lanes_is_not_proof_of_two_by_three(self):
        self.add_leap(widths=(2, 2, 2))
        # Every stem, blob, scoped inventory pin and all six equal-sized lanes agree.
        self.assertEqual(len(self.leap_links), 144)
        self.assertEqual(self.pins[True]["orphans"]["count"], 200)
        with self.assertRaises(inp.VerificationError):
            inp.archive(self.base, probes=True)

    def test_both_consumers_compare_each_pair_and_keep_gates_independent(self):
        self.add_leap()
        rows = {**self.expected(True), **self.leap_rows}
        self.check_consumers(rows, {H4, *sorted(self.local)[-2:], *sorted(self.leap_links)[-3:]})
        # Incomplete inventory must outrank a quality result; it cannot be mistaken for status 1.
        (self.base / "results" / sorted(self.leap_links)[0]).unlink()
        with mock.patch.object(scripts, "load", side_effect=AssertionError("unexpected engine invocation")) as load:
            rc, log = run_cli(scripts, ["--isolated", "--against", "synthetic"])
        load.assert_not_called()
        self.assertEqual(rc, 2, log)
        self.assertNotIn(SENTINEL, log)


if __name__ == "__main__":
    unittest.main()
