#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Find lost, new, rebound or inverted facts in Russian drafts: exact numbers
# (units, ranges, ratios, versions/IPs, accounts, ordinals, compounds), dates, clocks and durations;
# names, acronyms, rates, links (ignore assistant utm_source), phones, email, quotes (nested,
# direct, punctuation, blockquotes), code, negations, hedges, deltas, person/item/date/tax ID
# links (incl. appositives), full names, action/object modality, intensifiers, scope, direction,
# HTML and service wrappers. Ignore chat citations, invisibles, homoglyphs.
# SCOPE: Offline stdlib heuristic; checks require review and block the ready note.
# Errors are likely. Receipts count source items, not verified facts.
# DEPENDS: Python 3.8+ standard library.
# LINKS: M-CHECK-FACTS; R-FACTS; R-RECEIPT; R-DETECTOR-RISK; DF-SKILL; V-M-CHECK-FACTS.
# KEYWORDS: отрицание, только, обязательность, рост, падение, открытие, инициалы, ИНН.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# _canon_num: scaled exact decimals.
# _ordinal / _calendar_day / _pair_short_dates: ranks and dates, not versions.
# _hour_unit / _align_hours / _time_change: clocks/durations.
# _term_groups / _term_changes: zones, qualified durations, per-object rates.
# extract: text -> Facts.
# _quotes: same-line prose quotes, unique speech punctuation.
# clause_spans / list_clauses / clause_span / is_list: split clauses for binding.
# _link_changes / _local_checks: cancel stable links, including repeated actions.
# _person_groups / _binding_checks: people, dates, labelled organisation IDs.
# compare: drafts -> errors/checks/service/counts.
# _service_regions: removed wrappers, tails, offers; both modality passes.
# render / receipt / receipt_hint: report, source counts, losses, review.
# main: check_facts.py before.txt after.txt [--json] [--encoding ENC]; exit 0/1/2.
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
