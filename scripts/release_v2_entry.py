"""Protected release admission. This process never executes or imports candidate code.

# START_MODULE_CONTRACT
# PURPOSE: Authenticate a closed operator-supplied envelope by its external custody,
#          bind it to a fresh independent strict run, then evaluate both tracks.
# SCOPE: Offline; no archive, no repository, no network, no caller-chosen input paths.
# DEPENDS: trusted offline image, externally issued ticket, adjacent release_v2.py.
# LINKS: M-CHECK-SCRIPTS; R-RC-DISTRIBUTION.artifacts; R-NOTES-NOT-TEXT.article-comparison.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# decide: validate exact run, artifact, inventory, witness and strict totals.
# main: fixed root-owned input, private pipe; return aggregate decision only.
# END_MODULE_MAP
"""
import hashlib
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path

HOME = Path("/opt/humanizer-v2")
# Only the separately selected, immutable policy image can grant authority.
# A workflow parameter, an unsigned repository file or a candidate-owned mount cannot.
if __name__ != "__main__":
    import release_v2 as policy  # ordinary public unit tests use the repo copy


def require(condition):
    if not condition:
        raise ValueError("incomplete or invalid evidence")


def strict_json(data):
    def pairs(items):
        out = {}
        for k, v in items:
            require(k not in out)
            out[k] = v
        return out

    def invalid(_):
        raise ValueError("invalid number")

    return json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_constant=invalid)


def _totals(observations):
    counts = {lane.lower() + "_" + name: 0 for lane in ("RAW", "ARTICLE")
              for name in ("changed", "clean_error", "error_clean")}
    for row in observations:
        old, new = row["old"], row["new"]
        prefix = row["lane"].lower() + "_"
        counts[prefix + "changed"] += bool(policy.components(old, new))
        counts[prefix + "clean_error"] += bool(new["errors"] and not old["errors"])
        counts[prefix + "error_clean"] += bool(old["errors"] and not new["errors"])
    return counts


def decide(envelope, witness, expected):
    """Use ONLY externally authenticated envelope and separately captured witness.
    Returns an aggregate verdict or raises on malformed/inconsistent evidence.
    No reads or provenance-by-assertion fallback at this boundary.
    """
    policy.obj(envelope, ("schema", "repository", "authority", "observations", "reviews"))
    policy.obj(expected, ("repository", "strict_rc", "base", "candidate", "run",
                          "protected_run", "policy_sha", "manifest"))
    policy.obj(witness, ("schema", "base", "candidate", "manifest", "artifact", "splitter",
                         "inventory", "comparison", "strict", "totals"))
    for value in (witness["schema"], envelope["schema"]):
        require(type(value) is int and value == 1)
    authority = envelope["authority"]
    ctx = authority["context"]
    for field in ("policy_sha", "base", "candidate", "run", "protected_run", "manifest"):
        require(policy.canonical(ctx[field]) == policy.canonical(expected[field]))
    require(policy.posint(expected["repository"]) and type(envelope["repository"]) is int
            and envelope["repository"] == expected["repository"])
    for field in ("base", "candidate", "manifest", "artifact", "splitter", "inventory", "comparison"):
        require(type(witness[field]) is str and witness[field] == ctx[field])
    require(type(expected["strict_rc"]) is int and expected["strict_rc"] in (0, 1)
            and policy.canonical(expected["strict_rc"]) == policy.canonical(authority["strict"]["rc"]))
    require(policy.canonical(witness["strict"]) == policy.canonical(authority["strict"]))
    reports = envelope["observations"]
    require(policy.canonical(witness["totals"]) == policy.canonical(_totals(reports)))
    return policy.evaluate(authority, reports, envelope["reviews"])


def aggregate(result, witness):
    """Fixed counters for authorized retention *inside* the protected runner only."""
    require(result["valid"] is True)
    strict, totals = witness["strict"], witness["totals"]
    values = [("strict_rc", result["strict_rc"]), ("properties_failures", strict["properties_failures"]),
              ("raw_pairs", strict["raw_pairs"]), ("article_pairs", strict["article_pairs"])]
    values.extend((lane + "_" + field, totals[lane + "_" + field])
                  for lane in ("raw", "article") for field in ("changed", "clean_error", "error_clean"))
    values.extend((k, result[k]) for k in ("changed_reports", "intended", "regression", "unknown",
                                           "report_intended", "report_regression", "report_unknown"))
    values.append(("admitted", int(result["admitted"] is True)))
    require(all(policy.nonneg(n) for _, n in values))
    return " ".join("%s=%d" % item for item in values)


def _trusted_bytes(path):
    # No following links in any component. The separate image is immutable, so
    # root-owned read-only parents are stable across these checks. No secret keys.
    require(path.parent == HOME)
    for p in (Path("/"), HOME.parent, HOME):
        st = p.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022)
    fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid == 0 and not st.st_mode & 0o022)
        return f.read()


def external_receipt(envelope, witness, expected, artifact_id, archive_sha):
    """Create a public commitment only after the protected evaluator accepts.

    Never a credential. Both independently authenticated services must verify
    provenance, the public artifact and this exact result before attesting.
    """
    require(policy.posint(artifact_id) and policy.hexstr(archive_sha))
    result = decide(envelope, witness, expected)
    require(result["admitted"] is True and result["valid"] is True)
    evidence = policy.sha(["offline-review-v2", envelope, witness, result])
    claim = ["humanizer/external-v2", expected["repository"], expected["candidate"],
             expected["base"], expected["run"], 1, artifact_id, archive_sha,
             expected["manifest"], expected["policy_sha"], evidence]
    return evidence + ":" + policy.sha(claim)


def main(argv):
    global policy
    try:
        require(sys.flags.isolated and os.name == "posix" and os.geteuid() == 65534
                and Path(__file__).absolute() == HOME / "release_v2_entry.py")
        # Do not consult cwd, PYTHONPATH, user-site, or the candidate for imports.
        code = _trusted_bytes(HOME / "release_v2.py")
        module_spec = importlib.util.spec_from_loader("release_v2", loader=None)
        policy = importlib.util.module_from_spec(module_spec)
        exec(compile(code, str(HOME / "release_v2.py"), "exec"), policy.__dict__)
        entry = _trusted_bytes(HOME / "release_v2_entry.py")
        psha = policy.sha([["release_v2.py", hashlib.sha256(code).hexdigest()],
                           ["release_v2_entry.py", hashlib.sha256(entry).hexdigest()]])
        base, candidate, run, protected, manifest, rc, repository, *external = argv
        require(run.isascii() and run.isdecimal() and protected.isascii() and protected.isdecimal()
                and repository.isascii() and repository.isdecimal() and rc in ("0", "1"))
        expected = dict(base=base, candidate=candidate, run=int(run), protected_run=int(protected),
                        manifest=manifest, strict_rc=int(rc), repository=int(repository), policy_sha=psha)
        # Fixed-shape internal witness: small regardless of corpus or number of findings.
        # Docker stdin can be either pipe or socket; never parse terminal/file input here.
        mode = os.fstat(sys.stdin.fileno()).st_mode
        require(stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode))
        packet = sys.stdin.buffer.read(4097)
        require(0 < len(packet) <= 4096)
        envelope = strict_json(_trusted_bytes(HOME / "authority.json"))
        witness = strict_json(packet)
        if external:
            flag, aid, archive_sha = external
            require(flag == "--external-v2" and aid.isascii() and aid.isdecimal()
                    and not aid.startswith("0"))
            print(external_receipt(envelope, witness, expected, int(aid), archive_sha))
            return 0
        result = decide(envelope, witness, expected)
        if not result["valid"]:
            return 2
        print(aggregate(result, witness))  # workflow suppresses private-phase stdout
        return 0 if result["admitted"] is True else 1
    except (Exception, SystemExit, KeyboardInterrupt):
        return 2  # No exception, private evidence or untrusted data in logs.


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
