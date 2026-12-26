# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Run the three standalone skill CLIs from the tools wheel, or check the installation.
# SCOPE: Route only the first argument. The selected script owns all flags, I/O, reports and
#        exit codes. No checkout lookup, subprocess, network or fallback dictionary.
# DEPENDS: Python 3.8+ stdlib; bundled scripts, scripts/rules.json, skill/SKILL.md, prompt/chat.md.
# LINKS: M-CHECK-FACTS; M-CLEAN-PASTE; M-LINT-STYLE; M-SKILL; M-PROMPT-CHAT; R-FACTS;
#        R-RECEIPT; R-PASTE; R-LINT-STYLE.cli; R-TEXT-ONLY.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# _document / _self_test: read package resources and check the answers on short local examples.
# _run_script: pass the argument tail untouched to the selected script's main(argv).
# main: humanizer-ru-tools lint|clean|check|version, --version, --self-test and help.
# END_MODULE_MAP
from __future__ import annotations

import sys
from importlib import import_module, metadata, resources
from typing import List

COMMANDS = {"lint": "lint_style", "clean": "clean_paste", "check": "check_facts"}
HELP = """Проверка русского текста без сети.

  humanizer-ru-tools lint текст.txt          Проверить стиль и найти технические следы.
  humanizer-ru-tools clean текст.txt         Вывести очищенный текст, не меняя файл.
  humanizer-ru-tools check до.txt после.txt  Сверить факты до и после правки.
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
