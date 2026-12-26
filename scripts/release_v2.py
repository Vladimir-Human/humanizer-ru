# START_MODULE_CONTRACT
# PURPOSE: Require two corroborating non-author reviews for every changed component and whole report.
# SCOPE: Pure policy; receiving the authority object is not authentication.
# DEPENDS: Python stdlib; caller binds protected authority and measured evidence independently.
# LINKS: M-CHECK-SCRIPTS; R-RC-DISTRIBUTION.artifacts; R-NOTES-NOT-TEXT.article-comparison.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# evaluate: validates exact multiset, identity, attestation closure and mandatory checks.
# END_MODULE_MAP
"""Release policy v2; pure offline decision core, no file/network I/O.
The authority argument MUST be authenticated externally, outside the candidate.
Neither this module nor its synthetic fixtures authenticate live releases.
"""
from collections import Counter
from hashlib import sha256
import json
import math
import re

POLICY_VERSION = "humanizer-release-v2"
LANES = ("RAW", "ARTICLE")
COHORTS = frozenset(("h4", "h5", "leap", "other"))
COUNT_FIELDS = frozenset(("number", "date", "name", "url", "phone", "quote", "negation"))
REQUIRED_GATES = frozenset((
    "policy_authority", "trusted_seal", "provenance", "complete_inventory",
    "public_audit", "public_matrix", "artifacts", "properties",
    "py_js_parity", "note_split_parity", "note_split_evidence", "offline_units",
    "cli", "mcp", "action_precommit", "extension", "independent_quality",
    "attempt_one", "review_authority",
))
INTENDED_REASONS = frozenset((
    "true_semantic_detection", "true_exact_detection", "supported_manual_check",
    "verified_scope_notice", "prior_false_alarm_removed",
    "verified_duplicate_removed", "verified_replacement",
    "verified_other_field_correction",
))
ADVERSE_REASONS = {
    "regression": frozenset(("candidate_false_alarm", "real_finding_lost",
                             "unsupported_change", "incorrect_report")),
    "unknown": frozenset(("scope_ambiguous", "evidence_missing",
                          "unsupported_change", "review_disagreement")),
}
VERDICTS = frozenset(("intended", "regression", "unknown"))


class Invalid(ValueError):
    pass


def need(ok):
    if not ok:
        raise Invalid("invalid evidence")


def json_value(x):
    if type(x) in (bool, int, str) or x is None:
        return True
    if type(x) is float:
        return math.isfinite(x)
    if type(x) is list:
        return all(json_value(v) for v in x)
    if type(x) is dict:
        return all(type(k) is str and json_value(v) for k, v in x.items())
    return False


def canonical(x):
    need(json_value(x))
    return json.dumps(x, sort_keys=True, ensure_ascii=True, allow_nan=False,
                      separators=(",", ":")).encode("ascii")


def sha(x):
    return sha256(canonical(x)).hexdigest()


def hexstr(x, length=64):
    return type(x) is str and re.fullmatch(r"[0-9a-f]{%d}" % length, x) is not None


def obj(x, keys):
    need(type(x) is dict and set(x) == set(keys))
    return x


def posint(x):
    return type(x) is int and x > 0


def nonneg(x):
    return type(x) is int and x >= 0


def ident(x):
    return type(x) is str and bool(x.strip()) and len(x) <= 256


def exact_bool(x):
    return type(x) is bool


def unique_list(x, valid):
    need(type(x) is list and all(valid(v) for v in x) and len(set(x)) == len(x))
    return set(x)


def indexed(rows, key):
    need(type(rows) is list)
    result = {}
    for r in rows:
        i = key(r)
        need(i not in result)
        result[i] = r
    return result


def lane_key(r):
    need(type(r) is dict and ident(r["pair"]) and r["lane"] in LANES)
    return r["pair"], r["lane"]


def inventory_digest(inventory):
    return sha(sorted(inventory, key=lambda r: r["pair"]))


def observation_record(row):
    """Stable witness for unordered diagnostic bags; retain originals for full semantic review."""
    bound = dict(row)
    for side in ("old", "new"):
        report = row[side]
        if type(report) is dict:
            report = dict(report)
            for key in ("errors", "checks"):
                if type(report.get(key)) is list:
                    report[key] = sorted(report[key], key=canonical)
        bound[side] = report
    return bound


def observation_digest(observations):
    return sha([observation_record(r) for r in sorted(observations, key=lane_key)])


def report_key(report):
    """Full compare object, ignoring only order of the errors/checks multisets."""
    need(type(report) is dict and json_value(report))
    normalized = dict(report)
    counts = report["counts"]
    need(type(counts) is dict and COUNT_FIELDS <= set(counts)
         and all(nonneg(v) for v in counts.values()))
    for ch in ("errors", "checks", "service"):
        need(type(report[ch]) is list)
        for row in report[ch]:
            need(type(row) is dict and all(type(row.get(k)) is str
                                           for k in ("kind", "what", "detail")))
        if ch != "service":  # service array ordering is part of the full report
            normalized[ch] = sorted(canonical(row).decode("ascii") for row in report[ch])
    return normalized


def _component_records(old, new):
    left, right = report_key(old), report_key(new)
    result = {}
    for ch in ("errors", "checks"):
        a, b = Counter(left.pop(ch)), Counter(right.pop(ch))
        for sign, diff in (("-", a - b), ("+", b - a)):
            for row, count in sorted(diff.items()):
                for n in range(count):
                    key = sha([ch, sign, sha(row), n])
                    result[key] = {"channel": ch, "sign": sign,
                                   "survives": b[row] > 0}
    for field in sorted(left.keys() | right.keys()):
        a = [field in left, left.get(field)]
        b = [field in right, right.get(field)]
        if canonical(a) != canonical(b):
            key = sha(["field", field, sha(a), sha(b)])
            result[key] = {"channel": "field", "field": field, "sign": "~"}
    return result


def components(old, new):
    """IDs of all changed occurrences/fields. Kept inside review boundary."""
    return tuple(sorted(_component_records(old, new)))


def report_binding(context, inventory_row, observation):
    """Bind the entire comparison witness and this exact full report."""
    return sha({"context": context, "input": inventory_row,
                "lane": observation["lane"],
                "old": sha(report_key(observation["old"])),
                "new": sha(report_key(observation["new"]))})


def _intended_reason(item, record, parts):
    ch, sign, reason = record["channel"], record["sign"], item["reason"]
    related = item["related"]
    if reason != "verified_replacement" and related is not None:
        return False
    if ch == "field":
        return reason == "verified_other_field_correction"
    if sign == "+":
        if ch == "errors":
            # Scope-only is NOT a true body error; do not permit it as a hard error.
            return reason in ("true_semantic_detection", "true_exact_detection")
        return reason in ("supported_manual_check", "verified_scope_notice")
    if reason == "prior_false_alarm_removed":
        return True
    if reason == "verified_duplicate_removed":
        return record["survives"] is True
    if reason == "verified_replacement":
        return (hexstr(related) and related in parts and related != item["id"]
                and parts[related]["channel"] == ch and parts[related]["sign"] == "+")
    return False


def evaluate(authority, observations, reviews):
    """Return only aggregates. Inputs are trusted operator records + private review
    records; this pure function validates binding, structure, and policy, NOT facts
    or trust establishment. A true admitted bit is an offline policy decision only.
    """
    rc = None
    if type(authority) is dict and type(authority.get("strict")) is dict:
        value = authority["strict"].get("rc")
        if type(value) is int and value in (0, 1, 2):
            rc = value
    result = {"valid": False, "admitted": False, "strict_rc": rc,
              "decision": "INVALID", "changed_reports": 0,
              "intended": 0, "regression": 0, "unknown": 0,
              "report_intended": 0, "report_regression": 0, "report_unknown": 0}
    try:
        obj(authority, ("context", "policy_approved", "inventory", "gates",
                        "strict", "authors", "reviewers", "criteria",
                        "active_attestations"))
        ctx = obj(authority["context"], ("policy", "policy_sha", "base", "candidate",
                  "run", "attempt", "protected_run", "manifest", "artifact",
                  "splitter", "inventory", "comparison"))
        need(ctx["policy"] == POLICY_VERSION and all(hexstr(ctx[k], 40)
             for k in ("base", "candidate")) and ctx["base"] != ctx["candidate"])
        need(all(hexstr(ctx[k]) for k in ("policy_sha", "manifest", "artifact",
                                        "splitter", "inventory", "comparison")))
        need(posint(ctx["run"]) and posint(ctx["protected_run"])
             and ctx["run"] != ctx["protected_run"] and type(ctx["attempt"]) is int
             and ctx["attempt"] == 1)
        need(exact_bool(authority["policy_approved"]))
        gates = authority["gates"]
        obj(gates, REQUIRED_GATES)
        need(all(exact_bool(x) for x in gates.values()))
        strict = obj(authority["strict"], ("rc", "properties_failures", "complete",
                                          "raw_pairs", "article_pairs"))
        need(rc is not None and nonneg(strict["properties_failures"])
             and exact_bool(strict["complete"]) and nonneg(strict["raw_pairs"])
             and nonneg(strict["article_pairs"]))
        authors = unique_list(authority["authors"], ident)
        authorized = unique_list(authority["reviewers"], ident)
        need(authors and len(authorized) >= 2 and not authors & authorized)
        criteria = authority["criteria"]
        need(type(criteria) is dict and all(ident(k) and hexstr(v)
                                             for k, v in criteria.items()))
        active = unique_list(authority["active_attestations"], hexstr)
        inv = indexed(authority["inventory"], lambda r: r["pair"])
        need(inv and ctx["inventory"] == inventory_digest(authority["inventory"]))
        for r in inv.values():
            obj(r, ("pair", "cohort", "source", "raw", "article", "notes"))
            need(ident(r["pair"]) and r["cohort"] in COHORTS and
                 all(hexstr(r[k]) for k in ("source", "raw", "article", "notes")))
        need({r["cohort"] for r in inv.values()} == COHORTS)
        expected = {(p, lane) for p in inv for lane in LANES}
        obs = indexed(observations, lane_key)
        need(set(obs) == expected and ctx["comparison"] == observation_digest(observations))
        need(strict["raw_pairs"] == strict["article_pairs"] == len(inv))
        changed = {}
        for key, r in obs.items():
            obj(r, ("pair", "lane", "source", "answer", "notes", "old", "new"))
            source = inv[key[0]]
            need(r["source"] == source["source"] and r["notes"] == source["notes"]
                 and r["answer"] == source[key[1].lower()])
            parts = _component_records(r["old"], r["new"])
            if parts:
                changed[key] = (parts, report_binding(ctx, source, r))
        # A zero strict comparator cannot coexist with changes/property failures;
        # an exit 1 without either cause is also inconsistent with the witness.
        need(not (rc == 0 and (changed or strict["properties_failures"])))
        need(not (rc == 1 and not (changed or strict["properties_failures"])))
        by_report = {}
        seen = set()
        seen_attestations = set()
        need(type(reviews) is list)
        for r in reviews:
            obj(r, ("pair", "lane", "binding", "reviewer", "whole_verdict",
                    "whole_evidence", "scope_clear", "note_evidence_complete",
                    "components"))
            key = lane_key(r)
            need(key in changed and r["binding"] == changed[key][1])
            need(ident(r["reviewer"]) and r["reviewer"] in authorized
                 and r["reviewer"] not in authors)
            identity = key + (r["reviewer"],)
            need(identity not in seen)
            seen.add(identity)
            evidence_id = sha(r)
            need(evidence_id in active and evidence_id not in seen_attestations)
            seen_attestations.add(evidence_id)
            need(r["whole_verdict"] in VERDICTS and hexstr(r["whole_evidence"])
                 and exact_bool(r["scope_clear"]) and exact_bool(r["note_evidence_complete"]))
            parts = changed[key][0]
            rows = indexed(r["components"], lambda c: c["id"])
            need(set(rows) == set(parts))
            targets = set()
            for cid, item in rows.items():
                obj(item, ("id", "verdict", "reason", "criterion", "criterion_sha",
                           "evidence", "controls", "controls_pass", "related"))
                need(item["verdict"] in VERDICTS and hexstr(item["id"])
                     and hexstr(item["evidence"]) and hexstr(item["controls"])
                     and exact_bool(item["controls_pass"]))
                if item["verdict"] == "intended":
                    need(ident(item["criterion"]) and item["criterion"] in criteria
                         and item["criterion_sha"] == criteria[item["criterion"]]
                         and _intended_reason(item, parts[cid], parts))
                    if item["reason"] == "verified_replacement":
                        target = item["related"]
                        need(target not in targets and rows[target]["verdict"] == "intended")
                        targets.add(target)
                else:
                    need(item["reason"] in ADVERSE_REASONS[item["verdict"]]
                         and item["related"] is None)
                    # A missing criterion cannot be treated as a verified claim.
                    if item["criterion"] is None:
                        need(item["criterion_sha"] is None)
                    else:
                        need(ident(item["criterion"]) and item["criterion"] in criteria
                             and item["criterion_sha"] == criteria[item["criterion"]])
            by_report.setdefault(key, []).append((r, rows))
        # Externally authenticated *current* attestation set is closed world.
        # Dropping a dissenting live receipt is not valid.
        need(seen_attestations == active)
        counts = {"intended": 0, "regression": 0, "unknown": 0,
                  "report_intended": 0, "report_regression": 0, "report_unknown": 0}
        for key, (parts, _) in changed.items():
            votes = by_report.get(key, [])
            all_rows = [r for r, _ in votes]
            need(len(votes) <= 2)
            two = (len(votes) == 2 and len({r["whole_evidence"] for r in all_rows}) == 2)
            scope = (two and all(r["scope_clear"] is True and
                                 r["note_evidence_complete"] is True for r in all_rows))
            labels = []
            for cid in parts:
                findings = [rows[cid] for _, rows in votes]
                if any(c["verdict"] == "regression" for c in findings):
                    label = "regression"
                elif (scope and all(c["verdict"] == "intended" and
                                   c["controls_pass"] is True for c in findings)
                      and len({c["evidence"] for c in findings}) == 2
                      and len({(c["criterion"], c["criterion_sha"], c["reason"],
                                c["related"]) for c in findings}) == 1):
                    label = "intended"
                else:
                    label = "unknown"
                counts[label] += 1
                labels.append(label)
            # Whole-report review is separate: do not count all its components as
            # regressions simply because an independent whole-report concern exists.
            if ("regression" in labels or
                    any(r["whole_verdict"] == "regression" for r in all_rows)):
                counts["report_regression"] += 1
            elif (scope and set(labels) == {"intended"} and
                  all(r["whole_verdict"] == "intended" for r in all_rows)):
                counts["report_intended"] += 1
            else:
                counts["report_unknown"] += 1
        mandatory = (authority["policy_approved"] is True and all(gates.values())
                     and strict["complete"] is True and strict["properties_failures"] == 0
                     and rc != 2)
        if counts["regression"] or counts["report_regression"]:
            decision = "REGRESSION"
        elif counts["unknown"] or counts["report_unknown"]:
            decision = "UNKNOWN"
        elif not mandatory:
            decision = "MANDATORY_BLOCK"
        elif changed:
            decision = "PASS_INTENDED_DELTA"
        else:
            decision = "PASS_NO_DELTA"
        return {"valid": True, "admitted": decision.startswith("PASS_"),
                "strict_rc": rc, "decision": decision,
                "changed_reports": len(changed), **counts}
    except (Invalid, KeyError, TypeError, ValueError, AttributeError,
            OverflowError, RecursionError):
        # Fixed output only; no identifiers, private report data, paths or evidence.
        return result
