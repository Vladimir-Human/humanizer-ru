#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Reproducible local benchmark for check_facts.py (D22, D24-25): measures wall-clock
#          timing and peak Python memory (tracemalloc) across fixed public synthetic adversarial
#          inputs (long prose, repeated numbers, dates/months, unterminated quotes) with 1x/2x
#          size doubling, multiple repeats, median growth ratios, and optional paired before/after
#          comparison via --against PATH to another standalone check_facts.py.
# SCOPE: offline, Python 3.8+ standard library only, no network, no eval/holdout reads, no raw
#        text in JSON output, no side effects on disk.
# DEPENDS: Python 3.8+ stdlib; skills/humanizer-ru/scripts/check_facts.py (and optional --against).
# LINKS: M-CHECK-FACTS; R-FACTS; V-M-CHECK-FACTS.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# json_values_equal: type-checked JSON comparison where 0 and 0.0 are equal (bool != int) (D22).
# build_cases: deterministic public synthetic adversarial (before, after) generators at scale k.
# load_standalone: load any standalone check_facts.py by path without polluting sys.modules.
# measure_timing / measure_peak_memory: clean separated wall-clock and tracemalloc probes.
# summarize_samples: compute median, min, max, p95 from sample list.
# run_benchmark: paired (interleaved) or single-engine 1x/2x benchmark returning JSON aggregate.
# format_human: concise Russian table summary without any raw input text.
# main: CLI `bench_facts.py [--against PATH] [--target PATH] [--repeats N] [--json] ...`; exit 0/1/2.
# END_MODULE_MAP
"""Локальный воспроизводимый замер скорости и пика памяти check_facts.py (D22, D24-25).

    python scripts/bench_facts.py
    python scripts/bench_facts.py --json
    python scripts/bench_facts.py --against /path/to/old_check_facts.py --repeats 5 --json

Без побочных эффектов: ничего не пишет на диск и не выводит сырые тексты в отчёт.
Коды выхода: 0 — замер выполнен в пределах порогов, 1 — превышен заданный порог регрессии, 2 — ошибка аргументов/файлов.
"""
from __future__ import annotations

import argparse
import gc
import hashlib
import importlib.util
import json
import math
import platform
import statistics
import sys
import time
import tracemalloc
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = ROOT / "skills" / "humanizer-ru" / "scripts" / "check_facts.py"
DEFAULT_REPEATS = 5
DEFAULT_MEM_REPEATS = 1
DEFAULT_WARMUP = 1
DEFAULT_BASE_UNITS = 1
MAX_REPEATS = 50
MAX_MEM_REPEATS = 10
MAX_WARMUP = 5
MAX_BASE_UNITS = 8

_LOAD_COUNTER = 0


# START_BLOCK_JSON_EQ
def _is_json_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def json_values_equal(left: Any, right: Any) -> bool:
    """Compare parsed JSON values with strict types except int/float equality (0 == 0.0) (D22)."""
    if _is_json_number(left) and _is_json_number(right):
        if isinstance(left, float) and not math.isfinite(left):
            return False
        if isinstance(right, float) and not math.isfinite(right):
            return False
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        if left.keys() != right.keys():
            return False
        return all(json_values_equal(left[k], right[k]) for k in left)
    if isinstance(left, list):
        if len(left) != len(right):
            return False
        return all(json_values_equal(a, b) for a, b in zip(left, right))
    return left == right
# END_BLOCK_JSON_EQ


# START_BLOCK_SYNTHETIC_CASES
def _gen_long_prose(units: int) -> Tuple[str, str]:
    n = 120 * units
    names = ("Анна", "Борис", "Вера", "Глеб", "Дарья", "Егор")
    cities = ("Казани", "Самаре", "Перми", "Тюмени", "Томске", "Туле")
    before_parts: List[str] = []
    after_parts: List[str] = []
    for i in range(n):
        person = names[i % len(names)]
        city = cities[i % len(cities)]
        amount = 1000 + (i % 47) * 250
        pct = 5 + (i % 19)
        day = 1 + (i % 28)
        before_parts.append(
            "Отдел %d в %s: %s подтвердила лимит около %d руб. "
            "(рост %d%% к %d марта 2026 года, не менее 2 проверок)."
            % (i + 1, city, person, amount, pct, day)
        )
        after_parts.append(
            "В %s отдел %d: %s подтвердила лимит примерно %d ₽ "
            "(рост %d%% к %d марта 2026 года, минимум 2 проверки)."
            % (city, i + 1, person, amount, pct, day)
        )
    return "\n\n".join(before_parts), "\n\n".join(after_parts)


def _gen_repeated_numbers(units: int) -> Tuple[str, str]:
    rep_count = 1200 * units
    item_count = 260 * units
    repeated_b = ", ".join("150" for _ in range(rep_count))
    repeated_a = ", ".join("150" for _ in range(rep_count))
    items_b = ", ".join("позиция%d — %d руб." % (i, 500 + (i % 31) * 10) for i in range(item_count))
    items_a = ", ".join("позиция%d — %d ₽" % (i, 500 + (i % 31) * 10) for i in range(item_count))
    clause_b = "Анна 10" + " и Борис 20" * (45 * units) + " и Вера 30."
    clause_a = "Анна 10" + " и Борис 20" * (45 * units) + " и Вера 30."
    before = "Повторы: %s.\n\nПрайс: %s.\n\n%s" % (repeated_b, items_b, clause_b)
    after = "Повторы: %s.\n\nПрайс: %s.\n\n%s" % (repeated_a, items_a, clause_a)
    return before, after


def _gen_dates_and_months(units: int) -> Tuple[str, str]:
    n = 150 * units
    gen_months = (
        "января", "февраля", "марта", "апреля", "мая", "июня",
        "июля", "августа", "сентября", "октября", "ноября", "декабря",
    )
    prep_months = (
        "январе", "феврале", "марте", "апреле", "мае", "июне",
        "июле", "августе", "сентябре", "октябре", "ноябре", "декабре",
    )
    before_parts: List[str] = []
    after_parts: List[str] = []
    for i in range(n):
        m_idx = i % 12
        day = 1 + (i % 27)
        day2 = day + 1
        hh = 9 + (i % 10)
        mm = (i % 4) * 15
        before_parts.append(
            "График %d: приём %d–%d %s 2026 года (итог в %s), "
            "сверка %02d.%02d.2026 в %02d:%02d, окно с пн по пт."
            % (i + 1, day, day2, gen_months[m_idx], prep_months[m_idx], day, m_idx + 1, hh, mm)
        )
        after_parts.append(
            "График %d: приём %d и %d %s 2026 года (итог в %s), "
            "сверка %02d.%02d.2026 в %02d:%02d, окно с понедельника по пятницу."
            % (i + 1, day, day2, gen_months[m_idx], prep_months[m_idx], day, m_idx + 1, hh, mm)
        )
    return "\n".join(before_parts), "\n".join(after_parts)


def _gen_unterminated_quotes(units: int) -> Tuple[str, str]:
    n = 160 * units
    lines_b: List[str] = []
    lines_a: List[str] = []
    for i in range(n):
        lines_b.append(
            'Запись %d: спикер сказал: «незакрытая реплика номер %d про 250 руб. и '
            '"второй незакрытый фрагмент %d без финала' % (i + 1, i + 1, i + 1)
        )
        lines_a.append(
            'Запись %d: спикер сказал: «незакрытая реплика номер %d про 250 ₽ и '
            '"второй незакрытый фрагмент %d без финала' % (i + 1, i + 1, i + 1)
        )
    escaped_block = "```python\n'" + "\\'" * (2500 * units) + "\n```\n"
    unclosed_fence = "```text\nхвост без закрытия " + ("слово " * (300 * units))
    before = "\n".join(lines_b) + "\n" + escaped_block + unclosed_fence
    after = "\n".join(lines_a) + "\n" + escaped_block + unclosed_fence
    return before, after


CASE_SPECS: Dict[str, Tuple[str, Callable[[int], Tuple[str, str]]]] = {
    "long_prose": ("Длинный связный текст с числами, именами, датами и оговорками", _gen_long_prose),
    "repeated_numbers": ("Повторяющиеся числа, длинный прайс-лист и перечисления через «и»", _gen_repeated_numbers),
    "dates_and_months": ("Плотные даты, диапазоны, месяцы в падежах, дни недели и время", _gen_dates_and_months),
    "unterminated_quotes": ("Незакрытые ёлочки, прямые кавычки, экранированные строки и незакрытый блок кода", _gen_unterminated_quotes),
}
CASE_ORDER = ("long_prose", "repeated_numbers", "dates_and_months", "unterminated_quotes")


def build_cases(
    case_ids: Sequence[str],
    base_units: int = DEFAULT_BASE_UNITS,
) -> Dict[str, Dict[str, Tuple[str, str]]]:
    """Generate deterministic 1x and 2x synthetic inputs for selected case IDs."""
    built: Dict[str, Dict[str, Tuple[str, str]]] = {}
    for cid in case_ids:
        _, gen = CASE_SPECS[cid]
        built[cid] = {
            "1x": gen(base_units),
            "2x": gen(base_units * 2),
        }
    return built
# END_BLOCK_SYNTHETIC_CASES


# START_BLOCK_RUNNER
def load_standalone(path: Path):
    """Load a standalone check_facts.py file into an isolated module object."""
    global _LOAD_COUNTER
    _LOAD_COUNTER += 1
    mod_name = "_bench_check_facts_%d" % _LOAD_COUNTER
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("Не удалось загрузить модуль: %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(mod_name, None)
    if not callable(getattr(module, "compare", None)):
        raise RuntimeError("В модуле %s нет функции compare(before, after)" % path)
    return module


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _report_summary(report: Dict[str, Any]) -> Dict[str, Any]:
    """Extract strictly non-prose aggregate counts from a compare() report."""
    counts = report.get("counts") or {}
    return {
        "errors_count": len(report.get("errors") or ()),
        "checks_count": len(report.get("checks") or ()),
        "service_count": len(report.get("service") or ()),
        "counts": {str(k): int(v) for k, v in sorted(counts.items())},
    }


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    pos = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    frac = pos - lo
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * frac)


def summarize_samples(samples: Sequence[float], ndigits: int = 4) -> Dict[str, float]:
    ordered = sorted(float(x) for x in samples)
    return {
        "median": round(float(statistics.median(ordered)), ndigits),
        "min": round(ordered[0], ndigits),
        "max": round(ordered[-1], ndigits),
        "p95": round(_percentile(ordered, 95.0), ndigits),
    }


def measure_timing(mod, before: str, after: str) -> Tuple[float, Dict[str, Any]]:
    """Measure one clean wall-clock compare() call in milliseconds (no tracemalloc active)."""
    gc.collect()
    t0 = time.perf_counter()
    res = mod.compare(before, after)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return elapsed_ms, res


def measure_peak_memory(mod, before: str, after: str) -> int:
    """Measure peak Python heap allocation in bytes via tracemalloc for one compare() call."""
    was_tracing = tracemalloc.is_tracing()
    if was_tracing:
        tracemalloc.stop()
    gc.collect()
    tracemalloc.start()
    try:
        mod.compare(before, after)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        if was_tracing:
            tracemalloc.start()
    return int(peak)


def _safe_ratio(num: float, den: float, ndigits: int = 3) -> Optional[float]:
    if den <= 0.0:
        return None
    return round(num / den, ndigits)


def _measure_engine_pair_or_single(
    target_mod,
    against_mod,
    before: str,
    after: str,
    repeats: int,
    warmup: int,
    mem_repeats: int,
) -> Dict[str, Any]:
    for _ in range(warmup):
        if against_mod is not None:
            against_mod.compare(before, after)
        target_mod.compare(before, after)

    target_times: List[float] = []
    against_times: List[float] = []
    target_report = None
    against_report = None

    for idx in range(repeats):
        if against_mod is None:
            dt, rep = measure_timing(target_mod, before, after)
            target_times.append(dt)
            if target_report is None:
                target_report = rep
        elif idx % 2 == 0:
            dt_a, rep_a = measure_timing(against_mod, before, after)
            dt_t, rep_t = measure_timing(target_mod, before, after)
            against_times.append(dt_a)
            target_times.append(dt_t)
            if against_report is None:
                against_report = rep_a
            if target_report is None:
                target_report = rep_t
        else:
            dt_t, rep_t = measure_timing(target_mod, before, after)
            dt_a, rep_a = measure_timing(against_mod, before, after)
            target_times.append(dt_t)
            against_times.append(dt_a)
            if target_report is None:
                target_report = rep_t
            if against_report is None:
                against_report = rep_a

    target_mems: List[float] = []
    against_mems: List[float] = []
    for idx in range(mem_repeats):
        if against_mod is None:
            target_mems.append(float(measure_peak_memory(target_mod, before, after)))
        elif idx % 2 == 0:
            against_mems.append(float(measure_peak_memory(against_mod, before, after)))
            target_mems.append(float(measure_peak_memory(target_mod, before, after)))
        else:
            target_mems.append(float(measure_peak_memory(target_mod, before, after)))
            against_mems.append(float(measure_peak_memory(against_mod, before, after)))

    out: Dict[str, Any] = {
        "input": {
            "before_chars": len(before),
            "after_chars": len(after),
            "before_bytes": len(before.encode("utf-8")),
            "after_bytes": len(after.encode("utf-8")),
            "before_sha256": _sha256_text(before),
            "after_sha256": _sha256_text(after),
        },
        "target": {
            "time_ms": summarize_samples(target_times, ndigits=3),
            "peak_mem_bytes": summarize_samples(target_mems, ndigits=1),
            "peak_mem_kib": summarize_samples([m / 1024.0 for m in target_mems], ndigits=2),
            "report_summary": _report_summary(target_report or {}),
        },
    }
    if against_mod is not None:
        t_med = out["target"]["time_ms"]["median"]
        a_time = summarize_samples(against_times, ndigits=3)
        a_mem = summarize_samples(against_mems, ndigits=1)
        a_mem_kib = summarize_samples([m / 1024.0 for m in against_mems], ndigits=2)
        out["against"] = {
            "time_ms": a_time,
            "peak_mem_bytes": a_mem,
            "peak_mem_kib": a_mem_kib,
            "report_summary": _report_summary(against_report or {}),
        }
        out["paired"] = {
            "time_ratio_after_over_before": _safe_ratio(t_med, a_time["median"], ndigits=3),
            "peak_mem_ratio_after_over_before": _safe_ratio(
                out["target"]["peak_mem_bytes"]["median"],
                a_mem["median"],
                ndigits=3,
            ),
            "report_json_equal": json_values_equal(against_report, target_report),
        }
    return out


def run_benchmark(
    target_path: Path = DEFAULT_TARGET,
    against_path: Optional[Path] = None,
    case_ids: Sequence[str] = CASE_ORDER,
    repeats: int = DEFAULT_REPEATS,
    warmup: int = DEFAULT_WARMUP,
    base_units: int = DEFAULT_BASE_UNITS,
    mem_repeats: int = DEFAULT_MEM_REPEATS,
) -> Dict[str, Any]:
    """Run the 1x/2x synthetic benchmark for target (and optional --against) check_facts.py."""
    target_mod = load_standalone(target_path)
    against_mod = load_standalone(against_path) if against_path is not None else None
    actual_mem_repeats = max(1, mem_repeats)

    built = build_cases(case_ids, base_units=base_units)
    cases_out: Dict[str, Any] = {}

    for cid in case_ids:
        scales: Dict[str, Any] = {}
        for scale_key in ("1x", "2x"):
            before, after = built[cid][scale_key]
            scales[scale_key] = _measure_engine_pair_or_single(
                target_mod=target_mod,
                against_mod=against_mod,
                before=before,
                after=after,
                repeats=repeats,
                warmup=warmup,
                mem_repeats=actual_mem_repeats,
            )

        t1 = scales["1x"]["target"]["time_ms"]["median"]
        t2 = scales["2x"]["target"]["time_ms"]["median"]
        m1 = scales["1x"]["target"]["peak_mem_bytes"]["median"]
        m2 = scales["2x"]["target"]["peak_mem_bytes"]["median"]
        growth: Dict[str, Any] = {
            "target_time_2x_over_1x": _safe_ratio(t2, t1, ndigits=3),
            "target_peak_mem_2x_over_1x": _safe_ratio(m2, m1, ndigits=3),
        }
        if against_mod is not None:
            a1 = scales["1x"]["against"]["time_ms"]["median"]
            a2 = scales["2x"]["against"]["time_ms"]["median"]
            am1 = scales["1x"]["against"]["peak_mem_bytes"]["median"]
            am2 = scales["2x"]["against"]["peak_mem_bytes"]["median"]
            growth["against_time_2x_over_1x"] = _safe_ratio(a2, a1, ndigits=3)
            growth["against_peak_mem_2x_over_1x"] = _safe_ratio(am2, am1, ndigits=3)

        cases_out[cid] = {
            "description": CASE_SPECS[cid][0],
            "scales": scales,
            "doubling_growth": growth,
        }

    # Aggregate rollups across all measured cases and scales.
    max_time_growth = max(
        (c["doubling_growth"]["target_time_2x_over_1x"] or 0.0) for c in cases_out.values()
    )
    max_mem_growth = max(
        (c["doubling_growth"]["target_peak_mem_2x_over_1x"] or 0.0) for c in cases_out.values()
    )
    summary: Dict[str, Any] = {
        "cases_count": len(cases_out),
        "max_target_time_2x_growth": round(max_time_growth, 3),
        "max_target_peak_mem_2x_growth": round(max_mem_growth, 3),
    }
    if against_mod is not None:
        time_ratios = [
            scales_data["paired"]["time_ratio_after_over_before"]
            for c in cases_out.values()
            for scales_data in c["scales"].values()
            if scales_data["paired"]["time_ratio_after_over_before"] is not None
        ]
        mem_ratios = [
            scales_data["paired"]["peak_mem_ratio_after_over_before"]
            for c in cases_out.values()
            for scales_data in c["scales"].values()
            if scales_data["paired"]["peak_mem_ratio_after_over_before"] is not None
        ]
        all_equal = all(
            scales_data["paired"]["report_json_equal"]
            for c in cases_out.values()
            for scales_data in c["scales"].values()
        )
        summary["max_paired_time_ratio"] = round(max(time_ratios), 3) if time_ratios else None
        summary["max_paired_peak_mem_ratio"] = round(max(mem_ratios), 3) if mem_ratios else None
        summary["all_reports_json_equal"] = all_equal

    return {
        "schema_version": 1,
        "environment": {
            "python_version": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
        },
        "config": {
            "target": str(target_path),
            "target_sha256": hashlib.sha256(target_path.read_bytes()).hexdigest(),
            "against": str(against_path) if against_path is not None else None,
            "against_sha256": (
                hashlib.sha256(against_path.read_bytes()).hexdigest()
                if against_path is not None else None
            ),
            "repeats": repeats,
            "mem_repeats": actual_mem_repeats,
            "warmup": warmup,
            "base_units": base_units,
            "cases": list(case_ids),
        },
        "summary": summary,
        "cases": cases_out,
    }
# END_BLOCK_RUNNER


# START_BLOCK_CLI
def check_thresholds(
    result: Dict[str, Any],
    max_growth: Optional[float],
    max_slowdown: Optional[float],
    max_mem_ratio: Optional[float],
) -> List[str]:
    """Check optional regression thresholds and return human-readable Russian violations."""
    violations: List[str] = []
    for cid, cdata in result["cases"].items():
        tg = cdata["doubling_growth"]["target_time_2x_over_1x"]
        if max_growth is not None and tg is not None and tg > max_growth:
            violations.append(
                "%s: рост времени 2x/1x = %.3fx превышает порог %.3fx" % (cid, tg, max_growth)
            )
        for sk, sdata in cdata["scales"].items():
            paired = sdata.get("paired")
            if not paired:
                continue
            tr = paired["time_ratio_after_over_before"]
            mr = paired["peak_mem_ratio_after_over_before"]
            if max_slowdown is not None and tr is not None and tr > max_slowdown:
                violations.append(
                    "%s [%s]: замедление after/before = %.3fx превышает порог %.3fx"
                    % (cid, sk, tr, max_slowdown)
                )
            if max_mem_ratio is not None and mr is not None and mr > max_mem_ratio:
                violations.append(
                    "%s [%s]: рост пика памяти after/before = %.3fx превышает порог %.3fx"
                    % (cid, sk, mr, max_mem_ratio)
                )
    return violations


def format_human(result: Dict[str, Any]) -> str:
    cfg = result["config"]
    env = result["environment"]
    lines: List[str] = [
        "Замер check_facts.py (Python %s, повторы=%d, память=%d, прогрев=%d, база=%d)"
        % (env["python_version"], cfg["repeats"], cfg["mem_repeats"], cfg["warmup"], cfg["base_units"]),
        "Цель: %s (sha256:%s)" % (cfg["target"], cfg["target_sha256"][:12]),
    ]
    if cfg["against"]:
        lines.append("База (--against): %s (sha256:%s)" % (cfg["against"], cfg["against_sha256"][:12]))
    for cid, cdata in result["cases"].items():
        s1 = cdata["scales"]["1x"]
        s2 = cdata["scales"]["2x"]
        g = cdata["doubling_growth"]
        t1 = s1["target"]["time_ms"]["median"]
        t2 = s2["target"]["time_ms"]["median"]
        m1 = s1["target"]["peak_mem_kib"]["median"]
        m2 = s2["target"]["peak_mem_kib"]["median"]
        line = (
            "  %-20s | 1x: %7.2f мс, %8.1f КиБ (%d симв.) | "
            "2x: %7.2f мс, %8.1f КиБ (%d симв.) | рост 2x/1x: время=%sx, память=%sx"
            % (
                cid,
                t1, m1, s1["input"]["before_chars"],
                t2, m2, s2["input"]["before_chars"],
                g["target_time_2x_over_1x"],
                g["target_peak_mem_2x_over_1x"],
            )
        )
        lines.append(line)
        if cfg["against"]:
            p1 = s1["paired"]
            p2 = s2["paired"]
            lines.append(
                "    сравнение after/before: 1x время=%sx память=%sx json=%s | "
                "2x время=%sx память=%sx json=%s"
                % (
                    p1["time_ratio_after_over_before"],
                    p1["peak_mem_ratio_after_over_before"],
                    "совпал" if p1["report_json_equal"] else "ОТЛИЧАЕТСЯ",
                    p2["time_ratio_after_over_before"],
                    p2["peak_mem_ratio_after_over_before"],
                    "совпал" if p2["report_json_equal"] else "ОТЛИЧАЕТСЯ",
                )
            )
    s = result["summary"]
    lines.append(
        "Итог: макс. рост 2x/1x время=%sx, память=%sx"
        % (s["max_target_time_2x_growth"], s["max_target_peak_mem_2x_growth"])
    )
    if cfg["against"]:
        lines.append(
            "Парное сравнение: макс. время=%sx, макс. память=%sx, отчёты JSON=%s"
            % (
                s["max_paired_time_ratio"],
                s["max_paired_peak_mem_ratio"],
                "все совпали" if s["all_reports_json_equal"] else "ЕСТЬ РАСХОЖДЕНИЯ",
            )
        )
    return "\n".join(lines)


def _parse_cases(raw: Optional[str]) -> Tuple[str, ...]:
    if not raw:
        return CASE_ORDER
    picked = tuple(part.strip() for part in raw.split(",") if part.strip())
    if not picked:
        raise ValueError("Пустой список сценариев --cases")
    unknown = [c for c in picked if c not in CASE_SPECS]
    if unknown:
        raise ValueError("Неизвестные сценарии: %s (доступны: %s)" % (", ".join(unknown), ", ".join(CASE_ORDER)))
    return picked


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Воспроизводимый замер скорости и пика памяти check_facts.py с удвоением ввода.",
    )
    ap.add_argument("--target", type=Path, default=DEFAULT_TARGET, help="Путь к проверяемому check_facts.py")
    ap.add_argument("--against", type=Path, default=None, help="Путь к базовому check_facts.py для парного сравнения")
    ap.add_argument("--repeats", type=int, default=DEFAULT_REPEATS, help="Число замеров времени (1..%d)" % MAX_REPEATS)
    ap.add_argument("--mem-repeats", type=int, default=DEFAULT_MEM_REPEATS, help="Число замеров пика памяти (1..%d)" % MAX_MEM_REPEATS)
    ap.add_argument("--warmup", type=int, default=DEFAULT_WARMUP, help="Число прогревочных прогонов (0..%d)" % MAX_WARMUP)
    ap.add_argument("--base-units", type=int, default=DEFAULT_BASE_UNITS, help="Множитель базового размера (1..%d)" % MAX_BASE_UNITS)
    ap.add_argument("--cases", type=str, default=None, help="Список сценариев через запятую (%s)" % ",".join(CASE_ORDER))
    ap.add_argument("--max-growth", type=float, default=None, help="Порог роста времени 2x/1x (код 1 при превышении)")
    ap.add_argument("--max-slowdown", type=float, default=None, help="Порог замедления after/before при --against")
    ap.add_argument("--max-mem-ratio", type=float, default=None, help="Порог роста пика памяти after/before при --against")
    ap.add_argument("--json", action="store_true", help="Вывести агрегированный отчёт в JSON")
    args = ap.parse_args(argv)

    if not (1 <= args.repeats <= MAX_REPEATS):
        print("Ошибка: --repeats должен быть от 1 до %d" % MAX_REPEATS, file=sys.stderr)
        return 2
    if not (1 <= args.mem_repeats <= MAX_MEM_REPEATS):
        print("Ошибка: --mem-repeats должен быть от 1 до %d" % MAX_MEM_REPEATS, file=sys.stderr)
        return 2
    if not (0 <= args.warmup <= MAX_WARMUP):
        print("Ошибка: --warmup должен быть от 0 до %d" % MAX_WARMUP, file=sys.stderr)
        return 2
    if not (1 <= args.base_units <= MAX_BASE_UNITS):
        print("Ошибка: --base-units должен быть от 1 до %d" % MAX_BASE_UNITS, file=sys.stderr)
        return 2
    for flag, val in (("--max-growth", args.max_growth), ("--max-slowdown", args.max_slowdown), ("--max-mem-ratio", args.max_mem_ratio)):
        if val is not None and (not math.isfinite(val) or val <= 0):
            print("Ошибка: %s должен быть положительным конечным числом" % flag, file=sys.stderr)
            return 2
    try:
        case_ids = _parse_cases(args.cases)
    except ValueError as exc:
        print("Ошибка: %s" % exc, file=sys.stderr)
        return 2

    if not args.target.is_file():
        print("Ошибка: не найден файл --target: %s" % args.target, file=sys.stderr)
        return 2
    if args.against is not None and not args.against.is_file():
        print("Ошибка: не найден файл --against: %s" % args.against, file=sys.stderr)
        return 2

    try:
        result = run_benchmark(
            target_path=args.target,
            against_path=args.against,
            case_ids=case_ids,
            repeats=args.repeats,
            warmup=args.warmup,
            base_units=args.base_units,
            mem_repeats=args.mem_repeats,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print("Ошибка выполнения замера: %s" % exc, file=sys.stderr)
        return 2

    violations = check_thresholds(result, args.max_growth, args.max_slowdown, args.max_mem_ratio)
    result["threshold_violations"] = violations

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_human(result))
        for v in violations:
            print("ПРЕВЫШЕНИЕ ПОРОГА: %s" % v, file=sys.stderr)

    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
# END_BLOCK_CLI
