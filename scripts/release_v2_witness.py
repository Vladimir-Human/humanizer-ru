"""Collect commitments in the closed comparison container. This is not a decision.

# START_MODULE_CONTRACT
# PURPOSE: Bind the exact stock RAW/ARTICLE report pairs inside the original isolated loop.
# SCOPE: No authority, arbitrary input/output paths, raw rows, stdout logs or network.
# DEPENDS: check_scripts.py, release_v2.py, fixed sealed /input + /bundle.
# LINKS: M-CHECK-SCRIPTS; R-RC-DISTRIBUTION.artifacts; R-NOTES-NOT-TEXT.article-comparison.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# Capture: bind canonical pairs while strict checks run; require full coverage.
# main: fixed private machine pipe only; send small witness to separate authority image.
# END_MODULE_MAP
"""
import contextlib
import hashlib
import io
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import check_scripts as checker
    import release_v2 as policy
finally:
    if __name__ == "__main__":
        sys.path.pop(0)


def _text(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _file(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Capture:
    def __init__(self):
        self.inventory = {}
        self.rows = {}
        self.strict = None
        self.totals = {lane.lower() + "_" + field: 0 for lane in policy.LANES
                       for field in ("changed", "clean_error", "error_clean")}

    def pair(self, key, cohort, source, edit, body, notes, before, after, body_before, body_after):
        # Pair keys commit to run + nested lane + filename, not just a source or stem.
        pair = policy.sha(["archive-pair-v1", key])
        policy.need(pair not in self.inventory and cohort in policy.COHORTS)
        inv = dict(pair=pair, cohort=cohort, source=_text(source), raw=_text(edit),
                   article=_text(body), notes=_text(notes))
        self.inventory[pair] = policy.canonical(inv)
        for lane, old, new in (("RAW", before, after), ("ARTICLE", body_before, body_after)):
            policy.report_key(old)
            policy.report_key(new)  # the same malformed report twice is not a clean control
            row = dict(pair=pair, lane=lane, source=inv["source"], notes=inv["notes"],
                       answer=inv[lane.lower()], old=old, new=new)
            self.rows[pair, lane] = policy.canonical(policy.observation_record(row))
            prefix = lane.lower() + "_"
            self.totals[prefix + "changed"] += checker._report_key(old) != checker._report_key(new)
            self.totals[prefix + "clean_error"] += bool(new["errors"] and not old["errors"])
            self.totals[prefix + "error_clean"] += bool(old["errors"] and not new["errors"])

    def finish(self, code, properties_failures, coverage):
        # Called only after mandatory properties, full pinned comparisons and all
        # stock coverage witnesses succeed. A second independent run supplies strict_rc.
        policy.need(self.strict is None and type(code) is int and code in (0, 1)
                    and policy.nonneg(properties_failures))
        expected = {policy.sha(["archive-pair-v1", k]) for k in coverage.joined}
        policy.need(expected and set(self.inventory) == expected
                    and coverage.joined == coverage.history == coverage.compared == coverage.article_compared
                    and set(self.rows) == {(p, lane) for p in expected for lane in policy.LANES})
        for field in ("changed", "clean_error", "error_clean"):
            policy.need(self.totals["article_" + field] == coverage.article_counts["article", "all", field])
        self.strict = dict(rc=code, properties_failures=properties_failures, complete=True,
                           raw_pairs=len(coverage.compared), article_pairs=len(coverage.article_compared))

    @staticmethod
    def _commit(records):
        # Exactly sha(sorted canonical JSON rows), with no second large array copy.
        digest = hashlib.sha256(b"[")
        for i, key in enumerate(sorted(records)):
            if i:
                digest.update(b",")
            digest.update(records[key])
        digest.update(b"]")
        return digest.hexdigest()

    def result(self):
        policy.need(self.strict is not None)
        return dict(strict=self.strict, totals=self.totals, inventory=self._commit(self.inventory),
                    comparison=self._commit(self.rows))


def main(argv):
    try:
        policy.need(sys.flags.isolated and os.name == "posix" and os.geteuid() == 65534
                    and Path.cwd() == checker.ROOT == Path("/input"))
        mode = os.fstat(1).st_mode
        policy.need(stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode))
        base, = argv
        policy.need(policy.hexstr(base, 40))
        args = SimpleNamespace(isolated=True, against=base, rows=None, audited=[], show=0)
        cap = Capture()
        # All ordinary checks use the unmodified CLI decisions. CLI output is not parsed.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = checker._verify(args, lambda _: None, witness=cap)
            result = cap.result()
            policy.need(code == result["strict"]["rc"])
            manifest = Path("/bundle/manifest.json")
            import json
            raw = manifest.read_bytes()
            m = json.loads(raw.decode("utf-8"))
            policy.need(policy.hexstr(m["commit"], 40) and m["base"] == base)
            result.update(schema=1, base=base, candidate=m["commit"],
                          manifest=hashlib.sha256(raw).hexdigest(),
                          artifact=_file(Path("/bundle/humanizer-ru-skill.zip")),
                          splitter=_file(checker.ROOT / "eval" / "evallib.py"))
        sys.stdout.buffer.write(policy.canonical(result) + b"\n")
        return 0  # Successful machine transport, not a release result.
    except (Exception, SystemExit, KeyboardInterrupt):
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
