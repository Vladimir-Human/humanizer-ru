#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Independent dictionary pilot (S6/T4): compare exact Russian month form->number tables
#          extracted from both skills/humanizer-ru/scripts/check_facts.py and site/check/facts.js
#          against the standalone oracle tests/data/months.json. Detects missing keys, extra keys,
#          value mismatches, duplicate entries, and synchronized mutations in both engines.
# SCOPE: offline, Python 3.8+ standard library only, no network, no side effects.
# DEPENDS: Python 3.8+ stdlib; tests/data/months.json; check_facts.py; site/check/facts.js.
# LINKS: M-CHECK-FACTS; M-SITE-FACTS; R-FACTS; R-SITE-FACTS; V-M-CHECK-FACTS; V-M-SITE-FACTS.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# load_oracle: read and validate tests/data/months.json (standalone, named_date, stems).
# _split_top_level: split regex alternation branches respecting nested parentheses.
# expand_month_any_rx: expand MONTH_ANY_RX + MONTH_ANY_NUM into exact form->number dict + errors.
# extract_python_tables: load check_facts.py by path and extract standalone, named_date, stems.
# extract_js_tables: parse site/check/facts.js month declarations into standalone, named_date, stems.
# diff_tables: compute missing, extra, and mismatch lists against the oracle.
# check_all: run full comparison of Python and JS engines against the independent oracle.
# main: CLI `check_months.py [--oracle PATH] [--python PATH] [--js PATH] [--json]`; exit 0/1/2.
# END_MODULE_MAP
"""Сверка таблиц месяцев check_facts.py и site/check/facts.js с независимым эталоном.

    python scripts/check_months.py
    python scripts/check_months.py --json

Коды выхода: 0 — таблицы совпадают с эталоном, 1 — найдены расхождения, 2 — ошибка аргументов/файлов.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ORACLE = ROOT / "tests" / "data" / "months.json"
DEFAULT_PY = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
DEFAULT_JS = ROOT / "site" / "check" / "facts.js"
SECTIONS = ("standalone", "named_date", "stems")

_LOAD_COUNTER = 0


# START_BLOCK_ORACLE
def load_oracle(path: Path) -> Dict[str, Dict[str, int]]:
    """Read and validate the independent month form->number oracle JSON."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("Эталон должен быть JSON-объектом")
    out: Dict[str, Dict[str, int]] = {}
    for sec in SECTIONS:
        table = raw.get(sec)
        if not isinstance(table, dict) or not table:
            raise ValueError("В эталоне отсутствует непустой раздел %r" % sec)
        clean: Dict[str, int] = {}
        for form, num in table.items():
            if not isinstance(form, str) or not form:
                raise ValueError("Пустой или нестроковый ключ в разделе %r" % sec)
            if unicodedata.normalize("NFC", form) != form or form != form.lower():
                raise ValueError("Ключ %r в разделе %r должен быть в нижнем регистре NFC" % (form, sec))
            if type(num) is not int or not (1 <= num <= 12):
                raise ValueError("Номер месяца для %r в %r должен быть целым 1..12" % (form, sec))
            clean[form] = num
        out[sec] = clean
    return out
# END_BLOCK_ORACLE


# START_BLOCK_REGEX_EXPAND
def _split_top_level(expr: str, sep: str = "|") -> List[str]:
    parts: List[str] = []
    depth = 0
    buf: List[str] = []
    i = 0
    while i < len(expr):
        ch = expr[i]
        if ch == "\\" and i + 1 < len(expr):
            buf.append(ch)
            buf.append(expr[i + 1])
            i += 2
            continue
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth -= 1
            buf.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
        i += 1
    if depth != 0:
        raise ValueError("Несбалансированные скобки в выражении месяцев")
    parts.append("".join(buf))
    return parts


def expand_month_any_rx(pattern: str, stem_map: Dict[str, int]) -> Tuple[Dict[str, int], List[str]]:
    """Expand MONTH_ANY_RX + MONTH_ANY_NUM into exact form->number mapping."""
    errors: List[str] = []
    body = pattern
    for prefix in ("(?<![а-яё])", "(?<![А-Яа-яЁё])"):
        if body.startswith(prefix):
            body = body[len(prefix):]
            break
    for suffix in ("(?![а-яё])", "(?![А-Яа-яЁё])"):
        if body.endswith(suffix):
            body = body[:-len(suffix)]
            break
    if body.startswith("(?:") and body.endswith(")"):
        inner = body[3:-1]
        if len(_split_top_level(inner)) >= 1:
            body = inner

    forms: Dict[str, int] = {}
    used_stems = set()
    branch_rx = re.compile(r"^\(([^()]+)\)(?:\(\?:([^()]*)\)(\??))?$")

    for branch in _split_top_level(body):
        m = branch_rx.match(branch)
        if not m:
            errors.append("Не удалось разобрать ветвь MONTH_ANY_RX: %r" % branch)
            continue
        stems = [s.lower() for s in m.group(1).split("|")]
        endings_raw = m.group(2)
        optional = m.group(3) == "?"
        if endings_raw is None:
            endings = [""]
        else:
            endings = endings_raw.split("|")
            if optional and "" not in endings:
                endings = [""] + endings
        for stem in stems:
            used_stems.add(stem)
            if stem not in stem_map:
                errors.append("Основа %r из MONTH_ANY_RX отсутствует в MONTH_ANY_NUM" % stem)
                continue
            num = stem_map[stem]
            for end in endings:
                form = stem + end.lower()
                if form in forms:
                    errors.append("Дубликат формы в MONTH_ANY_RX: %r" % form)
                forms[form] = num

    unused = sorted(set(stem_map) - used_stems)
    for stem in unused:
        errors.append("Лишняя основа в MONTH_ANY_NUM не используется в MONTH_ANY_RX: %r" % stem)
    return forms, errors
# END_BLOCK_REGEX_EXPAND


# START_BLOCK_EXTRACT_PYTHON
def _load_python_module(py_path: Path):
    global _LOAD_COUNTER
    _LOAD_COUNTER += 1
    mod_name = "_check_months_py_%d" % _LOAD_COUNTER
    spec = importlib.util.spec_from_file_location(mod_name, py_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Не удалось загрузить модуль Python: %s" % py_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(mod_name, None)
    return module


def _build_named_date_table(months_pipe: str, month_stem: Dict[str, int]) -> Tuple[Dict[str, int], List[str]]:
    errors: List[str] = []
    named: Dict[str, int] = {}
    for raw in months_pipe.split("|"):
        form = raw.strip().lower()
        if not form:
            errors.append("Пустая форма в MONTHS")
            continue
        if form in named:
            errors.append("Дубликат формы в MONTHS: %r" % form)
        stem = form[:3]
        num = month_stem.get(stem, 0)
        named[form] = num
    return named, errors


def extract_python_tables(py_path: Path) -> Tuple[Dict[str, Dict[str, int]], List[str]]:
    """Extract standalone, named_date, and stems tables from check_facts.py."""
    mod = _load_python_module(py_path)
    errors: List[str] = []
    for attr in ("MONTH_ANY_RX", "MONTH_ANY_NUM", "MONTHS", "MONTH_STEM"):
        if not hasattr(mod, attr):
            errors.append("В check_facts.py отсутствует %s" % attr)
    if errors:
        return {sec: {} for sec in SECTIONS}, errors

    stem_map = {str(k).lower(): int(v) for k, v in mod.MONTH_ANY_NUM.items()}
    standalone, exp_errs = expand_month_any_rx(mod.MONTH_ANY_RX.pattern, stem_map)
    errors.extend(exp_errs)

    stems = {str(k).lower(): int(v) for k, v in mod.MONTH_STEM.items()}
    named_date, nd_errs = _build_named_date_table(str(mod.MONTHS), stems)
    errors.extend(nd_errs)

    # Behavioral sanity check: every extracted standalone form must fullmatch MONTH_ANY_RX.
    for form in standalone:
        if mod.MONTH_ANY_RX.fullmatch(form) is None:
            errors.append("MONTH_ANY_RX в Python не совпал с формой %r" % form)

    return {"standalone": standalone, "named_date": named_date, "stems": stems}, errors
# END_BLOCK_EXTRACT_PYTHON


# START_BLOCK_EXTRACT_JS
def _parse_js_concat_strings(expr: str) -> str:
    tokens = re.findall(r'"((?:\\.|[^"\\])*)"|\'((?:\\.|[^\'\\])*)\'|r`([^`]*)`', expr)
    if not tokens:
        raise ValueError("Не найдены строковые литералы в JS-выражении")
    parts: List[str] = []
    for dq, sq, raw_tpl in tokens:
        if raw_tpl:
            parts.append(raw_tpl)
        elif dq:
            parts.append(json.loads('"' + dq + '"'))
        elif sq:
            parts.append(json.loads('"' + sq.replace('"', '\\"') + '"'))
    return "".join(parts)


def extract_js_tables(js_path: Path) -> Tuple[Dict[str, Dict[str, int]], List[str]]:
    """Parse month tables directly from site/check/facts.js without Node."""
    src = js_path.read_text(encoding="utf-8")
    errors: List[str] = []

    m_rx = re.search(r"const\s+MONTH_ANY_RX\s*=\s*compile\((.*?),\s*[\"']i[\"']\s*\)\s*;", src, re.S)
    m_num = re.search(r"const\s+MONTH_ANY_NUM\s*=\s*(\{.*?\})\s*;", src, re.S)
    m_months = re.search(r"const\s+MONTHS\s*=\s*(.*?);", src, re.S)
    m_stem_line = re.search(r"const\s+MONTH_STEM\s*=\s*(.*?);", src, re.S)

    for name, match in (
        ("MONTH_ANY_RX", m_rx),
        ("MONTH_ANY_NUM", m_num),
        ("MONTHS", m_months),
        ("MONTH_STEM", m_stem_line),
    ):
        if not match:
            errors.append("В facts.js не найдено объявление %s" % name)
    if errors:
        return {sec: {} for sec in SECTIONS}, errors

    pattern = _parse_js_concat_strings(m_rx.group(1))
    stem_map_raw = json.loads(m_num.group(1))
    stem_map = {str(k).lower(): int(v) for k, v in stem_map_raw.items()}
    standalone, exp_errs = expand_month_any_rx(pattern, stem_map)
    errors.extend(exp_errs)

    months_pipe = _parse_js_concat_strings(m_months.group(1))

    stem_expr = m_stem_line.group(1).strip()
    stems: Dict[str, int] = {}
    if stem_expr.startswith("{"):
        stems = {str(k).lower(): int(v) for k, v in json.loads(stem_expr).items()}
    else:
        m_space = re.search(r'split_space\(\s*"([^"]+)"\s*\)', stem_expr)
        if not m_space:
            errors.append("Не удалось разобрать инициализацию MONTH_STEM в facts.js")
        else:
            for idx, word in enumerate(m_space.group(1).split(), 1):
                stems[word[:3].lower()] = idx

    for m_assign in re.finditer(r"""MONTH_STEM\[\s*(['"])([^'"]+)\1\s*\]\s*=\s*(\d+)\s*;""", src):
        stems[m_assign.group(2).lower()] = int(m_assign.group(3))

    named_date, nd_errs = _build_named_date_table(months_pipe, stems)
    errors.extend(nd_errs)

    return {"standalone": standalone, "named_date": named_date, "stems": stems}, errors
# END_BLOCK_EXTRACT_JS


# START_BLOCK_COMPARE
def diff_tables(oracle: Dict[str, int], actual: Dict[str, int]) -> Dict[str, object]:
    """Compare one extracted form->number table against the oracle."""
    missing = sorted(set(oracle) - set(actual))
    extra = sorted(set(actual) - set(oracle))
    mismatch = [
        {"form": k, "expected": oracle[k], "actual": actual[k]}
        for k in sorted(set(oracle) & set(actual))
        if oracle[k] != actual[k]
    ]
    return {
        "ok": not (missing or extra or mismatch),
        "oracle_count": len(oracle),
        "actual_count": len(actual),
        "missing": missing,
        "extra": extra,
        "mismatch": mismatch,
    }


def check_all(
    oracle_path: Path = DEFAULT_ORACLE,
    py_path: Path = DEFAULT_PY,
    js_path: Path = DEFAULT_JS,
) -> Dict[str, object]:
    """Compare Python and JS month tables independently against the oracle."""
    oracle = load_oracle(oracle_path)
    py_tables, py_errs = extract_python_tables(py_path)
    js_tables, js_errs = extract_js_tables(js_path)

    py_diff = {sec: diff_tables(oracle[sec], py_tables[sec]) for sec in SECTIONS}
    js_diff = {sec: diff_tables(oracle[sec], js_tables[sec]) for sec in SECTIONS}

    py_ok = not py_errs and all(py_diff[sec]["ok"] for sec in SECTIONS)
    js_ok = not js_errs and all(js_diff[sec]["ok"] for sec in SECTIONS)
    return {
        "ok": py_ok and js_ok,
        "oracle_counts": {sec: len(oracle[sec]) for sec in SECTIONS},
        "python": {"ok": py_ok, "parse_errors": py_errs, "sections": py_diff},
        "js": {"ok": js_ok, "parse_errors": js_errs, "sections": js_diff},
    }
# END_BLOCK_COMPARE


# START_BLOCK_CLI
def _format_human(report: Dict[str, object]) -> str:
    lines: List[str] = []
    counts = report["oracle_counts"]
    lines.append(
        "Эталон месяцев: standalone=%d, named_date=%d, stems=%d"
        % (counts["standalone"], counts["named_date"], counts["stems"])
    )
    for engine_key, label in (("python", "Python (check_facts.py)"), ("js", "JS (site/check/facts.js)")):
        eng = report[engine_key]
        status = "OK" if eng["ok"] else "ОШИБКА"
        lines.append("%s: %s" % (label, status))
        for err in eng["parse_errors"]:
            lines.append("  [разбор] %s" % err)
        for sec in SECTIONS:
            sec_diff = eng["sections"][sec]
            if sec_diff["ok"]:
                continue
            if sec_diff["missing"]:
                lines.append("  [%s] пропущено (%d): %s" % (sec, len(sec_diff["missing"]), ", ".join(sec_diff["missing"])))
            if sec_diff["extra"]:
                lines.append("  [%s] лишние (%d): %s" % (sec, len(sec_diff["extra"]), ", ".join(sec_diff["extra"])))
            if sec_diff["mismatch"]:
                items = [
                    "%s (ожидалось %s, получено %s)" % (m["form"], m["expected"], m["actual"])
                    for m in sec_diff["mismatch"]
                ]
                lines.append("  [%s] неверный номер (%d): %s" % (sec, len(items), ", ".join(items)))
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Сверка таблиц месяцев check_facts.py и site/check/facts.js с эталоном.",
    )
    ap.add_argument("--oracle", type=Path, default=DEFAULT_ORACLE, help="Путь к эталону months.json")
    ap.add_argument("--python", dest="py_path", type=Path, default=DEFAULT_PY, help="Путь к check_facts.py")
    ap.add_argument("--js", dest="js_path", type=Path, default=DEFAULT_JS, help="Путь к site/check/facts.js")
    ap.add_argument("--json", action="store_true", help="Вывести отчёт в JSON")
    args = ap.parse_args(argv)

    for label, path in (("эталон", args.oracle), ("check_facts.py", args.py_path), ("facts.js", args.js_path)):
        if not path.is_file():
            print("Ошибка: не найден %s: %s" % (label, path), file=sys.stderr)
            return 2

    try:
        report = check_all(args.oracle, args.py_path, args.js_path)
    except (OSError, ValueError, RuntimeError) as exc:
        print("Ошибка чтения или разбора: %s" % exc, file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_format_human(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
# END_BLOCK_CLI
