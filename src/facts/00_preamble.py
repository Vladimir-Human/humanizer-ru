#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Detect loss, addition, rebinding or reversal in Russian edits.
# SCOPE: Offline heuristic for values, names, dates, times, speech, links, code,
# conditions, bindings and service text. Receipts count source items, not proven
# matches; unresolved checks block ready notes.
# DEPENDS: Python 3.8+ stdlib.
# LINKS: M-CHECK-FACTS; R-FACTS; R-RECEIPT; R-DETECTOR-RISK; DF-SKILL; V-M-CHECK-FACTS.
# KEYWORDS: отрицание, только, обязательность, рост, падение, открытие, инициалы, ИНН.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# Numbers/time: _canon_num, _ordinal, _calendar_day, _pair_short_dates, _align_hours.
# extract / _quotes: positioned facts and speech. _term_changes: units and zones.
# clause_spans / _link_changes / _binding_checks: relationships, including repeats.
# compare / _service_regions: errors, checks, service items, source counts.
# render / receipt / receipt_hint: output. main: CLI, exits 0/1/2.
# END_MODULE_MAP
"""Сверка фактов до и после правки.

    python check_facts.py до.txt после.txt                 # отчёт по-русски
    python check_facts.py до.txt после.txt --json          # то же в JSON (+ receipt)
    python check_facts.py - после.txt                      # исходник из stdin
    python check_facts.py до.txt после.txt --encoding cp1251

В конце отчёта — строка для заметок «Сверка скриптом: …» или подсказка, что проверить.
Код выхода: 0 — ошибок нет, 1 — есть ошибки, 2 — файл не читается или неверные аргументы.
"""
from __future__ import annotations

import bisect
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlsplit, urlunsplit

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
