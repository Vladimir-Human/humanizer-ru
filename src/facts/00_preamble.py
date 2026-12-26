#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# START_MODULE_CONTRACT
# PURPOSE: Compare an original Russian text with its edited version and report lost, invented,
#          rebound or inverted facts: numbers (with SI/IT/currency units, ranges, ratios, versions/IPs,
#          exact decimals, grouped bank accounts, ordinals, compound adjectives), dates, clock times vs
#          durations, names/acronyms, rate limits, URLs (assistant utm_source ignored), phones, e-mails,
#          quotes (nested guillemets, direct speech and its punctuation, blockquotes), inline/fenced code,
#          negations, directional hedges, comparison deltas,
#          person/item/date/tax ID bindings (incl. appositives), full names, action/object modality,
#          intensifiers, scope, direction, HTML tags and assistant service wrappers. Both texts are read
#          without chat citations, invisibles and homoglyphs.
# SCOPE: heuristic, offline, stdlib only. Errors are likely real; checks need a human look.
#        A receipt counts source items, not confirmed facts. Checks block a ready-to-copy note.
# DEPENDS: Python 3.8+ standard library.
# LINKS: M-CHECK-FACTS; R-FACTS; R-RECEIPT; R-DETECTOR-RISK; DF-SKILL; V-M-CHECK-FACTS.
# KEYWORDS: отрицание, только, обязательность, рост, падение, открытие, инициалы, ИНН.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# _canon_num: a numeric token and a decimal scale -> exact comparison key (no binary rounding).
# _ordinal / _calendar_day / _pair_short_dates: agreed ordinals and calendar days, not version numbers.
# _hour_unit / _align_hours / _time_change: keep clock precision distinct from elapsed hours.
# _term_groups / _term_changes: compare explicit zones, duration qualifiers and per-object rate limits.
# extract: text -> Facts (numbers, ratios, dates, months, urls, emails, phones, names, quotes, negations, code, sentences).
# _quotes: same-line quotations outside code, including long direct speech. Unique word matches retain punctuation.
# clause_spans / list_clauses / clause_span / is_list: clause/appositive/«и» splitting for binding checks.
# _link_changes / _local_checks: cancel intact links before comparing clauses, including repeated actions.
# _person_groups / _binding_checks: explicit personal identities, calendar dates and labelled organisation IDs.
# compare: (before, after) -> {"errors", "checks", "service", "counts"}.
# _service_regions: removed wrappers, tail notes and offer spans shared by both modality passes.
# render / receipt / receipt_hint: Russian report, source counts, losses and manual review.
# main: CLI `check_facts.py before.txt after.txt [--json] [--encoding ENC]`; exit 0/1/2.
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
