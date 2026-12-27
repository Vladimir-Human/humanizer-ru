# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Run the three standalone skill CLIs from the tools wheel, or check the installation.
# SCOPE: article compares full texts and independently confirmed article bodies; no release verdict.
#        For check, lint and clean route only the first argument. The selected script owns flags, I/O, reports and
#        exit codes. No checkout lookup, subprocess, network or fallback dictionary.
# DEPENDS: Python 3.8+ stdlib; bundled scripts, scripts/rules.json, skill/SKILL.md, prompt/chat.md.
# LINKS: M-CHECK-FACTS; M-CLEAN-PASTE; M-LINT-STYLE; M-SKILL; M-PROMPT-CHAT; R-FACTS;
#        R-RECEIPT; R-PASTE; R-LINT-STYLE.cli; R-TEXT-ONLY.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# _document / _self_test: read package resources and check the answers on short local examples.
# _article / _note_ranges: check two texts; keep raw results alongside the caller-specified scope.
# _run_script: pass the argument tail untouched to the selected script's main(argv).
# main: humanizer-ru-tools lint|clean|check|article|version, --version, --self-test and help.
# END_MODULE_MAP
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from importlib import import_module, metadata, resources
from typing import List

COMMANDS = {"lint": "lint_style", "clean": "clean_paste", "check": "check_facts"}
HELP = """Проверка русского текста без сети.

  humanizer-ru-tools lint текст.txt          Проверить стиль и найти технические следы.
  humanizer-ru-tools clean текст.txt         Вывести очищенный текст, не меняя файл.
  humanizer-ru-tools check до.txt после.txt  Сверить факты до и после правки.
  humanizer-ru-tools article до.txt после.txt  Сверить полные тексты и статьи отдельно (справка: article --help).
  humanizer-ru-tools version                 Показать версию пакета (можно и --version).
  humanizer-ru-tools --self-test             Проверить установку.

Вместо одного файла можно указать «-» для чтения из stdin (UTF-8).
Для справки добавьте --help после команды. Например: humanizer-ru-tools clean --help."""


def _document(folder: str, name: str) -> str:
    if hasattr(resources, "files"):
        return (resources.files(__package__) / folder / name).read_text(encoding="utf-8")
    # Python 3.8 accepts a single resource name, not a path into a namespace subpackage.
    with resources.path(__package__, "__init__.py") as init:
        return (init.parent / folder / name).read_text(encoding="utf-8")


# START_CONTRACT: _self_test
# PURPOSE: Detect missing resources and plausible but wrong answers, also under python -O.
# INPUTS: Installed package only; never read stdin or a user's files.
# OUTPUTS: None on success; raise on unreadable data or a failed check.
# SIDE_EFFECTS: Import the skill modules and read the bundled documents and dictionary.
# END_CONTRACT: _self_test
def _self_test() -> None:
    from .scripts import check_facts, clean_paste, lint_style

    if "name: humanizer-ru" not in _document("skill", "SKILL.md").splitlines():
        raise ValueError("в SKILL.md нет названия навыка.")
    prompt = _document("prompt", "chat.md")
    body, end, _ = prompt.partition("<!-- prompt:start -->")[2].partition("<!-- prompt:end -->")
    if not end or not body.strip():
        raise ValueError("в prompt/chat.md не найден текст промпта.")

    plain = "Цена 240 рублей."
    same = check_facts.compare(plain, plain)
    if same["errors"] or same["checks"] or same["service"] or same["counts"]["number"] != 1:
        raise ValueError("сверка неверно обработала одинаковые тексты.")
    changed = check_facts.compare(plain, "Цена 260 рублей.")
    amounts = {item["kind"]: item["detail"] for item in changed["errors"]}
    if "240" not in amounts.get("lost", "") or "260" not in amounts.get("added", ""):
        raise ValueError("сверка не распознала замену 240 рублей на 260.")
    if clean_paste.clean(plain) != (plain, {}):
        raise ValueError("очистка изменила чистый текст.")
    if clean_paste.clean("Це\u200bна 240 рублей.") != (plain, {"invisible": 1}):
        raise ValueError("при очистке не удалось убрать один невидимый символ.")

    rules = lint_style.load_rules()
    if lint_style.lint(plain, rules)["score"] != 0:
        raise ValueError("проверка стиля нашла лишние признаки в чистом тексте.")
    report = lint_style.lint("Важно отметить, что це\u200bна выросла.", rules)
    if report["score"] <= 0 or not any(hit["id"] == "empty_opener" for hit in report["hits"]):
        raise ValueError("проверка по rules.json пропустила «Важно отметить».")
    if report["metrics"]["invisible"]["value"] != 1:
        raise ValueError("проверка стиля неверно подсчитала невидимые символы.")


def _note_ranges(text, specs):
    """Blank only user-designated physical lines. A newline remains between retained neighbours."""
    lines = text.split("\n")
    size = len(lines) - int(text.endswith("\n"))
    ranges = []
    for spec in specs:
        m = re.fullmatch(r"([1-9][0-9]*):([1-9][0-9]*)", spec)
        if not m:
            raise ValueError("Для границы укажите две строки: например, 3:5.")
        first, last = map(int, m.groups())
        if not (1 <= first <= last <= size):
            raise ValueError("Граница выходит за пределы текста или задана в обратном порядке.")
        ranges.append((first, last))
    ranges.sort()
    for i, (first, last) in enumerate(ranges):
        if i and ranges[i - 1][1] >= first:
            raise ValueError("Границы одного текста пересекаются.")
        if not any(line.strip() for line in lines[first - 1:last]):
            raise ValueError("Указаны только пустые строки.")
        lines[first - 1:last] = [""] * (last + 1 - first)
    body = "\n".join(lines)
    if not body.strip():
        raise ValueError("Нужен непустой текст статьи с каждой стороны.")
    return body, ranges


def _note_hint(text):
    """Propose, never apply, a final editorial paragraph after a clear break."""
    lines = text.split("\n")
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    start = end
    while start and lines[start - 1].strip() not in ("", "---", "***"):
        start -= 1
    if not start or not any(line.strip() for line in lines[:start - 1]):
        return []
    if any(re.match(r"^\s*(?:\x60{3}|~{3}|>)", line) for line in lines[:end]):
        return []
    tail = "\n".join(lines[start:end]).strip()
    if len(tail) > 1200:
        return []
    offer = re.match(r"(?i)^[*_ ]*(?:если (?:нуж\w*|хотите)\b[^\n.!?]{0,90}?[,—–-]\s*)?"
                     r"(?:я )?(?:могу (?:ещ[её] )?(?:переписать|сократить|адаптировать|"
                     r"подготовить|предложить|сделать|доработать)|перепишу|сокращу|адаптирую)\b", tail)
    if offer and re.search(r"(?i)\b(?:текст|верси|стат[ьей]|вариант|абзац|заголов|знак|символ|формулиров)\w*", tail):
        return [[start + 1, end]]
    if re.match(r"(?i)^[*_( ]*(?:объ[её]м(?: текста)?\s*[:—-]|в тексте\s+|≈)\s*"
                r"[\d \u00a0\u202f]+(?:знак|символ|слов)\w*(?: с пробелами)?[.*) ]*$", tail):
        return [[start + 1, end]]
    return []


def _confirmed_prefix(raw, supplied):
    """Caller owns provenance. Accept a complete matching body, not a substring or fuzzy match."""
    if not supplied.strip():
        raise ValueError("Подтверждённая статья пуста.")
    for body in ([supplied, supplied[:-1]] if supplied.endswith("\n") else [supplied]):
        if body == raw:
            return body
        if not body or not raw.startswith(body) or body.endswith(("\n", "\r")):
            continue
        # The separator is only a check on a supplied boundary. Never search for it to infer scope.
        m = re.match(r"[ \t]+(?:---|\*\*\*)[ \t]+", raw[len(body):])
        if m and raw[len(body) + m.end():].strip():
            return body
    raise ValueError("Статья должна совпадать с полным текстом или его началом перед разделителем в той же строке.")


def _article(args):
    """Operational second look only; neither editor-selected ranges nor this exit code admit a release."""
    from .scripts import check_facts

    parser = argparse.ArgumentParser(prog="humanizer-ru-tools article", allow_abbrev=False,
                                     description="Локальная сверка полных текстов и подтверждённых границ статьи.")
    parser.add_argument("before", metavar="ДО")
    parser.add_argument("after", metavar="ПОСЛЕ")
    parser.add_argument("--suggest-notes", action="store_true",
                        help="Показать возможные редакторские приписки без изменения результата.")
    for option in ("source", "answer"):
        parser.add_argument("--" + option + "-note", action="append", default=[], metavar="N:M",
                            help="Подтверждённые строки заметки, от N до M включительно; можно повторить.")
        parser.add_argument("--" + option + "-body-file", action="append", metavar="ФАЙЛ",
                            help="Независимый полный текст статьи до разделителя в той же строке; "
                                 "должен точно совпадать с началом проверяемого текста.")
    opts = parser.parse_args(args)
    if opts.before == opts.after == "-":
        parser.error("stdin допустим только для одного текста.")
    try:
        def read(path):
            # Match the ordinary UTF-8 check command; one physical CR/LF/CRLF line is one index.
            if path == "-":
                data = sys.stdin.buffer.read()
            else:
                data = Path(path).read_bytes()
            return data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")

        raw_source, raw_answer = read(opts.before), read(opts.after)
        prefix_chars = {}

        def scope(raw, side):
            specs = getattr(opts, side + "_note")
            path = getattr(opts, side + "_body_file")
            if path is None:
                return _note_ranges(raw, specs)
            if len(path) != 1 or path[0] == "-" or specs:
                raise ValueError("Для этой стороны нужен отдельный файл статьи без диапазонов строк.")
            body = _confirmed_prefix(raw, read(path[0]))
            prefix_chars[side] = len(body)
            return body, []

        source, left = scope(raw_source, "source")
        answer, right = scope(raw_answer, "answer")
    except (OSError, ValueError) as exc:
        print("Не удалось сверить статьи: %s" % exc, file=sys.stderr)
        return 2
    raw = check_facts.compare(raw_source, raw_answer)
    article = check_facts.compare(source, answer) if left or right or prefix_chars else raw
    decision = "article_errors" if article["errors"] else "manual_checks" if article["checks"] else "no_signals"
    result = {"raw": raw, "article": article, "scope": {"source": left, "answer": right},
              "decision": decision}
    if prefix_chars:
        result["scope"]["confirmed_prefix_chars"] = prefix_chars
    if opts.suggest_notes:
        result["suggested_notes"] = {"source": _note_hint(raw_source) if not left and "source" not in prefix_chars else [],
                                     "answer": _note_hint(raw_answer) if not right and "answer" not in prefix_chars else []}
    print(json.dumps(result, ensure_ascii=False))
    return int(bool(article["errors"]))


def _run_script(name: str, args: List[str]) -> int:
    try:
        script = import_module(".scripts." + name, __package__)
    except ImportError as exc:
        print("Не удалось загрузить %s: %s" % (name, exc), file=sys.stderr)
        return 2
    # argparse uses sys.argv[0] for usage and errors even when passed an explicit argv.
    # Preserve the source diagnostics without leaving changed arguments with the caller.
    original = sys.argv
    try:
        sys.argv = [script.__file__, *args]
        return script.main(args)
    except SystemExit as exc:
        return exc.code  # argparse help or invalid arguments
    finally:
        sys.argv = original


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    if args and args[0] == "article":
        return _article(args[1:])
    if args and args[0] in COMMANDS:
        return _run_script(COMMANDS[args[0]], args[1:])
    if args in (["--help"], ["-h"]):
        print(HELP)
        return 0
    if args in (["version"], ["--version"]):
        try:
            print(metadata.version("humanizer-ru-tools"))
        except metadata.PackageNotFoundError:
            print("Не удалось определить версию пакета humanizer-ru-tools.", file=sys.stderr)
            return 2
        return 0
    if args == ["--self-test"]:
        try:
            _self_test()
        except Exception as exc:
            print("Самопроверка не пройдена: %s" % exc, file=sys.stderr)
            return 2
        print("Самопроверка пройдена. Сверка, очистка и проверка стиля работают.")
        return 0
    print("Укажите команду и её параметры.\n\n" + HELP, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
