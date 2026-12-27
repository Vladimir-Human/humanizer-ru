"""Private, offline *preparation* of old-format v2 reviews. No admission or signing.

# START_MODULE_CONTRACT
# PURPOSE: Group only identical input/report witnesses and expand explicit independent reviews.
# SCOPE: Private operator workspace, before authentication, never inside the policy image.
# DEPENDS: Unchanged companion release_v2.py; Python standard library.
# LINKS: M-CHECK-SCRIPTS; R-RC-DISTRIBUTION.artifacts; R-NOTES-NOT-TEXT.article-comparison.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# prepare: validate inventory, produce exact groups with reviewable occurrence display.
# worksheet: produce a blank per-case form. No reviewed membership or claim is pre-filled.
# expand: replay plan, check coverage/claims and operator-supplied original artifact bytes.
# main: create-only JSON files; aggregate exit status, never a release decision.
# END_MODULE_MAP
"""
import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    import release_v2 as P
finally:
    if __name__ == "__main__":
        sys.path.pop(0)

PLAN = "humanizer-review-preparation/1"
SHEET = "humanizer-review-worksheet/1"
ITEM = ("id", "verdict", "reason", "criterion", "criterion_sha", "evidence", "controls",
        "controls_pass", "related")
WHOLE = ("whole_verdict", "whole_evidence", "scope_clear", "note_evidence_complete")


def need(ok):
    if not ok:
        raise ValueError("invalid review preparation")


def _checked(fn):
    """Data errors are deliberately opaque, including private keys and filenames."""
    from functools import wraps
    @wraps(fn)
    def checked(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError, OSError,
                RecursionError, OverflowError):
            raise ValueError("invalid review preparation") from None
    return checked


def _occurrences(old, new):
    # In the policy a diagnostic occurrence is an index into a multiset delta,
    # not into the full channel array. Display the exact row (including extensions)
    # rather than inferring its identity from a lossy kind/what/detail projection.
    records = P._component_records(old, new)
    if not records:
        return []
    display = {}
    for ch in ("errors", "checks"):
        a, b = (Counter(P.canonical(r).decode("ascii") for r in side[ch]) for side in (old, new))
        for sign, diff in (("-", a - b), ("+", b - a)):
            for serialized, count in diff.items():
                for n in range(count):
                    cid = P.sha([ch, sign, P.sha(serialized), n])
                    display[cid] = dict(id=cid, **records[cid], index=n,
                                        diagnostic=json.loads(serialized))
    for cid, part in records.items():
        if part["channel"] == "field":
            field = part["field"]
            display[cid] = dict(id=cid, **part, old=[field in old, deepcopy(old.get(field))],
                                new=[field in new, deepcopy(new.get(field))])
    need(set(display) == set(records))
    return [display[k] for k in sorted(display)]


def _snapshot(authority, cross_lane, cases):
    # inventory/comparison in context already bind the complete policy witnesses.
    # Per-case id ALSO commits to literal report arrays (not just policy bags).
    rest = {k: v for k, v in authority.items() if k != "inventory"}
    return P.sha([PLAN, rest, cross_lane, [[c["id"], c["members"]] for c in cases]])


@_checked
def prepare(authority, observations, *, cross_lane=False):
    """Authority is the operator's pre-authentication skeleton; never strip live votes."""
    need(type(cross_lane) is bool and authority["active_attestations"] == [])
    # Use the exact existing validator for the entire inventory and comparison,
    # including unchanged lanes, strict totals, input joins and mandatory fields.
    # 'valid' is a structural result, NOT admission. Failed gates stay failed.
    check = P.evaluate(authority, observations, [])
    need(check["valid"] is True and authority["strict"]["complete"] is True
         and check["strict_rc"] in (0, 1))
    inv = {r["pair"]: r for r in authority["inventory"]}
    by_lane = {P.lane_key(row): row for row in observations} if cross_lane else {}
    both_eligible = {}
    groups = {}
    for obs in sorted(observations, key=P.lane_key):
        occ = _occurrences(obs["old"], obs["new"])
        if not occ:
            continue
        row = inv[obs["pair"]]
        scope = obs["lane"]
        if cross_lane and row["raw"] == row["article"]:
            if row["pair"] not in both_eligible:
                r = by_lane[row["pair"], "RAW"]
                a = by_lane[row["pair"], "ARTICLE"]
                both_eligible[row["pair"]] = (P.canonical([r["old"], r["new"]]) ==
                                              P.canonical([a["old"], a["new"]]))
            if both_eligible[row["pair"]]:
                scope = "BOTH"
        material = {k: row[k] for k in ("cohort", "source", "raw", "article", "notes")}
        material.update(scope=scope, answer=obs["answer"], old=obs["old"], new=obs["new"])
        exact = P.canonical(material)  # typed equality, full reports incl. service/extra fields
        if exact not in groups:
            groups[exact] = dict(id=P.sha([PLAN, material]), **deepcopy(material),
                                 members=[], occurrences=occ)
        groups[exact]["members"].append(dict(pair=obs["pair"], lane=obs["lane"],
                                            binding=P.report_binding(authority["context"], row, obs)))
    cases = sorted(groups.values(), key=lambda c: c["id"])
    need(len({c["id"] for c in cases}) == len(cases))
    nr = sum(len(c["members"]) for c in cases)
    nc = sum(len(c["members"]) * len(c["occurrences"]) for c in cases)
    reduced = sum(len(c["occurrences"]) for c in cases)
    need(nr == check["changed_reports"] and nc == check["unknown"])
    counts = dict(changed_reports=nr, changed_components=nc, cases=len(cases),
                  case_components=reduced, legacy_whole_judgments=2*nr,
                  batch_whole_judgments=2*len(cases), legacy_component_judgments=2*nc,
                  batch_component_judgments=2*reduced)
    return dict(schema=PLAN, snapshot=_snapshot(authority, cross_lane, cases),
                cross_lane=cross_lane, counts=counts, cases=cases)


@_checked
def worksheet(plan, reviewer):
    """One form per reviewer. Neither the worksheet nor its hashes are evidence."""
    need(plan["schema"] == PLAN and P.hexstr(plan["snapshot"]) and P.ident(reviewer))
    entries = []
    for c in plan["cases"]:
        entries.append(dict(case=c["id"], reviewed_members=[], **dict.fromkeys(WHOLE),
                            components=[dict(dict.fromkeys(ITEM), id=r["id"])
                                        for r in c["occurrences"]]))
    return dict(schema=SHEET, snapshot=plan["snapshot"], reviewer=reviewer, entries=entries)


def _artifact(ref, artifacts, used, *, control=False):
    # A control may be explicitly cited again. Its boolean result is never inherited.
    # Evidence must not be reassigned to another slot or used as a control.
    need(P.hexstr(ref))
    if ref in used:
        need(control and used[ref] == "control")
        return
    if callable(artifacts):
        data = artifacts(ref)
    else:
        need(type(artifacts) is dict)
        data = artifacts[ref]
    need(type(data) is bytes and data and sha256(data).hexdigest() == ref)
    used[ref] = "control" if control else "evidence"


def _validate_items(c, entry, criteria, artifacts, used):
    parts = {r["id"]: r for r in c["occurrences"]}
    items = P.indexed(entry["components"], lambda r: r["id"])
    need(items.keys() == parts.keys())
    targets = set()
    for cid, item in items.items():
        P.obj(item, ITEM)
        verdict, rule = item["verdict"], item["criterion"]
        need(verdict in P.VERDICTS and type(item["controls_pass"]) is bool)
        if rule is None:
            need(verdict != "intended" and item["criterion_sha"] is None)
        else:
            need(P.ident(rule) and rule in criteria and criteria[rule] == item["criterion_sha"])
        if verdict == "intended":
            need(P._intended_reason(item, parts[cid], parts))
            if item["reason"] == "verified_replacement":
                target = item["related"]
                need(target not in targets and items[target]["verdict"] == "intended")
                targets.add(target)
        else:
            need(item["reason"] in P.ADVERSE_REASONS[verdict] and item["related"] is None)
        _artifact(item["evidence"], artifacts, used)
        _artifact(item["controls"], artifacts, used, control=True)


@_checked
def expand(authority, observations, plan, sheets, artifacts):
    """Return only ordinary, unsigned legacy rows. No mutation, votes or proofs invented.

    artifacts: digest -> pre-existing bytes, or read-only callable returning those bytes.
    A content check does not authenticate the author, correctness, or control execution.
    Operator must verify these and authenticate the exact rows by the existing process.
    """
    rebuilt = prepare(authority, observations, cross_lane=plan["cross_lane"])
    need(P.canonical(rebuilt) == P.canonical(plan))
    need(type(sheets) is list and (len(sheets) == 2 or (not plan["cases"] and not sheets)))
    cases = {c["id"]: c for c in rebuilt["cases"]}
    expected = {(m["pair"], m["lane"]): (cid, m)
                for cid, c in cases.items() for m in c["members"]}
    used, people, result = {}, set(), []
    for sheet in sheets:
        P.obj(sheet, ("schema", "snapshot", "reviewer", "entries"))
        who = sheet["reviewer"]
        need(sheet["schema"] == SHEET and sheet["snapshot"] == rebuilt["snapshot"]
             and P.ident(who) and who in authority["reviewers"] and who not in authority["authors"]
             and who not in people and type(sheet["entries"]) is list)
        people.add(who)
        seen = set()
        for entry in sheet["entries"]:
            P.obj(entry, ("case", "reviewed_members", *WHOLE, "components"))
            cid = entry["case"]
            c = cases[cid]
            need(type(entry["reviewed_members"]) is list and entry["reviewed_members"]
                 and entry["whole_verdict"] in P.VERDICTS
                 and type(entry["scope_clear"]) is bool and type(entry["note_evidence_complete"]) is bool)
            _artifact(entry["whole_evidence"], artifacts, used)
            _validate_items(c, entry, authority["criteria"], artifacts, used)
            for m in entry["reviewed_members"]:
                P.obj(m, ("pair", "lane", "binding"))
                key = P.lane_key(m)
                need(key not in seen and expected[key][0] == cid
                     and m["binding"] == expected[key][1]["binding"])
                seen.add(key)
                result.append(dict(**m, reviewer=who, **{k: entry[k] for k in WHOLE},
                                   components=deepcopy(entry["components"])))
        need(seen == expected.keys())
    return sorted(result, key=lambda r: (r["pair"], r["lane"], r["reviewer"]))


def _pairs(items):
    d = {}
    for k, v in items:
        need(k not in d)
        d[k] = v
    return d


def _bad_number(_):
    raise ValueError("invalid number")


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=_pairs, parse_constant=_bad_number)


def _private_output(path, value):
    if type(value) is dict and value.get("schema") in (SHEET, PLAN):
        # Human-facing forms: UTF-8, indented, Russian report text readable as-is.
        # A literal unpaired surrogate is still representable as a JSON escape.
        data = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
                .encode("utf-8", "backslashreplace") + b"\n")
    else:
        data = P.canonical(value) + b"\n"  # legacy rows in their canonical encoding
    # A pre-existing target (including a dangling symlink) is never replaced.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    except BaseException:
        os.unlink(path)
        raise


def _reader(directory):
    root = Path(directory)
    need(root.is_dir() and not root.is_symlink())
    def load(ref):
        need(P.hexstr(ref))
        path = root / ref
        need(stat.S_ISREG(path.lstat().st_mode))
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) |
                     getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "rb") as f:
            need(stat.S_ISREG(os.fstat(fd).st_mode))
            return f.read()
    return load


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local review preparation only; never signs or admits.")
    commands = parser.add_subparsers(dest="command", required=True)
    def sub(name, args):
        cmd = commands.add_parser(name)
        for arg in args.split():
            cmd.add_argument(arg)
        return cmd
    sub("prepare", "authority observations out").add_argument("--cross-lane", action="store_true")
    sub("worksheet", "plan reviewer out")
    sub("expand", "authority observations plan sheet_a sheet_b artifact_dir out")
    ns = parser.parse_args(argv)
    try:
        if ns.command == "prepare":
            out = prepare(_load(ns.authority), _load(ns.observations), cross_lane=ns.cross_lane)
        elif ns.command == "worksheet":
            out = worksheet(_load(ns.plan), ns.reviewer)
        else:
            out = expand(_load(ns.authority), _load(ns.observations), _load(ns.plan),
                         [_load(ns.sheet_a), _load(ns.sheet_b)], _reader(ns.artifact_dir))
        _private_output(ns.out, out)
        return 0
    except (ValueError, OSError, KeyError, TypeError, RecursionError, OverflowError):
        return 2  # no raw material, paths, receipts or success/approval claims


if __name__ == "__main__":
    raise SystemExit(main())
