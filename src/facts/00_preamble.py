#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Detect loss, addition, rebinding or reversal in Russian edits.
# Exact numbers: units, ranges, ratios, versions/IPs, accounts, ordinals, compounds.
# Dates, clocks, durations, names, acronyms, rates, links, phones, email, speech
# (nested quotes, direct speech, punctuation, blockquotes), code, negation, hedges, deltas;
# person/item/date/tax ID links, appositives, full names, action/object modality, degree,
# scope, direction, HTML, service text. Ignore assistant utm_source, chat citations, invisibles, homoglyphs.
# SCOPE: Offline heuristic. Checks block ready notes pending review.
# Errors are likely; receipts count source items, not verified facts.
# DEPENDS: Python 3.8+ stdlib.
# LINKS: M-CHECK-FACTS; R-FACTS; R-RECEIPT; R-DETECTOR-RISK; DF-SKILL; V-M-CHECK-FACTS.
# KEYWORDS: отрицание, только, обязательность, рост, падение, открытие, инициалы, ИНН.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# _canon_num: exact decimal scaling.
# _ordinal / _calendar_day / _pair_short_dates: ranks vs dates.
# _hour_unit / _align_hours / _time_change: clocks vs durations.
# _term_groups / _term_changes: zones, durations, rates.
# extract: text -> Facts.
# _quotes: line-local quotes, speech punctuation.
# clause_spans / list_clauses / clause_span / is_list: binding spans.
# _link_changes / _local_checks: cancel intact links, even repeats.
# _person_groups / _binding_checks: dates, people, labelled org IDs.
# compare: errors, checks, service, counts.
# _service_regions: wrappers, tails, offers for both modality passes.
# render / receipt / receipt_hint: findings and source counts.
# main: CLI; exit 0/1/2.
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
