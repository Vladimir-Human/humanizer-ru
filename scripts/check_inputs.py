# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Give both offline verifiers the same, nonempty public inputs. Read the archive
#          only on explicit request; never pass its diagnostics through the CLI (R-HOLDOUT).
# SCOPE: Validate identities before comparing or collapsing texts. No test discovery or
#        directory walk in public mode. The release checkout is the archive inventory.
# DEPENDS: Python 3.8+ stdlib; tests/data/acceptance.json; git index only for the archive.
# LINKS: M-CHECK-SCRIPTS; M-SITE-FACTS; R-FACTS; R-SITE-FACTS; R-HOLDOUT.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# load: import the requested copy by path, not a similarly named module on sys.path.
# parse_json / checked_pairs: reject malformed records, empty sources and duplicate IDs.
# public_cases: read exactly the approved IDs and identify labelled clean controls.
# archive: validate the full release inventory, including historically empty answers.
# command: contain tool output and failures; print only the verifier's approved summary.
# END_MODULE_MAP
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import re
import subprocess
import sys
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path, PurePosixPath


class VerificationError(Exception):
    """A public diagnostic. Never interpolate data from an unvalidated source."""


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look the module up during import
    spec.loader.exec_module(module)
    return module


def _label_matches(labels, prefixes):
    return any(part.startswith(prefixes) for label in labels
               for part in str(label).replace("\\", "/").lower().split("/"))


def is_holdout5(run_or_path: str, name: str = "") -> bool:
    return _label_matches((run_or_path, name), ("holdout5", "h5_"))


def protected_label(*labels):
    return _label_matches(labels, ("holdout4", "h4_", "holdout5", "h5_"))


# START_BLOCK_PUBLIC
# Independent of the file we check. Boundary cases and experiments also run in both engines.
PUBLIC_IDS = frozenset(
    [str(i) for i in range(1, 61)]
    + ["R%d%s" % (i, suffix) for i in range(1, 11) for suffix in ("", "-safe")]
    + ["round3-" + key for key in (
        "D1", "D2", "D6", "D7", "D8", "D8-control", "D9", "D9-control", "D10", "D11",
        "D13", "D14", "D17", "D26", "D26-control", "K25-inn", "K25-order", "K25-law",
        "K25-groups", "K25-digit",
    )]
)


def parse_json(data):
    def unique(fields):
        obj = dict(fields)
        if len(obj) != len(fields):
            raise VerificationError("В объекте JSON повторяется поле.")
        return obj

    def invalid(_):
        raise VerificationError("Недопустимое число в JSON.")

    return json.loads(data, object_pairs_hook=unique, parse_constant=invalid)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def checked_pairs(pairs, *, empty_after_ids=()):
    """Only explicitly verified archive IDs can carry an empty answer; never omit a pair."""
    result, seen = [], set()
    expected_empty, found_empty = frozenset(empty_after_ids), set()
    for row in pairs:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            raise VerificationError("Неверная запись пары.")
        key, before, after = row
        if not _text(key) or not _text(before) or not isinstance(after, str):
            raise VerificationError("Неверный идентификатор, исходник или ответ.")
        if not _text(after):
            if key not in expected_empty:
                raise VerificationError("Неожиданный пустой ответ.")
            found_empty.add(key)
        if key in seen:
            raise VerificationError("В наборе повторяется идентификатор пары.")
        seen.add(key)
        result.append((key, before, after))
    if found_empty != expected_empty:
        raise VerificationError("Неполный набор исторических пустых ответов.")
    if not result:
        raise VerificationError("Обязательный набор пар пуст.")
    return result


def public_cases(root: Path):
    try:
        rows = parse_json((root / "tests/data/acceptance.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise VerificationError("Не удалось прочитать открытый набор пар.") from exc
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise VerificationError("Открытый набор должен быть массивом записей.")
    pairs = checked_pairs((row.get("id"), row.get("before"), row.get("after")) for row in rows)
    ids = {key for key, _, _ in pairs}
    if ids != PUBLIC_IDS:
        missing = ", ".join(sorted(PUBLIC_IDS - ids)) or "нет"
        raise VerificationError("Состав открытого набора изменился. Пропущенные ID: %s. Лишних пар: %d."
                                % (missing, len(ids - PUBLIC_IDS)))
    controls = {row["id"] for row in rows if row.get("expected") == "clean"}
    return pairs, controls
# END_BLOCK_PUBLIC


# START_BLOCK_ARCHIVE
def _git_bytes(base, *args):
    proc = subprocess.run(["git", "-C", str(base), *args], capture_output=True, check=True)
    if proc.returncode:
        raise VerificationError("Не удалось проверить перечень файлов.")
    return proc.stdout


def _inventory(base):
    # The index lists even a missing tracked answer; include untracked runs as before.
    raw = _git_bytes(base, "ls-files", "-z", "--cached", "--others",
                     "--", "corpus/texts", "results")
    if not raw or not raw.endswith(b"\0"):
        raise VerificationError("Нет полного перечня файлов.")
    # Do not silently let staged deletion erase an answer from the index either.
    if _git_bytes(base, "diff", "--cached", "--no-renames", "--diff-filter=D",
                  "--name-only", "-z", "--relative", "--",
                  "corpus/texts", "corpus/index.json", "corpus/probes.json", "results"):
        raise VerificationError("В обязательном архиве есть подготовленное удаление.")
    names = raw[:-1].decode("utf-8").split("\0")
    paths = [PurePosixPath(name) for name in names]
    if (len(set(names)) != len(names) or
            any(not n or "\\" in n or ":" in n or p.is_absolute() or
                ".." in p.parts or p.as_posix() != n or not p.parts or
                p.parts[0] not in ("corpus", "results")
                for n, p in zip(names, paths))):
        raise VerificationError("Неверный или повторный путь в перечне архива.")
    return sorted(paths)


def _archive_file(base, path):
    # Reject redirected paths, including junction targets outside the archive.
    file = base / path
    try:
        file.resolve().relative_to(base.resolve())
    except (OSError, ValueError, RuntimeError) as exc:
        raise VerificationError("Путь выходит за границы архива.") from exc
    return file


def corpus_sets(base):
    """Authoritative corpus membership; do not infer a set from an answer filename."""
    path = _archive_file(base, PurePosixPath("corpus/index.json"))
    rows = parse_json(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise VerificationError("Нет проверяемого индекса корпуса.")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise VerificationError("Некорректная запись индекса корпуса.")
        key, group = row.get("id"), row.get("set")
        if (not _text(key) or not _text(group) or key != key.strip() or group != group.strip()
                or key in result):
            raise VerificationError("Некорректная или повторная запись индекса корпуса.")
        result[key] = group
    return result


def _probe_sources(base, probes):
    sources = {}
    if probes:
        rows = parse_json(_archive_file(base, PurePosixPath("corpus/probes.json")).read_text(encoding="utf-8"))
        if not isinstance(rows, list) or not rows:
            raise VerificationError("Нет обязательных проб.")
        for row in rows:
            if not isinstance(row, dict):
                raise VerificationError("Неверная запись пробы.")
            key, text = row.get("id"), row.get("text")
            if not _text(key) or not _text(text) or key in sources:
                raise VerificationError("Неверная или повторная запись пробы.")
            sources[key] = text
    return sources


def inventory_layout(base, *, probes):
    """Classify the two original scopes; read probe metadata only, not answer/source texts."""
    probe_sources = _probe_sources(base, probes)
    source_paths, answers, keys = [], [], set(probe_sources)
    for path in _inventory(base):
        parts = path.parts
        if path.suffix != ".txt":
            continue
        if parts[:2] == ("corpus", "texts") and len(parts) == 3:
            if path.stem in keys or not _text(path.stem):
                raise VerificationError("Повторный или пустой идентификатор исходника.")
            keys.add(path.stem)
            source_paths.append(path)
        elif parts[0] == "results":
            if probes and ("outputs" in parts or "probes" in parts):
                answers.append(path)
            elif len(parts) == 5 and parts[2] == "outputs":
                answers.append(path)
    if not source_paths or not answers:
        raise VerificationError("В архиве нет обязательных исходников или ответов.")
    orphans = [path for path in answers if path.stem not in keys]
    answered = {path.stem for path in answers} & keys
    if not (answered - probe_sources.keys()) or (probes and not (answered & probe_sources.keys())):
        raise VerificationError("В архиве нет обязательной группы ответов.")
    return probe_sources, source_paths, answers, orphans


def path_set_pin(paths):
    """One portable aggregate only: sorted UTF-8 relative POSIX paths, each NUL-terminated."""
    names = sorted(path.as_posix().encode("utf-8") for path in paths)
    if len(set(names)) != len(names):
        raise VerificationError("Повторный путь при вычислении отпечатка.")
    return {"count": len(names), "sha256": hashlib.sha256(b"".join(n + b"\0" for n in names)).hexdigest()}


def _scope_pins(probes):
    data = parse_json(Path(__file__).with_name("archive_orphan_pins.json").read_text(encoding="utf-8"))
    if not isinstance(data, dict) or set(data) != {"outputs", "parity"}:
        raise VerificationError("Не закреплены обе области исторического архива.")
    for scope in data.values():
        if not isinstance(scope, dict) or set(scope) != {"orphans", "empty_answers", "answer_shape"}:
            raise VerificationError("Нужны отпечатки исключений и состава исторического архива.")
        for row in scope.values():
            if (not isinstance(row, dict) or set(row) != {"count", "sha256"} or
                    type(row["count"]) is not int or row["count"] < 0 or
                    not isinstance(row["sha256"], str) or
                    re.fullmatch(r"[0-9a-f]{64}", row["sha256"]) is None):
                raise VerificationError("Отпечаток исторического архива не закреплён.")
    return data["parity" if probes else "outputs"]


def _archive_snapshot(base, *, probes, for_enrolment=False, expected_orphans=None, inventory=None):
    sources, source_paths, answers, orphans = inventory_layout(base, probes=probes)
    orphan_pin = path_set_pin(orphans)
    # Reject a changed join boundary before opening any listed source/answer text.
    # Enrolment has no reference pin; it must still read every selected answer.
    if expected_orphans is not None and orphan_pin != expected_orphans:
        raise VerificationError("Изменился набор ответов без соответствующего исходника.")
    # Capture the joinable path set from the selected inventory, independently of
    # pair construction. It is trusted ONLY after archive() checks all scope pins.
    if inventory is not None:
        inventory.joined.update(p.relative_to("results").as_posix() for p in set(answers) - set(orphans))
        inventory.history.update(p.relative_to("results").as_posix() for p in answers)
        inventory.corpus.update(p.stem for p in source_paths)  # a probe cannot stand in for a corpus source
    for path in source_paths:
        text = _archive_file(base, path).read_text(encoding="utf-8")
        if not _text(text):
            raise VerificationError("Пустой исходник.")
        sources[path.stem] = text

    # The byte-length ledger also detects partial truncation of a nonempty response.
    # read_text normalizes CRLF/LF exactly as the comparison engines do.
    shape_rows, empty_paths, empty_ids, pairs = [], [], set(), []
    for path in answers:  # preserve the historical comparison order
        text = _archive_file(base, path).read_text(encoding="utf-8")
        name = path.as_posix().encode("utf-8")
        shape_rows.append(name + b"\0" + str(len(text.encode("utf-8"))).encode("ascii") + b"\0")
        blank = not _text(text)
        if blank:
            empty_paths.append(path)
        if path.stem in sources and not for_enrolment:
            key = path.relative_to("results").as_posix()
            if blank:
                empty_ids.add(key)
            pairs.append((key, sources[path.stem], text))  # keep even a zero-length response
    shape = hashlib.sha256()
    for row in sorted(shape_rows):
        shape.update(row)
    pins = {"orphans": orphan_pin, "empty_answers": path_set_pin(empty_paths),
            "answer_shape": {"count": len(answers), "sha256": shape.hexdigest()}}
    return pins, sources, pairs, empty_ids


def archive(base: Path, *, probes: bool, inventory=None):
    """Compare the original scope; only a pinned unjoinable answer is not a pair."""
    expected = _scope_pins(probes)
    actual, sources, pairs, empty_ids = _archive_snapshot(
        base, probes=probes, expected_orphans=expected["orphans"], inventory=inventory)
    if actual != expected:
        raise VerificationError("Изменился состав, длина или набор пустых ответов исторического архива.")
    return sources, checked_pairs(pairs, empty_after_ids=empty_ids)
# END_BLOCK_ARCHIVE


# START_BLOCK_CLI
# START_CONTRACT: command
# PURPOSE: Only aggregate counters may cross the isolated CLI boundary, even on failure.
# INPUTS: parser, argv, verify(options, emit); emit accepts verifier-owned summary lines.
# OUTPUTS: 0 on success, 1 on discrepancies, 2 on bad input or failed execution.
# SIDE_EFFECTS: capture Python diagnostics (child processes use capture_output), print verdict.
# END_CONTRACT: command
def command(parser, argv, verify):
    parser.add_argument("--isolated", action="store_true", help="полная проверка архива, только итоговые числа")
    argv = sys.argv[1:] if argv is None else list(argv)
    isolated = "--isolated" in argv
    messages = []
    try:
        # argparse normally repeats invalid arguments, which can themselves be paths.
        with redirect_stderr(io.StringIO()):
            options = parser.parse_args(argv)
    except SystemExit as exc:
        if exc.code:
            print("Ошибок параметров: 1." if isolated else "Проверьте параметры запуска (--help).", file=sys.stderr)
        return exc.code
    try:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            status = verify(options, messages.append)
    except (Exception, SystemExit, KeyboardInterrupt) as exc:
        if isolated:
            print("Ошибок выполнения: 1. Проверка архива не подтверждена.", file=sys.stderr)
        else:
            print(str(exc) if isinstance(exc, VerificationError) else "Не удалось выполнить проверку.", file=sys.stderr)
        return 2
    for message in messages:
        print(message)
    return status
# END_BLOCK_CLI
