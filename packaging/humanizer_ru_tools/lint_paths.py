"""Read-only batch checker, shared by the action, console script and hooks."""
# START_MODULE_CONTRACT
# PURPOSE: Report style and paste findings without rewriting the checked files.
# SCOPE: Working tree or Git index; blocking reasons precede tips in summaries.
# DEPENDS: Python stdlib, Git for staged input, bundled lint and cleanup engines.
# LINKS: M-RC-ACTION; M-RC-PRECOMMIT; R-RC-DISTRIBUTION.summary.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# expand / staged_rows: select working files or indexed versions.
# inspect / render: record findings, emit annotations and a bounded summary.
# options / main: CLI and Action inputs, exit status 0/1/2.
# END_MODULE_MAP
import argparse
import fnmatch
import importlib
import math
import os
import shlex
import stat
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

SKIP = "<!-- humanizer-ru: skip -->"
DEFAULT_EXCLUDE = "node_modules/** .git/** CHANGELOG.md"
MODES = ("lint", "clean", "both")
REPORTS = ("summary", "annotations", "both")


def visible(value):
    # One log/table row per item, even for legal POSIX filenames containing LF.
    return "".join(ch if ch.isprintable() else ascii(ch)[1:-1] for ch in str(value))


def cell(value):
    # Encode Markdown punctuation too: a filename must not turn into an image,
    # link, HTML block, extra table cell or formatting in a step summary.
    special = set("&<>|\\\\*_`[]!~")
    return "".join("&#%d;" % ord(ch) if ch in special else ch for ch in visible(value))


def gh(value, prop=False):
    value = str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return value.replace(":", "%3A").replace(",", "%2C") if prop else value


def threshold(value):
    try:
        number = float(value)
    except ValueError:
        raise ValueError("Порог должен быть конечным неотрицательным числом.") from None
    if not math.isfinite(number) or number < 0:
        raise ValueError("Порог должен быть конечным неотрицательным числом.")
    return number


def pattern_parts(value):
    path = Path(value)
    if not value or path.drive or path.root or ".." in path.parts or not path.parts:
        raise ValueError("Нужен относительный путь внутри каталога: %s" % visible(value))
    if os.name == "nt" and any(":" in p or p.endswith((" ", ".")) or
                               (not any(c in p for c in "*?[") and Path(p).is_reserved())
                               for p in path.parts):
        raise ValueError("Недопустимое имя Windows: %s" % visible(value))
    return path.parts


def matches(parts, mask):
    @lru_cache(None)
    def visit(i, j):
        if j == len(mask):
            return i == len(parts)
        if mask[j] == "**":
            return visit(i, j + 1) or (i < len(parts) and visit(i + 1, j))
        return i < len(parts) and fnmatch.fnmatchcase(parts[i], mask[j]) and visit(i + 1, j + 1)
    return visit(0, 0)


def file_kind(path):
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        return "link"
    if stat.S_ISDIR(info.st_mode):
        return "dir"
    return "file" if stat.S_ISREG(info.st_mode) else "other"


def expand(patterns, excludes):
    masks = [pattern_parts(x) for x in excludes]
    seen = set()

    def excluded(path):
        parts = path.parts
        reserved = any((part.casefold() if os.name == "nt" else part) == ".git" for part in parts)
        return reserved or any(matches(parts, mask) for mask in masks)

    for pattern in patterns:
        segments = pattern_parts(pattern)
        visited = set()

        def walk(base, i):
            state = (base, i)
            if state in visited:
                return
            visited.add(state)
            token = segments[i]
            last = i + 1 == len(segments)
            if token == "**" and not last:
                yield from walk(base, i + 1)
            if any(char in token for char in "*?["):
                children = sorted(base.iterdir(), key=lambda p: p.name)
            else:
                children = [base / token]
            for path in children:
                if excluded(path) or not fnmatch.fnmatchcase(path.name, token):
                    continue
                kind = file_kind(path)
                if kind == "file" and last:
                    name = path.as_posix()
                    if name not in seen:
                        seen.add(name)
                        yield name
                elif kind == "dir":
                    if token == "**":
                        yield from walk(path, i)
                    elif not last:
                        yield from walk(path, i + 1)
        yield from walk(Path("."), 0)


def git(*args):
    env = os.environ.copy()
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_REPLACE_OBJECTS="1",
               GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    proc = subprocess.run(["git", "--literal-pathspecs"] + list(args),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env, check=False)
    if proc.returncode:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError("Git: %s" % (detail or "код %d" % proc.returncode))
    return proc.stdout


def staged_rows(names):
    # Snapshot mode/OID/stage together. No checkout, textconv, smudge, diff,
    # filters, pathspec expansion or fallback from missing index to worktree.
    if not names:
        return []
    listing = git("ls-files", "--stage", "-z", "--", *names)
    entries = {}
    for record in listing.split(b"\0"):
        if record:
            fields, rawname = record.split(b"\t", 1)
            mode, oid, stage = fields.decode("ascii").split()
            entries.setdefault(os.fsdecode(rawname), []).append((mode, oid, stage))
    return [(name, entries.get(name, [])) for name in names]


def staged_bytes(records):
    if len(records) != 1 or records[0][2] != "0":
        raise ValueError("Неразрешённый конфликт в индексе.")
    mode, oid, _ = records[0]
    if mode not in ("100644", "100755"):
        raise ValueError("В индексе не обычный файл.")
    return git("cat-file", "blob", oid)


def load_engines(mode, source_scripts):
    prefix = "humanizer_ru_tools.scripts." if source_scripts is None else ""
    style = importlib.import_module(prefix + "lint_style") if mode != "clean" else None
    cleaner = importlib.import_module(prefix + "clean_paste") if mode != "lint" else None
    rules = style.load_rules(str(style.RULES_PATH)) if style is not None else None
    return style, rules, cleaner


def row(name):
    return {"path": name, "score": "", "level": "", "messages": [], "status": 0}


def message(item, kind, line, text, status=0):
    item["messages"].append((kind, line, text))
    item["status"] = max(status, item["status"])


def inspect(item, text, engines, limit):
    if text.split("\n", 1)[0].rstrip("\r").lstrip("\ufeff") == SKIP:
        item["level"] = "пропуск по первой строке"
        return
    style, rules, cleaner = engines
    if style is not None:
        # Path.read_text in lint_style.main uses universal newlines.
        normalized = text.replace("\r\n", "\n").replace("\r", "\n")
        result = style.lint(normalized, rules)
        score = result["score"]
        item.update(score=str(score), level=style.LEVEL_TEXT[result["level"]])
        if limit is not None and score > limit:
            message(item, "error", 1, "Балл %s выше порога %s." % (score, limit), 1)
        for hit in result["hits"]:
            examples = hit.get("examples") or [{}]
            for example in examples:
                message(item, "warning", int(example.get("line", 1)), hit["name"])
        for metric in result["metrics"].values():
            if metric["over"]:
                examples = metric.get("examples") or [{}]
                for example in examples:
                    message(item, "warning", int(example.get("line", 1)), metric["name"])
    if cleaner is not None:
        _, counts = cleaner.clean(text)
        if counts:
            detail = ", ".join("%s: %d" % kv for kv in sorted(counts.items()))
            message(item, "error", 1, "Следы вставки: %s." % detail, 1)
        elif style is None:
            item["level"] = "следов вставки нет"


def render(items, report, summary_file):
    summary = ["| Файл | Балл | Уровень | Замечания (сначала ошибки) |",
               "| --- | ---: | --- | --- |"]
    if not items:
        summary.append("| Нет подходящих файлов | | | |")
    for item in items:
        errors, tips = [], []
        for kind, line, text in item["messages"]:
            findings = errors if kind == "error" else tips
            if len(findings) < 3:
                findings.append(cell("стр. %d: %s" % (line, text)))
            if report in ("annotations", "both"):
                print("::%s file=%s,line=%d::%s" % (kind, gh(item["path"], True),
                                                    max(1, line), gh(text)))
        summary.append("| %s | %s | %s | %s |" %
                       (cell(item["path"]), cell(item["score"]), cell(item["level"]),
                        "<br>".join((errors + tips)[:3])))
    if report in ("summary", "both"):
        output = "\n".join(summary) + "\n"
        if summary_file:
            with open(summary_file, "a", encoding="utf-8", newline="\n") as stream:
                stream.write(output)
        else:
            sys.stdout.write(output)


def options(argv):
    parser = argparse.ArgumentParser(description="Проверка файлов без записи.")
    parser.add_argument("--max-score")
    parser.add_argument("--mode", choices=MODES)
    parser.add_argument("--report", choices=REPORTS)
    parser.add_argument("--exclude", action="append", metavar="GLOB")
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("paths", nargs="*")
    if argv == ["--action"]:
        paths = shlex.split(os.environ["HR_PATHS"])
        excludes = shlex.split(os.environ["HR_EXCLUDE"])
        clean = os.environ["HR_CLEAN"].strip().lower()
        if clean not in ("true", "false"):
            raise ValueError("clean-paste-check: нужно true или false.")
        report = os.environ["HR_REPORT"]
        if report not in REPORTS:
            raise ValueError("report: нужно summary, annotations или both.")
        raw = os.environ["HR_MAX_SCORE"].strip()
        return False, paths, excludes, "both" if clean == "true" else "lint", report, (
            threshold(raw) if raw else None)
    args = parser.parse_args(argv)
    if args.staged and "--" not in argv:
        parser.error("После параметров хука нужен -- перед списком имён.")
    if args.staged and args.exclude is not None:
        parser.error("--exclude применяется только к шаблонам рабочей копии.")
    return (args.staged, args.paths, args.exclude if args.exclude is not None else
            DEFAULT_EXCLUDE.split(), args.mode or "both", args.report or "summary",
            threshold(args.max_score) if args.max_score is not None else None)


def main(argv=None, source_scripts=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    try:
        staged, paths, excludes, mode, report, limit = options(
            list(sys.argv[1:] if argv is None else argv))
        if staged:
            names = list(dict.fromkeys(Path(*pattern_parts(p)).as_posix() for p in paths))
            work = staged_rows(names)
        else:
            work = [(p, None) for p in expand(paths, excludes)]
        items = []
        engines = None
        for name, records in work:
            if staged and not records:
                continue  # Absent in the index (including staged deletions).
            item = row(name)
            items.append(item)
            try:
                raw = staged_bytes(records) if staged else Path(name).read_bytes()
                try:
                    text = raw.decode("utf-8", errors="strict")
                except UnicodeDecodeError as exc:
                    raise ValueError("Неверный UTF-8 (смещение %d)." % exc.start) from None
                if engines is None:
                    engines = load_engines(mode, source_scripts)
                inspect(item, text, engines, limit)
            except Exception as exc:
                # Batch boundary: retain the failing path and diagnose later
                # files; a subsequent successful file must never reset status.
                detail = "Ошибка проверки: %s" % visible(exc)
                message(item, "error", 1, detail, 2)
                print("Файл %s: %s" % (visible(name), detail), file=sys.stderr)
        render(items, report, None if staged else os.getenv("GITHUB_STEP_SUMMARY"))
        return max((item["status"] for item in items), default=0)
    except (ValueError, OSError, KeyError) as exc:
        print("Ошибка проверки: %s" % visible(exc), file=sys.stderr)
        return 2
