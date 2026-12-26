#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Check facts and paste invariants on both sides of public edits; --against REF
#          compares errors AND checks per edit, including multiplicity and changed wording.
# SCOPE: No archive access by default. --isolated runs the full original corpus/output
#        checks and emits counters only. Public changes require explicit ID-by-ID review;
#        a reviewed difference never waives a property failure or an isolated regression.
#        Isolated comparisons gate both raw answers and R-NOTES-NOT-TEXT article bodies.
# DEPENDS: Python 3.8+ stdlib; check_inputs.py; git for --against and the isolated inventory.
# LINKS: M-CHECK-SCRIPTS; R-FACTS; R-PASTE; R-HOLDOUT; V-M-CHECK-SCRIPTS.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# eval_texts / eval_pairs: unique texts and all saved edits from an explicit archive snapshot.
# public_edits: unique named texts and all approved edit IDs, without visiting the archive.
# properties: texts, check_facts, clean_paste -> {property: [failures]}.
# differences / against: multiset diff by channel and cause, plus per-system flip counts.
# report_changes: aggregate frequencies; details and reviewed IDs in public mode only.
# _load_article_splitter / _article_delta: same complete source; both engines see the same body.
# _h4_flip: fixed count-only evidence for added errors on indexed H4 flips; never a waiver.
# main: CLI [--isolated] [--against REF [--rows FILE] [--audited ID ...]] [--show N].
# END_MODULE_MAP
"""Проверить свойства скриптов и сравнить ошибки и предупреждения с базовой версией."""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import random
import re
import subprocess
import sys
import tempfile
from itertools import zip_longest
from pathlib import Path, PurePosixPath
from typing import Dict, NamedTuple, Optional

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "humanizer-ru" / "scripts"
EVAL = ROOT / "eval"
sys.path.insert(0, str(ROOT / "scripts"))
import check_inputs as inputs  # noqa: E402
sys.path.pop(0)

load = inputs.load
is_holdout5 = inputs.is_holdout5

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")


# START_BLOCK_DATA
def eval_texts(snapshot=None) -> Dict[str, str]:
    """Every corpus source (including unpaired ones) and every edit, each distinct text once."""
    sources, pairs = snapshot if snapshot is not None else inputs.archive(EVAL, probes=False)
    out = {text: key for key, text in sources.items()}
    for label, _, edit in pairs:
        out.setdefault(edit, label)
    return out


def eval_pairs(snapshot=None):
    _, pairs = snapshot if snapshot is not None else inputs.archive(EVAL, probes=False)
    for label, before, after in pairs:
        path = PurePosixPath(label)
        run, *folders, filename = path.parts
        # Include outputs/probes and every intervening directory; equal leaf IDs
        # in different lanes are independent comparisons.
        yield run, "/".join(folders), PurePosixPath(filename).stem, before, after


# Independent release-specific aggregate witness, not a list of member IDs.
# A matching count does not replace the per-path and per-source checks below.
H4_WITNESS = (36, 289)
# Independent historical witnesses: exact run only. These public counts do not
# authenticate anything; check_inputs authenticates byte content and ownership.
H5_RUN = "holdout5-2026-11-17"
H5_WITNESS = (14, 4, 56)  # distinct originals, output lanes, answer paths
LEAP_RUN = "leap-style-2026-11-13"
LEAP_WITNESS = (24, 2, 3, 144)  # distinct originals, outer arms, lanes per arm, answers


class ArchiveCoverage:
    def __init__(self):
        self.joined, self.history, self.corpus, self.compared = set(), set(), set(), set()
        self.index = None
        self.registered_h5 = {}  # results-relative answer path -> qualified source path
        self.registered_leap = {}
        self.h4_flip_counts = None
        self.witness = None  # Optional closed-run observer, never consulted for strict admission.
        self.article_compared = set()
        self.article_counts = collections.Counter()

    def cohort(self, key):
        # Authenticated joins take precedence over a coincident global stem.
        if key in self.registered_leap:
            return "leap"
        if key in self.registered_h5:
            return "h5"
        group = self.index.get(PurePosixPath(key).stem) if self.index is not None else None
        return {"holdout4": "h4", "holdout5": "h5"}.get(group)

    def protected(self, key):
        return self.cohort(key) is not None


def _full_comparison_snapshot(legacy, coverage):
    wide = inputs.archive(EVAL, probes=True, inventory=coverage)
    wide_sources, wide_pairs = wide
    by_key = {key: (source, answer) for key, source, answer in wide_pairs}
    narrow = {key: source for key, source, _ in legacy[1]}
    # Registered H5 outputs are in both scopes, never probe-only. Independently
    # verify each consumer got the qualified source (not a global homonym).
    if (len(narrow) != len(legacy[1]) or
            any(k not in by_key or k not in narrow or s not in wide_sources or s not in legacy[0]
                or by_key[k][0] != wide_sources[s] or narrow[k] != legacy[0][s]
                for k, s in coverage.registered_h5.items()) or
            not coverage.registered_h5.keys().isdisjoint(coverage.registered_leap) or
            any(k.partition("/")[0] == LEAP_RUN for keys in (narrow, legacy[0]) for k in keys) or
            any(k not in by_key or s not in wide_sources or by_key[k][0] != wide_sources[s]
                for k, s in coverage.registered_leap.items()) or
            set(by_key) != coverage.joined or len(by_key) != len(wide_pairs) or
            any(wide_sources.get(key) != text for key, text in legacy[0].items()) or
            any(by_key.get(key) != (source, answer) for key, source, answer in legacy[1])):
        raise inputs.VerificationError("Не совпал состав обязательного архива.")
    return wide


def _archive_coverage(c, emit):
    # Sorted/printed data are never supplied by the index, filesystem or engine.
    def summarize(label, wanted, got):
        emit("  Покрытие [%s]: ожидается %d; сравнено %d." % (label, len(wanted), len(got)))
        return wanted == got

    complete = summarize("all", c.joined, c.compared)
    emit("  Сопоставлены все доступные пары: %d." % int(complete))
    if c.index is None:
        _emit_h4_flip(None, emit)
        emit("  Индекс корпуса не подтверждён: 1. Защищённая база не подтверждена: 1.")
        return False

    unknown_history = c.history - c.joined
    emit("  Исторических ответов без пары: %d." % len(unknown_history))
    # A pin proves the identity of an orphan, not the contents of its absent prior source.
    # Where there is no index assignment, its protection status is also not proven.
    uncertain = {k for k in unknown_history if c.protected(k) or inputs.protected_label(k)
                 or PurePosixPath(k).stem not in c.index}
    emit("  Не исключён пропуск защищённого исходника для ответов: %d." % len(uncertain))
    legacy_h5 = {k for k in c.history if k not in c.registered_leap and inputs.is_holdout5(k)}
    emit("  Исторические признаки [h5]: ответов %d; без пары %d; исходников с префиксом %d."
         % (len(legacy_h5), len(legacy_h5 - c.joined),
            sum(inputs.is_holdout5(name) for name in c.corpus)))
    complete = complete and c.history == c.joined and not uncertain
    # The two authenticated maps and the global index are distinct namespaces.
    registered = c.registered_h5.keys() | c.registered_leap.keys()
    history_global, compared_global = c.history - registered, c.compared - registered
    for label, group in (("h4", "holdout4"), ("h5-index", "holdout5")):
        members = {name for name, value in c.index.items() if value == group}
        if group == "holdout5" and not members:
            continue  # A separate registered source needs no global index row.
        wanted = {k for k in history_global if PurePosixPath(k).stem in members}
        got = {k for k in compared_global if PurePosixPath(k).stem in members}
        paths_match = summarize(label, wanted, got)
        on_disk = members & c.corpus
        answered = {PurePosixPath(k).stem for k in got}
        known = bool(members) and members == on_disk == answered and paths_match
        if group == "holdout4":
            known = known and (len(members), len(wanted)) == H4_WITNESS
        emit("  Источники [%s]: в индексе %d; в корпусе %d; с парой %d; подтверждено %d."
             % (label, len(members), len(on_disk), len(answered), int(known)))
        if group == "holdout4":
            _emit_h4_flip(c.h4_flip_counts if known else None, emit)
        complete = complete and known

    # Reconstruct each exact run's selected history and actual comparisons
    # independently of the loader's map. A count alone never proves membership.
    def registered_witness(label, run, source_dir, links, witness):
        wanted = {k for k in c.history if k.partition("/")[0] == run}
        got = {k for k in c.compared if k.partition("/")[0] == run}
        paths_match = summarize(label, wanted, got)
        source_count, *widths, answer_count = witness
        lanes = collections.defaultdict(set)
        shape_ok = True
        for key, source in links.items():
            parts = key.split("/")
            lane = tuple(parts[2:-1])
            name = parts[-1]
            if (parts[:2] != [run, "outputs"] or len(lane) != len(widths)
                    or any(p in ("", ".", "..") for p in lane)
                    or not name.endswith(".txt") or not name[:-4]
                    or source != "/".join((run, source_dir, name))):
                shape_ok = False
                continue
            lanes[lane].add(source)
        originals = set(links.values())
        shape_ok = (shape_ok and len(originals) == source_count and len(links) == answer_count
                    and bool(lanes) and all(keys == originals for keys in lanes.values()))
        for depth, width in enumerate(widths):
            children = collections.defaultdict(set)
            for lane in lanes:
                children[lane[:depth]].add(lane[depth])
            shape_ok = shape_ok and all(len(keys) == width for keys in children.values())
        known = paths_match and wanted == links.keys() and shape_ok
        emit("  Источники [%s]: в реестре %d; линий %d; ответов %d; подтверждено %d."
             % (label, len(originals), len(lanes), len(links), int(known)))
        return known

    h5_ok = registered_witness("h5", H5_RUN, "sources", c.registered_h5, H5_WITNESS)
    # Only an explicit in-process test fixture may replace the pinned run with None.
    leap_ok = (registered_witness("leap", LEAP_RUN, "texts", c.registered_leap, LEAP_WITNESS)
               if LEAP_RUN is not None else not c.registered_leap)
    complete = complete and h5_ok and leap_ok

    def nested(k):
        folders = PurePosixPath(k).parts[1:-1]
        return ("outputs" in folders and (folders.index("outputs") > 0 or len(folders) > 2)
                and c.protected(k))

    # A genuine empty layout bucket is not a missing corpus set; still check exact identities.
    nested_match = summarize("protected-nested-outputs", {k for k in c.history if nested(k)},
                             {k for k in c.compared if nested(k)})
    complete = complete and nested_match
    emit("  Защищённая база не подтверждена: %d." % int(not complete))
    return complete


def public_edits():
    pairs, controls = inputs.public_cases(ROOT)
    labels = collections.defaultdict(list)
    edits = []
    for key, before, after in pairs:
        labels[before].append(key + " (исходник)")
        labels[after].append(key + " (правка)")
        edits.append(("public", "acceptance", key, before, after))
    return {text: ", ".join(names) for text, names in labels.items()}, edits, controls
# END_BLOCK_DATA


# START_BLOCK_PROPERTIES
INVISIBLE = [chr(c) for c in (0x200B, 0x2060, 0xFEFF, 0x00AD)]
CITATIONS = [" :contentReference[oaicite:3]{index=3}", " " + chr(0x3010) + "4" + chr(0x2020) + "source" + chr(0x3011),
             " [cite: 2]"]


def _channels(report):
    for channel in ("errors", "checks"):
        if not isinstance(report.get(channel), list):
            raise inputs.VerificationError("В отчёте нет списка ошибок или предупреждений.")
        yield channel, report[channel]


def _issues(report, *, include_checks=True):
    issues = []
    for channel, rows in _channels(report):
        if channel == "errors" or include_checks:
            issues.extend((item["kind"], item["what"], item["detail"]) for item in rows[:3])
    return issues


def _code_spans(text: str, cp) -> list:
    fence_fn = getattr(cp, "_code_fence_spans", None)
    inline_fn = getattr(cp, "_inline_code_spans", None)
    fences = list(fence_fn(text)) if callable(fence_fn) else []
    inlines = list(inline_fn(text, fences)) if callable(inline_fn) else []
    return sorted(fences + inlines)


def _has_emoji_or_joiner(s: str) -> bool:
    return any(ord(c) in (0x200D, 0xFE0F, 0xFE0E) or ord(c) >= 0x1F000 for c in s)


def _inject_garbage(cleaned: str, cp, rnd: random.Random):
    """Insert INVISIBLE chars and a CITATIONS token strictly outside code spans and emoji ZWJ clusters."""
    code_spans = _code_spans(cleaned, cp)
    eligible = []
    for m in re.finditer(r"\S+", cleaned):
        ws, we = m.span()
        word = m.group(0)
        if "`" in word or "~" in word:
            continue
        if any(s <= we and ws <= e for s, e in code_spans):
            continue
        if _has_emoji_or_joiner(cleaned[max(0, ws - 1):min(len(cleaned), we + 1)]):
            continue
        eligible.append((ws, we))

    inserts = []
    if eligible:
        for _ in range(3):
            ws, we = rnd.choice(eligible)
            pos = rnd.randrange(ws, we + 1)
            inserts.append((pos, 0, rnd.choice(INVISIBLE)))

    body_end = len(cleaned.rstrip())
    cit_pos = None
    if body_end > 0 and not any(s < body_end <= e for s, e in code_spans):
        cit_pos = body_end
    elif eligible:
        cit_pos = eligible[-1][1]
    if cit_pos is not None:
        inserts.append((cit_pos, 1, rnd.choice(CITATIONS)))

    if not inserts:
        return None
    dirty = cleaned
    for pos, _order, tok in sorted(inserts, key=lambda item: (item[0], item[1]), reverse=True):
        dirty = dirty[:pos] + tok + dirty[pos:]
    return dirty


# START_CONTRACT: properties
# PURPOSE: Run the invariants of both scripts over the texts.
# INPUTS: texts {text: name}; cf, cp: check_facts and clean_paste modules (a test passes broken ones).
# OUTPUTS: {property: [(name, detail)]}; an empty dict means every property held.
# SIDE_EFFECTS: none (deterministic per-text sha256 seed picks where garbage goes outside code/emoji).
# END_CONTRACT: properties
def properties(texts: Dict[str, str], cf, cp) -> Dict[str, list]:
    if not texts:
        raise inputs.VerificationError("Нет текстов для проверки свойств.")
    fails: Dict[str, list] = collections.defaultdict(list)
    for text, name in texts.items():
        rnd = random.Random(hashlib.sha256(text.encode("utf-8")).digest())
        try:
            issues = _issues(cf.compare(text, text))
            if issues:
                fails["same text has errors or checks"].append((name, issues))
            crlf = text.replace("\r\n", "\n").replace("\n", "\r\n")
            for label, variant in (("CRLF", crlf), ("BOM", chr(0xFEFF) + text),
                                   ("NBSP", text.replace(" ", chr(0xA0))), ("blank lines", text.rstrip() + "\n\n")):
                issues = _issues(cf.compare(text, variant))
                if issues:
                    fails["%s changes facts" % label].append((name, issues))
            cleaned, _ = cp.clean(text)
            again, counts = cp.clean(cleaned)
            if again != cleaned:
                fails["second clean changes text"].append((name, counts))
            issues = _issues(cf.compare(text, cleaned), include_checks=False)
            if issues:
                fails["clean loses facts"].append((name, issues))
            # Paste garbage put into prose (outside code spans and emoji ZWJ clusters) must come out cleanly.
            dirty = _inject_garbage(cleaned, cp, rnd)
            if dirty is not None:
                result, _ = cp.clean(dirty)
                if result != cleaned:
                    at = next((k for k, (x, y) in enumerate(zip(cleaned, result)) if x != y),
                              min(len(cleaned), len(result)))
                    fails["garbage left after clean"].append((name, repr(result[max(0, at - 30):at + 30])))
        except Exception as exc:  # a crash on a real text is a failure of its own, not the end of the run
            fails["crash"].append((name, type(exc).__name__))
    return dict(fails)
# END_BLOCK_PROPERTIES


# START_BLOCK_AGAINST
class Change(NamedTuple):
    # The first seven columns also describe a legacy +/- error row.
    sign: str
    run: str
    system: str
    name: str
    kind: str
    what: str
    detail: str
    channel: str = "errors"
    previous: Optional[str] = None


def _baseline(ref):
    if not ref.strip() or ref.startswith("-") or ":" in ref:
        raise inputs.VerificationError("Укажите базовую ревизию для --against.")
    try:
        proc = subprocess.run(["git", "-C", str(ROOT), "show", "%s:skills/humanizer-ru/scripts/check_facts.py" % ref],
                              capture_output=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise inputs.VerificationError("Не удалось прочитать базовую версию из Git.") from exc
    if proc.returncode or not proc.stdout.strip():
        raise inputs.VerificationError("Базовая версия недоступна или файл пуст.")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "check_facts_ref.py"
        path.write_bytes(proc.stdout)
        return load("check_facts_ref", path)


def _messages(report):
    causes = collections.defaultdict(collections.Counter)
    for channel, entries in _channels(report):
        for row in entries:
            kind, what, detail = row["kind"], row["what"], row["detail"]
            if not all(isinstance(s, str) for s in (kind, what, detail)):
                raise inputs.VerificationError("Неверный формат сообщения сверки.")
            causes[channel, kind, what][detail] += 1
    return causes


def differences(identity, before, after):
    """Cancel exact matches first. Only a change within one cause can be a wording change."""
    old, new = _messages(before), _messages(after)
    for cause in sorted(old.keys() | new.keys()):
        channel, kind, what = cause
        removed = sorted((old[cause] - new[cause]).elements())
        added = sorted((new[cause] - old[cause]).elements())
        for previous, current in zip_longest(removed, added):
            sign = "+" if previous is None else "-" if current is None else "~"
            detail = previous if current is None else current
            yield Change(sign, *identity, kind, what, detail, channel, previous)


# Fixed public vocabulary: a future or malformed engine kind must not expose
# arbitrary archive strings via an aggregate key. "other" never drops a change.
_ARCHIVE_KINDS = (
    "added", "changed", "date_binding", "direction", "fewer", "hedge",
    "inverted", "lost", "modality", "negation", "punctuation", "service_boundary",
    "swap", "tax_binding", "unit", "unquoted",
)


def _report_key(report):
    # Ignore only order within the two diagnostic multisets. Missing fields, extra row
    # fields, different JSON types and changes in service/receipt/counts remain observable.
    def encode(obj):
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))

    return (encode({k: v for k, v in report.items() if k not in ("errors", "checks")}),
            tuple(sorted(encode(row) for row in report["errors"])),
            tuple(sorted(encode(row) for row in report["checks"])))


# Isolated H4 report only. These labels come from the PUBLIC compare contract.
# No report-provided string may become a label or be retained in this tally.
_H4_GROUPS = ("number", "calendar", "contact_link", "other")
_H4_OUTCOMES = ("prior_check_removed", "edit_only_integer", "both_integer", "unknown")
_H4_GROUP_OF = {
    "\u0447\u0438\u0441\u043b\u043e": "number", "\u0434\u0430\u0442\u0430": "calendar",
    "\u0441\u0441\u044b\u043b\u043a\u0430": "contact_link",
    "\u043f\u043e\u0447\u0442\u0430": "contact_link",
    "\u0442\u0435\u043b\u0435\u0444\u043e\u043d": "contact_link",
}


def _h4_flip(tally, before, after, source, edit, changes):
    # The caller already compared this pair. Do not run another parser or read
    # another file. Rows and engine output are neither returned nor modified.
    tally["flip_pairs"] += 1
    added = [r for r in changes if (r.channel, r.sign, r.kind) == ("errors", "+", "added")]
    tally["pairs_with_added"] += bool(added)
    tally["added_findings"] += len(added)
    if not added:
        return

    def checks(report):
        return collections.Counter((r["kind"], r["what"], r["detail"]) for r in report["checks"])

    removed = checks(before) - checks(after)
    for r in added:
        group = _H4_GROUP_OF.get(r.what, "other")
        key = r.kind, r.what, r.detail
        outcome = "unknown"
        if group != "other" and r.detail and removed[key]:
            # Coincidence of report rows is not proof that a check was promoted.
            removed[key] -= 1
            outcome = "prior_check_removed"
        elif (group == "number" and re.fullmatch(r"[0-9]+", r.detail)
              and edit.count(r.detail) == 1 and r.detail in edit.split()):
            # A deliberately weak, raw-spelling witness. Never claim that the
            # number or its role/meaning is new, including when written in words.
            if r.detail not in source:
                outcome = "edit_only_integer"
            elif source.count(r.detail) == 1 and r.detail in source.split():
                outcome = "both_integer"
        tally[group, outcome] += 1


def _emit_h4_flip(tally, emit):
    if tally is None:
        emit("  h4_flip available=0")
        return
    emit("  h4_flip available=1 flip_pairs=%d pairs_with_added=%d added_findings=%d" %
         (tally["flip_pairs"], tally["pairs_with_added"], tally["added_findings"]))
    for group in _H4_GROUPS:
        emit("    h4_flip " + group + " " +
             " ".join("%s=%d" % (k, tally[group, k]) for k in _H4_OUTCOMES))


def _count_archive_delta(stats, protected, changed, flipped, unflipped, changes):
    prefix = ("archive", protected)
    stats[prefix + ("pairs",)] += 1
    stats[prefix + ("changed",)] += changed
    stats[prefix + ("clean_error",)] += flipped
    stats[prefix + ("error_clean",)] += unflipped
    for row in changes:
        kind = row.kind if row.kind in _ARCHIVE_KINDS else "other"
        group = prefix + (row.channel, kind)
        stats[group + (row.sign,)] += 1
        if flipped and row.channel == "errors":
            stats[group + ("on_flip",)] += 1


def _emit_archive_delta(stats, emit):
    for protected, label in ((True, "защищённые"), (False, "незащищённые")):
        prefix = ("archive", protected)
        emit("  %s: пар %d; с изменениями %d; без ошибок → с ошибками %d; "
             "с ошибками → без ошибок %d." % (label, stats[prefix + ("pairs",)],
                 stats[prefix + ("changed",)], stats[prefix + ("clean_error",)],
                 stats[prefix + ("error_clean",)]))
        for channel in ("errors", "checks"):
            for kind in _ARCHIVE_KINDS + ("other",):
                group = prefix + (channel, kind)
                plus, minus, wording = (stats[group + (key,)] for key in ("+", "-", "~"))
                if plus or minus or wording:
                    line = "    %s/%s: +%d -%d ~%d" % (channel, kind, plus, minus, wording)
                    if channel == "errors":
                        line += "; новых сообщений на переходах к ошибкам: %d" % stats[group + ("on_flip",)]
                    emit(line)


def _load_article_splitter():
    # Match report.py's call, not its driver. Only the isolated quality gate loads
    # this code dependency; never search the archive or silently skip a missing helper.
    split = inputs.load("_quality_notes_reference", ROOT / "eval" / "evallib.py").split_notes
    if not callable(split):
        raise inputs.VerificationError("Недоступно отделение редакторских примечаний.")
    return split


def _compare_pair(identity, source, edit, old, new):
    before = old.compare(source, edit)
    after = new.compare(source, edit)
    changes = list(differences(identity, before, after))
    flipped = bool(after["errors"] and not before["errors"])
    unflipped = bool(before["errors"] and not after["errors"])
    return before, after, changes, flipped, unflipped


def _article_delta(split, identity, source, edit, old, new, raw_delta, observe=None):
    parts = split(edit, source)
    if not isinstance(parts, tuple) or len(parts) != 2 or not all(isinstance(s, str) for s in parts):
        raise inputs.VerificationError("Неверный результат отделения примечаний.")
    body, notes = parts
    if body == edit:
        if observe is not None:
            observe(body, notes, None, None)  # same evaluations as RAW
        return (bool(notes),) + raw_delta
    before, after, changes, flipped, unflipped = _compare_pair(identity, source, body, old, new)
    if observe is not None:
        observe(body, notes, before, after)
    full_change = _report_key(before) != _report_key(after)
    return bool(notes), bool(changes or full_change), flipped, unflipped


_ARTICLE_FIELDS = ("pairs", "split_notes", "changed", "clean_error", "error_clean")


def _emit_article(stats, groups, emit):
    for group in groups:
        emit("  ARTICLE [%s] " % group + " ".join("%s=%d" % (f, stats["article", group, f])
                                                   for f in _ARTICLE_FIELDS))


# START_CONTRACT: against
# PURPOSE: Compare the same edit in two versions before aggregating anything (R-FACTS).
# INPUTS: ref; optional validated snapshot, current engine, labelled controls and frequency counter.
# OUTPUTS: changed rows, per-system error flips in each direction, totals, both holdout flip counts.
# SIDE_EFFECTS: read the requested revision locally; update stats, never print source data.
# ISOLATED: raw is unchanged. ARTICLE gates the full report on canonical split_notes(edit, source)[0].
# END_CONTRACT: against
def against(ref: str, edits=None, *, current=None, controls=(), stats=None, isolated=False, coverage=None):
    if edits is None:
        _, edits, controls = public_edits()
    if stats is None:
        stats = collections.Counter()
    old = _baseline(ref)
    new = current if current is not None else load("check_facts_new", SCRIPTS / "check_facts.py")
    rows, seen = [], set()
    flips, unflips, total = collections.Counter(), collections.Counter(), collections.Counter()
    h5_flips = h5_unflips = 0
    if isolated:
        split = _load_article_splitter()
        article = coverage.article_counts if coverage is not None else stats
    h4 = collections.Counter() if isolated and coverage is not None and coverage.index is not None else None
    for run, system, name, source, edit in edits:
        identity = run, system, name
        if identity in seen:
            raise inputs.VerificationError("При сравнении версий повторился идентификатор пары.")
        seen.add(identity)
        total[system] += 1
        before, after, changes, flipped, unflipped = _compare_pair(identity, source, edit, old, new)
        rows.extend(changes)
        for version, report in (("old", before), ("new", after)):
            for channel in ("errors", "checks"):
                stats[version, channel] += bool(report[channel])
            if name in controls:
                stats[version, "alarms"] += bool(report["errors"] or report["checks"])
        if isolated:
            key = "/".join(x for x in (run, system, name + ".txt") if x)
            full_change = _report_key(before) != _report_key(after)
            other_only = full_change and not changes
            stats["other_only"] += bool(other_only)
            cohort = coverage.cohort(key) if coverage is not None else None
            protected = cohort is not None if coverage is not None else inputs.protected_label(*identity)
            changed = bool(changes or other_only)
            _count_archive_delta(stats, protected, changed, flipped, unflipped, changes)
            observe = None
            if coverage is not None and coverage.witness is not None:
                def observe(body, notes, article_old, article_new):
                    coverage.witness.pair(key, cohort or "other", source, edit, body, notes, before, after,
                                          before if article_old is None else article_old,
                                          after if article_new is None else article_new)
            delta = _article_delta(split, identity, source, edit, old, new, (changed, flipped, unflipped), observe)
            for group in (("all", cohort) if cohort is not None else ("all",)):
                for field, value in zip(_ARTICLE_FIELDS, (1,) + delta):
                    article["article", group, field] += value
            if coverage is not None:
                coverage.compared.add(key)
                coverage.article_compared.add(key)
                if cohort is not None:
                    for field, value in (("pairs", 1), ("changed", changed),
                                         ("clean_error", flipped), ("error_clean", unflipped)):
                        stats["cohort", cohort, field] += value
                if h4 is not None and flipped and cohort == "h4":
                    _h4_flip(h4, before, after, source, edit, changes)
        flips[system] += flipped
        unflips[system] += unflipped
        if isolated and coverage is not None:
            is_h5 = cohort == "h5"
        else:
            is_h5 = is_holdout5("/".join(identity))
        if is_h5:
            h5_flips += flipped
            h5_unflips += unflipped
    if not seen:
        raise inputs.VerificationError("Нет пар для сравнения версий.")
    if h4 is not None:
        coverage.h4_flip_counts = h4
    return rows, flips, unflips, total, h5_flips, h5_unflips
# END_BLOCK_AGAINST


# START_BLOCK_REPORT
PROPERTY_NAMES = {
    "same text has errors or checks": "Сверка текста с самим собой дала замечания",
    "CRLF changes facts": "Замечания при замене LF на CRLF",
    "BOM changes facts": "Замечания при добавлении BOM",
    "NBSP changes facts": "Замечания при замене пробелов неразрывными (NBSP)",
    "blank lines changes facts": "Замечания при добавлении пустых строк",
    "second clean changes text": "Повторная очистка изменила текст",
    "clean loses facts": "При очистке пропали факты",
    "garbage left after clean": "После очистки остались следы вставки",
    "crash": "Проверка прервалась",
}


def _public_row(row, audited):
    return {"id": row.name, "change": row.sign, "channel": row.channel, "kind": row.kind, "what": row.what,
            "before": row.detail if row.sign == "-" else row.previous,
            "after": None if row.sign == "-" else row.detail, "audited": row.name in audited}


def _row_key(row):
    fields = ("id", "change", "channel", "kind", "what", "before", "after")
    if (not isinstance(row, dict) or set(row) != set(fields) | {"audited"} or
            type(row["audited"]) is not bool or row["id"] not in inputs.PUBLIC_IDS or
            not all(isinstance(row[k], str) and row[k] for k in fields[:5]) or
            row["channel"] not in ("errors", "checks") or
            any(row[k] is not None and not isinstance(row[k], str) for k in ("before", "after"))):
        raise inputs.VerificationError("Неверная запись разбора открытых изменений.")
    sign, before, after = row["change"], row["before"], row["after"]
    if not ((sign == "+" and before is None and isinstance(after, str)) or
            (sign == "-" and after is None and isinstance(before, str)) or
            (sign == "~" and isinstance(before, str) and isinstance(after, str) and before != after)):
        raise inputs.VerificationError("Неверное направление разбора открытых изменений.")
    return tuple(row[k] for k in fields)


def _approved_public_rows():
    return inputs.parse_json((ROOT / "tests/data/public-changes1.json").read_text(encoding="utf-8"))


def _reviewed_public_diff(public):
    # A zero delta already proves equality vs the requested base. Otherwise require
    # the complete reviewed multiset (d1a055c -> approved release), not merely IDs.
    if not public:
        return False
    approved = _approved_public_rows()
    if not isinstance(approved, list) or not approved:
        raise inputs.VerificationError("Нет закреплённого разбора открытых изменений.")
    return collections.Counter(map(_row_key, approved)) == collections.Counter(map(_row_key, public))


def report_changes(args, edits, cf, controls, emit, *, coverage=None):
    stats = collections.Counter()
    rows, flips, unflips, total, h5_flips, h5_unflips = against(
        args.against, edits, current=cf, controls=controls, stats=stats, isolated=args.isolated,
        **({"coverage": coverage} if coverage is not None else {}))
    rows = [Change(*row) for row in rows]
    incomplete = sum(total.values()) != len(edits)
    if incomplete:
        emit("Число сравнений не совпало с числом пар: %d вместо %d." % (sum(total.values()), len(edits)))
    counts = collections.Counter((row.channel, row.sign) for row in rows)
    emit("[M-CHECK-SCRIPTS][BLOCK_AGAINST] Пар: %d. Разных исходников: %d. Изменилось пар: %d."
         % (sum(total.values()), len({e[3] for e in edits}), len({row[1:4] for row in rows}) + stats["other_only"]))
    for channel in ("errors", "checks"):
        emit("  %s: пар %d → %d; новых сообщений: %d, исчезло: %d, изменился текст: %d."
             % (channel, stats["old", channel], stats["new", channel], counts[channel, "+"],
                counts[channel, "-"], counts[channel, "~"]))
    emit("  Появились ошибки в парах: %d. Исчезли все ошибки в парах: %d."
         % (sum(flips.values()), sum(unflips.values())))
    if args.isolated:
        # No verdict about false alarms on an unlabelled archive; even a swap with zero
        # net change must be noticed. No run, system, ID, ref, path or message is printed.
        article = coverage.article_counts if coverage is not None else stats
        if coverage is None:
            _emit_article(article, ("all",), emit)
        article_changed = article["article", "all", "changed"]
        if article["article", "all", "pairs"] != len(edits):
            raise inputs.VerificationError("Неполный набор сравнений ARTICLE.")
        if stats["other_only"]:
            emit("  Пар с изменениями только прочих полей отчёта: %d." % stats["other_only"])
        if coverage is not None and coverage.index is not None:
            for group in ("h4", "h5", "leap"):
                values = tuple(stats["cohort", group, field] for field in
                               ("pairs", "changed", "clean_error", "error_clean"))
                emit("  Сравнение [%s]: пар %d; с изменениями %d; без ошибок → с ошибками %d; "
                     "с ошибками → без ошибок %d." % ((group,) + values))
        if coverage is None or coverage.index is not None:
            _emit_archive_delta(stats, emit)
        return bool(incomplete or rows or stats["other_only"] or h5_flips or h5_unflips or article_changed)

    if controls:
        emit("  Ложные тревоги на чистых примерах: %d → %d из %d (разных исходников: %d)."
             % (stats["old", "alarms"], stats["new", "alarms"], len(controls),
                len({e[3] for e in edits if e[2] in controls})))
    audited = set(args.audited)
    # Export only the public adapter's own lane; an archive row cannot become
    # publishable just because its run, stem and directory names look ordinary.
    public = [_public_row(row, audited) for row in rows
              if (row.run, row.system) == ("public", "acceptance")
              and not inputs.protected_label(row.run, row.system, row.name)]
    hidden = len(rows) - len(public)
    if hidden or h5_flips or h5_unflips:
        emit("Закрытые строки (R-HOLDOUT): скрыто строк: %d." % hidden)
    changed = {row["id"] for row in public}
    if not incomplete and not hidden and not audited and _reviewed_public_diff(public):
        audited = changed.copy()
        for row in public:
            row["audited"] = True
        emit("  Полный набор изменений совпал с закреплённым разбором (d1a055c).")
    for row in public[:args.show]:
        old, new = ("нет" if row[k] is None else json.dumps(row[k], ensure_ascii=False) for k in ("before", "after"))
        emit("  {change} {id} | {channel} | {kind} | {what} | {old} → {new}".format(
            **row, old=old, new=new))
    if len(public) > args.show:
        emit("  Ещё строк: %d. Все изменения доступны через --rows." % (len(public) - args.show))
    if changed & audited:
        emit("  Проверены изменения по ID: " + ", ".join(sorted(changed & audited)))
    if changed - audited:
        emit("  Осталось проверить (--audited ID): " + ", ".join(sorted(changed - audited)))
    if audited - changed:
        emit("  В --audited указаны ID без изменений: %d." % len(audited - changed))
    if args.rows and not incomplete:
        Path(args.rows).write_bytes((json.dumps(public, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return bool(incomplete or hidden or h5_flips or h5_unflips or changed != audited)
# END_BLOCK_REPORT


def _verify(args, emit, *, witness=None):
    if witness is not None and not (args.isolated and args.against):
        raise inputs.VerificationError("Witness requires complete isolated comparison.")
    if args.isolated and (args.rows is not None or args.audited):
        raise inputs.VerificationError("В изолированном режиме доступны только счётчики.")
    if (args.rows is not None or args.audited) and args.against is None:
        raise inputs.VerificationError("Для --rows и --audited укажите --against.")
    if args.show < 0 or args.rows == "" or len(set(args.audited)) != len(args.audited):
        raise inputs.VerificationError("Проверьте параметры --show, --rows и --audited.")

    coverage = None
    if args.isolated:
        snapshot = inputs.archive(EVAL, probes=False)
        if args.against is not None:
            coverage = ArchiveCoverage()
            coverage.witness = witness
            snapshot = _full_comparison_snapshot(snapshot, coverage)
            try:
                coverage.index = inputs.corpus_sets(EVAL)
            except (OSError, ValueError, inputs.VerificationError):
                pass  # Compare present pairs; the independent coverage verdict below fails closed.
        texts, edits, controls = eval_texts(snapshot), list(eval_pairs(snapshot)), set()
    else:
        texts, edits, controls = public_edits()
    if not edits or not texts:
        raise inputs.VerificationError("Отсутствует обязательный набор для проверки.")

    cf = load("check_facts", SCRIPTS / "check_facts.py")
    cp = load("clean_paste", SCRIPTS / "clean_paste.py")
    fails = properties(texts, cf, cp)
    emit("[M-CHECK-SCRIPTS][BLOCK_PROPERTIES] texts=%d failed_properties=%d. Нарушений: %d."
         % (len(texts), len(fails), sum(map(len, fails.values()))))
    if not args.isolated:
        for prop, items in fails.items():
            emit("  %s: %d" % (PROPERTY_NAMES[prop], len(items)))
            for name, detail in items[:5]:
                if isinstance(detail, list):
                    detail = "; ".join("%s (%s): %s" % (what, kind, text) for kind, what, text in detail)
                emit("    %s: %s" % (name, detail))
    changed = args.against is not None and report_changes(
        args, edits, cf, controls, emit, **({"coverage": coverage} if coverage is not None else {}))
    if coverage is not None:
        if not _archive_coverage(coverage, emit) or coverage.article_compared != coverage.joined:
            emit("  ARTICLE available=0")
            return 2
        _emit_article(coverage.article_counts, ("all", "h4", "h5", "leap"), emit)
    code = int(bool(fails or changed))
    if witness is not None:
        witness.finish(code, sum(map(len, fails.values())), coverage)
    return code


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    ap.add_argument("--against", metavar="REF", help="сравнить с ревизией Git, например main")
    ap.add_argument("--rows", metavar="FILE", help="записать все открытые изменения в JSON (только с --against)")
    ap.add_argument("--audited", metavar="ID", action="append", default=[],
                    help="явно проверен этот открытый ID; без --audited применяется точный закреплённый разбор")
    ap.add_argument("--show", type=int, default=40, metavar="N", help="сколько строк сравнения показать")
    return inputs.command(ap, argv, _verify)


if __name__ == "__main__":
    raise SystemExit(main())
