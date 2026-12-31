

# START_CONTRACT: compare
# PURPOSE: Compare facts, units, percent roles, service prices, speech and notes.
# INPUTS: before, after (str).
# OUTPUTS: errors [{kind, what, detail}], checks [], service [], counts {}.
# SIDE_EFFECTS: none.
# END_CONTRACT: compare
def compare(before: str, after: str) -> Dict:
    return _compare_calendar_scoped(before, after)


# R-FACTS.same-price-service: require named services, not just repeated prices.
_FEE_KIND = {word: group[0] for group in (
    ("доступ", "вход", "пропуск", "билет", "посещение"),
    ("парковка", "стоянка", "паркинг", "автостоянка"),
    ("доставка", "пересылка", "отправка", "перевозка"),
    ("упаковка", "фасовка"), ("прокат", "аренда"),
    ("хранение", "сохранность"), ("установка", "монтаж"),
    ("ремонт", "починка"), ("страховка", "страхование"),
    ("завтрак",), ("обед",), ("ужин",), ("уборка", "клининг"),
) for word in group}


def _fee_keys(fs, items):
    keys = []
    for f in items:
        row = fs.sentences[f.sent]
        j = f.pos - fs.starts[f.sent]
        if row[j + len(f.raw):].strip() not in ("", ".", "!"):
            return []
        m = re.fullmatch(r"\s*([а-яё]+)(?:\s+(?:стоит|обойд[её]тся\s+в)\s+|\s*[—–:-]\s*)", row[:j].lower())
        if not m or m[1] not in _FEE_KIND:
            return []
        keys.append(_FEE_KIND[m[1]])
    return keys


def _extra_fees(fs, items, other, kept, currencies):
    # A missing unit may indicate a substitution.
    delta = Counter(f.unit for f in items)
    delta.subtract(f.unit for f in kept)
    extra = {}
    if min(delta.values()) < 0:
        return extra
    for unit in currencies:
        if not delta[unit]:
            continue
        prices = [f for f in items if f.unit == unit]
        keys = _fee_keys(fs, prices)
        keep = set(_fee_keys(other, (f for f in kept if f.unit == unit)))
        if keep and keep < set(keys):
            extra.update((f.pos, key + unit + ":" + f.value)
                         for f, key in zip(prices, keys) if key not in keep)
    return extra


def _changed_fee(fb, b, fa, a, change):
    # Quote the changed service, not the first use of its currency.
    units = {f.unit for f in change}
    b, a = ([f for f in group if f.unit in units] for group in (b, a))
    old = dict(zip(_fee_keys(fb, b), b))
    new = dict(zip(_fee_keys(fa, a), a))
    if len(old) == len(b) == len(a) and old.keys() == new.keys():
        pairs = [(f, new[k]) for k, f in old.items() if f.unit != new[k].unit]
        if len(pairs) == 1:
            return pairs[0]
    return change


def _stage_label(fs, f):
    return f.unit == "номер" and fs.rank_heads.get(f.pos) in (None, "этап", "шаг")


def _dated_stage_markers(before, fb, after, fa, skip=()):
    empty = (set(), set(), [])
    if "этап" not in before.lower() or not any(f.unit == "номер" for f in fb.of("number")):
        return empty

    def timeline(text, facts, spans=()):
        years, amounts, marks = [], [Counter()], []
        for f in sorted(facts.of("number"), key=lambda x: x.pos):
            if spans and not f.unit and any(a <= f.pos < b for a, b in spans):
                continue
            if _stage_label(facts, f):
                marks.append(f)
            elif (f.unit == "год" and re.fullmatch(r"[1-9][0-9]{3}", f.value)
                  and re.fullmatch(r"[0-9]{4}\s+год(?:у|а)?", f.raw, re.I)):
                if years and (f.value <= years[-1].value or f.sent <= years[-1].sent):
                    return None
                years.append(f)
                amounts.append(Counter())
            elif not years and f.unit != "номер":
                return None
            else:
                amounts[-1][(f.value, facts.rank_heads.get(f.pos, f.unit), f.hedge)] += 1

        scan = _mask_spans(text, spans) if spans else text
        if len(years) < 3 or len(re.findall(
                r"(?<![а-яё])этап(?:а|у|е|ом|ы|ов|ам|ами|ах)?(?![а-яё])", scan, re.I)) != len(marks):
            return None
        at = {y.sent: i for i, y in enumerate(years)}
        slots = [None] * len(years)
        for f in marks:
            i = at.get(f.sent)
            if i is None or slots[i] is not None or f.hedge:
                return None
            y, end = years[i], f.pos + len(f.raw)
            prefix = text[facts.starts[f.sent]:f.pos].strip().lower()
            noun = f.raw.lower().split()[-1]
            if ((prefix, noun) not in (("на", "этапе"), ("", "этап")) or end > y.pos
                    or not re.fullmatch(r"[\s,(:—–-]*(?:в\s+)?", text[end:y.pos], re.I)):
                return None
            slots[i] = f
        return [y.value for y in years], amounts, slots

    left, right = timeline(before, fb, skip), timeline(after, fa)
    if not left or not right or left[:2] != right[:2]:
        return empty
    years, _, src = left
    dst = right[2]

    def consecutive(slots):
        return all(f is not None and f.value == str(i) for i, f in enumerate(slots, 1))

    if not consecutive(src) and not (consecutive(dst) and sum(f is not None for f in src) >= 2):
        return empty
    changed = [
        {"kind": "changed", "what": "номер этапа",
         "detail": "%s: %s → %s" % (year, old.raw, new.raw)}
        for year, old, new in zip(years, src, dst)
        if old is not None and new is not None and old.value != new.value
    ]
    if changed:
        return set(), set(), changed
    def missing(row, other):
        return {f.pos for f, g in zip(row, other) if f and not g and not f.raw[0].isdecimal()}
    return missing(src, dst), missing(dst, src), []


def _label_prose(text, fences):
    return _mask_spans(_quote_scan(text), [f[:2] for f in fences])


def _unquoted_rows(text, fences):
    text = _label_prose(text, fences)
    text = re.sub(rf"(?m)^[{SEP}\t]*>[^\r\n]*", lambda m: " " * len(m[0]), text)
    ends = {"«": "»", "„": "“”", "“": "”", '"': '"'}
    opens, spans = [], []
    for m in re.finditer(r'[«»„“”"]', text):
        c = m[0]
        if opens and c in opens[-1]:
            opens.pop()
            if not opens:
                spans[-1][1] = m.end()
        elif c in ends:
            if not opens:
                spans.append([m.start(), len(text)])
            opens.append(ends[c])
    return _mask_spans(text, spans)


def _stage_swaps(fs, text):
    original = text
    text = _unquoted_rows(text, _code_fence_spans(text))
    nums = fs.of("number")
    labels = sum(_stage_label(fs, f) and text.startswith(f.raw, f.pos) for f in nums)
    if labels < 2:
        return {}
    at = {f.pos: f for f in nums}
    rows, commas = {}, set()
    shape = re.compile(rf"[{SEP}\t]*на{_SPACE}(.+?){_SPACE}([а-яё]{{1,28}}ли){_SPACE}"
                       rf"(.+?){_SPACE}([а-яё]{{2,32}})[{SEP}\t]*", re.I)
    for part in re.finditer(r"[^,;.!?\r\n]+", text):
        i, j = part.span()
        m = shape.fullmatch(text, i, j) if j - i <= 192 else None
        if not m or text[i:j] != original[i:j]:
            continue
        label, qty = at.get(m.start(1)), at.get(m.start(3))
        if not (label and label.unit == "номер" and label.raw == m[1] and not label.hedge
                and qty and not qty.hedge and qty.value.isdecimal() and m[2] not in ITEM_NOUN_LI
                and m[2].islower() and m[4].islower()):
            continue
        noun = re.search(r"(этап|шаг)е\b", label.raw, re.I)
        unit = m[4]
        if not noun:
            continue
        if qty.unit:
            if qty.unit != "₽" or unit not in ("рубль", "рубля", "рублей") or qty.raw != text[m.start(3):m.end(4)]:
                continue
            unit = qty.unit
        elif qty.raw != m[3]:
            continue
        elif re.fullmatch(r"проб[уы]?|образ(?:ец|ца|цов)", unit):
            unit = "@" + unit[:4]
        elif len(unit) >= 5 and unit.endswith(plural(int(qty.value[-2:]), ("ку", "ки", "ок"))):
            unit = "#" + unit[:-2]
        rows[noun[1].lower(), label.value, m[2], unit] = qty.value
        commas ^= {p for p in (i - 1, j) if 0 <= p < len(text) and text[p] == ","}
    return rows if (not commas and len(rows) == labels == len({k[:2] for k in rows})
                    and len({k[2:] for k in rows}) == 1) else {}


def _separate_common_years(fb, fa, before, after):
    if min(len(fb.calendar_years), len(fa.calendar_years)) < 2:
        return 0
    bound = []
    for group, text in ((fb, before), (fa, after)):
        rows = list(_date_links(group, _person_groups(group, text)))
        by_owner = {owner: value for owner, value, _ in rows if value[1]}
        if len(rows) != len(by_owner) or len(by_owner) != len(group.calendar_years):
            return 0
        bound.append(by_owner)
    a, b = bound
    rm = _align_keys(a, b)
    if rm:
        b = {rm.get(k, k): v for k, v in b.items()}
    if set(a) != set(b):
        return 0
    changed = [k for k in a if a[k] != b[k]]
    if changed:
        if len(changed) != 2:
            return 0
        k, j = changed
        if not _calendar_exchange(a[k], b[k], a[j], b[j]):
            return 0
    paired = Counter(y for _, y in fb.calendar_years.values()) & Counter(y for _, y in fa.calendar_years.values())
    if not paired:
        return 0
    for group in (fb, fa):
        remaining, kept = paired.copy(), []
        for f in group.items:
            if (f.kind == "number" and f.pos in group.calendar_years
                    and group.calendar_years[f.pos][1] == f.value and remaining[f.value]):
                remaining[f.value] -= 1
            else:
                kept.append(f)
        group.items = kept
    return sum(paired.values())


def _compare_calendar_scoped(before: str, after: str) -> Dict:
    def finding(kind, what, detail):
        return {"kind": kind, "what": what, "detail": detail}

    before_st, after_st = (_strip_tracking(s, keep_stress=True) for s in (before, after))
    before, after = map(_strip_prose_stress, (before_st, after_st))
    prose_before, prose_after = map(_mask_code_fences, (before, after))
    fb = extract(before, stripped=True)
    if before == after:
        fa = Facts(fb.items[:], fb.sentences[:], fb.starts[:])
        fa.calendar_years, fa.rank_heads, fa.stage_refs = map(dict, (fb.calendar_years, fb.rank_heads, fb.stage_refs))
    else:
        fa = extract(after, stripped=True)
    def heading(fs, f):
        row = fs.sentences[f.sent]
        s = re.sub(r"^(?:(?:__|[>#*+-]|\d{1,2}[.)])\s*)+", "", row.lstrip())
        return (f.pos - fs.starts[f.sent] == len(row) - len(s) and
                s.startswith(f.raw) and re.match(r"[.*]*$|\.(?:__?|\*{1,2})\s|(?:__|\*{0,2})(?:\.?$|:| [—–-] )", s[len(f.raw):]))

    sides = fb, fa
    def heading_titles(fs, heads, single):
        groups = {}
        rows = {f.sent for f in heads}
        for f in heads:
            tail = fs.sentences[f.sent][f.pos - fs.starts[f.sent] + len(f.raw):]
            title = tail.strip(" \t\r\n.*_:;—–-")
            if not title and f.sent + 1 < len(fs.sentences) and f.sent + 1 not in rows:
                title = fs.sentences[f.sent + 1]
            key = " ".join(title.lower().replace("*", "").replace("__", "").strip(" .!?…").split())
            if single:
                key = re.sub(r"[0-9]+", "#", key)
            groups.setdefault(key, []).append(f)
        return groups

    def optional(f):
        return f.raw.lower().startswith(("этап", "шаг")) and "№" not in f.raw and not re.search("[а-яё]$", f.raw, re.I)

    def counts(row, post):
        return Counter(f.value for f in row if optional(f) == post)

    promoted = set(), set()
    def promote(i, row, other, mixed=False):
        budget = (counts(other, False) - counts(row, False)) & (counts(row, True) - counts(other, True))
        for f in row:
            if optional(f) and (budget[f.value] or mixed and len(row) == 1 and not optional(other[0])):
                promoted[i].add(f.pos)
                budget[f.value] -= 1

    def remainder(row, other):
        rest = Counter(f.value for f in row) - Counter(f.value for f in other)
        if sum(rest.values()) == 1:
            return next(f for f in row if f.value in rest)

    changed_heads = []
    for noun in ("этап", "шаг"):
        heads = [sorted((f for f in (*fs.stage_refs.values(), *fs.of("number"))
                 if f.unit == "номер" and (f.raw.lower().startswith(noun) or f.raw.lower().split()[-1].startswith(noun))
                 and heading(fs, f)), key=lambda f: f.pos) for fs in sides]
        if noun == "этап":
            for i in range(2):
                promote(i, heads[i], heads[1-i])
        if not all(heads):
            continue
        single = all(len(h) == 1 for h in heads)
        groups = [heading_titles(fs, h, single) for fs, h in zip(sides, heads)]
        seen = [{f.value for f in h} for h in heads]
        for k, left in groups[0].items():
            right = groups[1].get(k, ())
            if len(left) != len(right):
                continue
            if noun == "шаг":
                promote(0, left, right, True)
                promote(1, right, left, True)
            a, b = (left[0], right[0]) if len(left) == 1 else (remainder(left, right), remainder(right, left))
            if a and b and a.value != b.value and (optional(a) and optional(b) or a.value in seen[1] and b.value in seen[0]):
                changed_heads.append(finding("changed", "номер " + noun + "а", a.raw + " → " + b.raw))
    shared = []
    for i, fs in enumerate(sides):
        used = {f.pos + len(f.raw) for f in fs.of("number") if f.unit == "номер"}
        refs = {}
        for p, f in fs.stage_refs.items():
            if f.pos + len(f.raw.split()[0]) in used:
                continue
            if optional(f) and f.pos not in promoted[i] and heading(fs, f):
                continue
            refs[p] = f
        fs.items = [f for f in fs.items if not (f.kind == "number" and not f.unit and f.pos in refs)]
        fs.items.extend(refs.values())
        shared.append(Counter(f.value for f in refs.values() if f.raw.lower().startswith("этап")))
    shared = shared[0] & shared[1]
    paired_years = _separate_common_years(fb, fa, before, after)
    _pair_short_dates(fb, fa)
    _pair_short_dates(fa, fb)
    errors: List[Dict] = changed_heads
    if any(_stage_label(fb, f) for f in fb.items):
        a, b = _stage_swaps(fb, before), _stage_swaps(fa, after)
        if a and a.keys() == b.keys() and Counter(a.values()) == Counter(b.values()):
            for key, value in a.items():
                if value != b[key]:
                    noun, label = key[:2]
                    errors.append(finding("changed", "количество на " + noun + "е",
                                      f"{noun} {label}: {value} → {b[key]}"))
    service: List[Dict] = []
    checks: List[Dict] = _pair_dot_decimals(fb, fa) + _pair_dot_decimals(fa, fb)

    # START_BLOCK_SERVICE
    service_spans, tail_spans, offers = _service_regions(before, _norm(after.lower()))

    uncertain = {}
    reviewed = 0

    def review(f):
        checks.append(finding("service_boundary", "число",
                          "Неясна граница служебной реплики: «%s». Возможно, потеряно число %s" % (uncertain[f.pos], f.raw)))

    if offers:
        start, end, arg = offers[0]
        prefix = re.sub(r"(?m)^[ \t]*(?:-{3,}|_{3,}|\*{3,})[ \t]*\Z", "", before[:start].rstrip()).strip()
        if prefix and prefix == after.strip() and re.fullmatch(r"[.!?…]?\s*", before[end:]):
            m = re.fullmatch(r"\s*(?:(?:ещ[её]\s+один\s+)?(?:вариант|текст|пост|письмо|объявление|его|версию)\s+)?(?:в|до|на)\s+([0-9]{1,6})\s+(?:знак(?:а|ов)?|символ(?:а|ов)?|слов(?:о|а)?|строк(?:у|и)?)", before[arg:end], re.I)
            if m:
                uncertain[arg + m.start(1)] = m[0].strip()

    counted = set()

    def is_counter(text: str, f: Fact) -> bool:
        return f.kind == "number" and not f.unit and bool(SERVICE_COUNTER_RX.match(text, f.pos + len(f.raw)))

    suspect = {a for a, b, _ in offers if any(
        a <= f.pos < b and f.kind != "subject" and not is_counter(before, f) and not (
            f.kind == "name" and re.search(r"(?i)\bв формате\s+(?:\w+\s+)?$", before[a:f.pos])) for f in fb.items)}
    if suspect:
        service_spans = [sp for sp in service_spans if sp[0] not in suspect]
        offers = [sp for sp in offers if sp[0] not in suspect]
    if service_spans:
        eligible = [f for f in fb.items if (f.kind == "number" and not f.unit) or f.kind == "name" or (f.kind == "quote" and not f.speech)]
        held = sum(1 for f in eligible if any(a <= f.pos < b for a, b in service_spans))
        if sum(b - a for a, b in service_spans) > 0.4 * len(before) and held > 0.4 * len(fb.items):
            service_spans, tail_spans, offers = [], [], []
    if service_spans:
        missing_counters = Counter(f.value for f in fb.of("number") if is_counter(before, f))
        missing_counters.subtract(f.value for f in fa.of("number") if is_counter(after, f))
        body = []
        for f in fb.items:
            if is_counter(before, f) and missing_counters[f.value] > 0 and any(a <= f.pos < b for a, b in service_spans):
                if re.match(r"ещ[её]\s+один\b", uncertain.get(f.pos, ""), re.I):
                    review(f)
                    reviewed += 1
                else:
                    service.append(finding("lost", "число", f.raw))
                counted.add(f.value)
                missing_counters[f.value] -= 1
            else:
                body.append(f)
        fb.items = body
    omitted, supplied, changed = _dated_stage_markers(before, fb, after, fa, service_spans)
    errors.extend(changed)
    if omitted:
        fb.items = [f for f in fb.items if not (f.unit == "номер" and f.pos in omitted)]
        checks.append(finding("fewer", "нумерация этапов",
                          "Сквозные номера этапов сняты; годы и числа по годам совпадают. Проверьте, не нужны ли исходные номера как ссылки."))
    if supplied:
        fa.items = [f for f in fa.items if not (f.unit == "номер" and f.pos in supplied)]
        checks.append(finding("changed", "нумерация этапов",
                          "Словесные номера дополняют сквозную нумерацию: годы и числа по годам совпадают."))
    service_groups, service_items, svc_exact, svc_spelt = {}, {}, {}, {}

    def name_key(word: str, exact, spelt) -> str:
        key = _norm(word.lower())
        hit = exact.get(key)
        if hit is not None:
            return hit
        bks = _name_keys(key)
        for bk in bks:
            for k in spelt.get(bk, ()):
                if _same_name_case_fleeting(k, key):
                    exact[key] = k
                    return k
        exact[key] = key
        for bk in bks:
            spelt.setdefault(bk, []).append(key)
        return key

    def group_key(kind: str, f: Fact) -> str:
        return name_key(f.value, svc_exact, svc_spelt) if kind == "name" else f.value

    for kind in ("number", "date", "month", "name", "quote"):
        by_value = {}
        for f in fb.of(kind):
            by_value.setdefault(group_key(kind, f), []).append(f)
        service_items[kind] = by_value

    def service_only(kind: str, items: List[Fact]) -> bool:
        allowed = tail_spans if kind in ("date", "month") else service_spans
        return bool(allowed and items and kind in ("number", "date", "month", "name", "quote")) and all(
            not (kind == "number" and f.unit or kind == "quote" and f.speech)
            and any(a <= f.pos < b for a, b in allowed) for f in items)

    def in_service(kind: str, f: Fact) -> bool:
        key = (kind, group_key(kind, f))
        got = service_groups.get(key)
        if got is None:
            got = service_groups[key] = service_only(kind, service_items[kind].get(key[1], []))
        return got

    for _, end, _ in offers:
        tally = SERVICE_TALLY_RX.match(before, end)
        if tally:
            uncertain[tally.start(2 if tally.group(2) else 3)] = tally.group(1)
    # END_BLOCK_SERVICE

    # START_BLOCK_NUMBERS_DIFF
    checks.extend(_term_changes(before, after, fb, fa))

    typed = {f.value for fs in (fb, fa) for f in fs.of("number") if f.unit and f.unit != "номер"}

    def bag(facts: Facts, kind: str) -> Dict[str, List[Fact]]:
        d = {}
        shared_refs = shared.copy() if kind == "number" else {}
        for f in facts.of(kind):
            k = f.value
            if k in typed and is_counter(before if facts is fb else after, f):
                counted.add(k)
                k = "count:" + k
            if f.unit == "номер":
                raw = f.raw.lower()
                head = facts.rank_heads.get(f.pos, "шаг" if raw.startswith("шаг") else "этап")
                if raw.startswith("этап") and f.pos not in facts.rank_heads and shared_refs.get(k):
                    shared_refs[k] -= 1
                    head = "ref"
                k = head + ":" + k
            d.setdefault(k, []).append(f)
        return d

    def unit_of(f: Fact) -> str:
        return "время" if f.unit == "время?" else f.unit

    def units(group):
        return {unit_of(f) for f in group if f.unit}

    def lost_unit(items: List[Fact], other: List[Fact]) -> Optional[Fact]:
        have = units(other)
        return next((f for f in items if have and f.unit
                     and not any(_units_match(unit_of(f), u) for u in have)), None)

    one_rx = r"(?<![а-яё])(?:%s)(?![а-яё])" % "|".join(ONE_FORMS)
    one_b, one_a = (re.search(one_rx, _norm(s.lower())) for s in (before, after))
    money = {"₽", "$", "€", "£", "¥", "JPY", "CNY"}
    scales = {"%", "п.п.", "балл"}
    def frames(fs):
        rows = fs.sentences[:]
        for f in fs.of("number"):
            i, j = f.sent, f.pos - fs.starts[f.sent]
            s = rows[i]
            rows[i] = (s[:j], f.unit, s[j+len(f.raw):]) if isinstance(s,str) else None
        return Counter(r or s for r,s in zip(rows,fs.sentences))

    cover = None
    def bare(fs, group):
        return sorted((fs.sentences[f.sent].strip(), f.pos-fs.starts[f.sent]) for f in group if not f.unit)

    for kind, label in (("number", "число"), ("date", "дата")):
        bb, ba = bag(fb, kind), bag(fa, kind)
        if kind == "number":
            _align_hours(bb, ba)
            _align_hours(ba, bb)
            for k in sorted(typed):
                b, a = bb.get(k, ()), ba.get(k, ())
                ub, ua = {f.unit for f in b}, {f.unit for f in a}
                roles = ub | ua
                currencies = ub & ua & money
                if len(b) != len(a) and currencies:
                    d, group, fs, kept, other = (bb, b, fb, a, fa) if len(b) > len(a) else (ba, a, fa, b, fb)
                    extra = _extra_fees(fs, group, other, kept, currencies)
                    if extra:
                        d[k] = []
                        for f in group:
                            d.setdefault(extra.get(f.pos, k), []).append(f)
                        b, a = bb[k], ba[k]
                if ub == ua or not ub & ua or ("" in roles and bare(fb,b)!=bare(fa,a)):
                    continue
                if k not in counted and len(b)==len(a) and roles <= money:
                    continue
                for d, group, own, other in ((bb,b,ub,ua),(ba,a,ua,ub)):
                    pool = own & money if k in counted else own - {""}
                    new = {u for u in pool if not any(_units_match(u, v) for v in other)}
                    if not new: continue
                    if k not in counted and cover is None:
                        x,y = frames(fb),frames(fa)
                        cover = (not y-x, not x-y)
                    if k in counted or cover[d is ba]:
                        d[k] = []
                        for f in group:
                            d.setdefault(f.unit+":"+k if f.unit in new else k, []).append(f)
        for value, items in bb.items():
            kept = ba.get(value, [])
            missing = len(items) - len(kept)
            if missing <= 0: continue
            if kind == "number" and uncertain:
                possible = [f for f in items if not f.unit and f.pos in uncertain]
                if len(possible) == missing and sorted(f.unit for f in items if f.pos not in uncertain) == sorted(
                        f.unit for f in kept):
                    for f in possible:
                        review(f)
                    continue
            if not kept:
                if value == "1" and one_a:
                    continue
                target = service if in_service(kind, items[0]) else errors
                target.append(finding("lost", label, items[0].raw))
            else:
                gone = lost_unit(items, kept) if kind == "number" else None
                if gone is not None:
                    errors.append(finding("lost", label, gone.raw))
                    continue
                # Count the value, not occurrences of its first scale.
                f = items[0]
                m = NUM_RX.search(f.raw) if f.unit in scales else None
                raw = m[0] if m and _canon_num(m[0]) == value else f.raw
                checks.append(finding("fewer", label, "%s встречается реже (%d → %d)" % (raw, len(items), len(kept))))
        for value, items in ba.items():
            if value not in bb and not (value == "1" and one_b):
                errors.append(finding("added", label, items[0].raw))
        for value, items in bb.items():
            if value not in ba:
                continue
            if kind == "number":
                units_b, units_a = units(items), units(ba[value])
                currencies = money if len(items) == len(ba[value]) > 1 else {"¥", "JPY", "CNY"}
                changed = None
                if (units_b | units_a) & (currencies | scales | {"время"}):
                    changed = _one_change(items, ba[value], lambda f: f.unit)
                if changed and all(unit_of(f) in ("время", "ч") for f in changed):
                    checks.extend(_time_change(before, after, *changed, len(items)==len(ba[value])==1))
                elif changed and (all(f.unit in scales for f in changed) or all(f.unit in currencies for f in changed)):
                    b, a = changed if changed[0].unit in scales else _changed_fee(fb, items, fa, ba[value], changed)
                    if "¥" in (b.unit, a.unit) and _units_match(b.unit, a.unit):
                        checks.append(finding("unit", "валюта", "«%s» → «%s»: по знаку ¥ неясно, иены это или юани" % (b.raw, a.raw)))
                    else:
                        errors.append(finding("unit", "единица", "%s → %s" % (b.raw, a.raw)))
                elif units_b and units_a and not any(_units_match(ub, ua) for ub in units_b for ua in units_a):
                    errors.append(finding("unit", "единица", "%s → %s" % (items[0].raw, ba[value][0].raw)))
                elif units_b and not units_a:
                    checks.append(finding("unit", "единица", "%s → %s без единицы" % (items[0].raw, ba[value][0].raw)))
            was = Counter(f.hedge for f in items if f.hedge)
            now = Counter(f.hedge for f in ba[value] if f.hedge)
            if kind == "number" and "%" in units_b & units_a:
                links = _link_changes(_percent_links(before, items), _percent_links(after, ba[value]))
                for _, old, _, b, a, n in links:
                    checks.append(finding("hedge", "изменение или итог", f"«{b}» → «{a}»"))
                    # Only this matched «до» is accounted for.
                    (was if old == "до" else now)["до"] -= n
            gone = max(0, len(items) - len(ba[value]))
            for h in sorted(set(was - now).difference(_RANGE_BOUNDS)):
                cls = hedge_class(h)
                need, have = (sum(n for k, n in counts.items() if hedge_class(k) == cls) for counts in (was, now))
                if have < need and not (have and need - have <= gone):
                    checks.append(finding("hedge", "оговорка", _hedge_detail(h, items, ba[value])))
            dirs_b = {hedge_direction(f.hedge) for f in items if f.hedge}
            dirs_a = {hedge_direction(f.hedge) for f in ba[value] if f.hedge}
            for d in sorted(x for x in dirs_b if x):
                if d in dirs_a or HEDGE_OPPOSITE[d] not in dirs_a or HEDGE_OPPOSITE[d] in dirs_b:
                    continue
                src = next(f for f in items if hedge_direction(f.hedge) == d)
                dst = next(f for f in ba[value] if hedge_direction(f.hedge) == HEDGE_OPPOSITE[d])
                errors.append(finding("inverted", "оговорка", "«%s %s» → «%s %s»" % (src.hedge, src.raw, dst.hedge, dst.raw)))
    ratios_b = {f.value for f in fb.of("ratio")}
    ratios_a = {f.value for f in fa.of("ratio")}
    seen_r = set()
    for f in fb.of("ratio"):
        if f.value in seen_r:
            continue
        seen_r.add(f.value)
        a_r, b_r = f.value.split(":", 1)
        rev = "%s:%s" % (b_r, a_r)
        if f.value not in ratios_a and rev in ratios_a and rev not in ratios_b:
            errors.append(finding("lost", "число", f.raw))
            target = next(r for r in fa.of("ratio") if r.value == rev)
            errors.append(finding("added", "число", target.raw))
    # END_BLOCK_NUMBERS_DIFF

    # START_BLOCK_MONTHS_DIFF
    def months(facts: Facts, skip_service: bool = False) -> set:
        return {f.value for f in facts.of("month") if not (skip_service and in_service("month", f))} | {
            str(int(f.value[3:])) for f in facts.of("date")
            if re.fullmatch(r"\d\d\.\d\d", f.value) and not (skip_service and in_service("date", f))}
    mb, ma = months(fb), months(fa)
    mb_body = months(fb, skip_service=True)
    for f in fb.of("month"):
        if f.value not in ma:
            if f.value not in mb_body and in_service("month", f):
                service.append(finding("lost", "дата", f.raw))
                continue
            errors.append(finding("lost", "дата", f.raw))
    for f in fa.of("month"):
        if f.value not in mb:
            errors.append(finding("added", "дата", f.raw))
    # END_BLOCK_MONTHS_DIFF

    # START_BLOCK_NAMES_DIFF
    def name_index(text, names, quotes):
        words = re.findall(r"\w+(?:-\w+)*", text) if names or quotes else []
        exact_set, by_key = set(), {}
        for w in words if names else ():
            wn = _norm(w.lower())
            if wn not in exact_set:
                exact_set.add(wn)
                if len(wn) >= 2:
                    for bk in _name_keys(wn):
                        by_key.setdefault(bk, []).append(w)
        return words, exact_set, by_key

    def _has_name_match(val: str, fn: str, exact_set: set, by_key: Dict[str, List[str]]) -> bool:
        if fn in exact_set:
            return True
        for bk in _name_keys(fn):
            if any(name_match(val, w) for w in by_key.get(bk, ())):
                return True
        return False

    def _mark_seen_name(seen_exact: set, seen_by_key: Dict[str, List[str]], fn: str) -> bool:
        if fn in seen_exact:
            return True
        bks = _name_keys(fn)
        for bk in bks:
            for prev in seen_by_key.get(bk, ()):
                if _same_name_case_fleeting(prev, fn):
                    seen_exact.add(fn)
                    return True
        seen_exact.add(fn)
        for bk in bks:
            seen_by_key.setdefault(bk, []).append(fn)
        return False

    people_b = _person_groups(fb, prose_before) if prose_before != prose_after else []
    people_a = _person_groups(fa, prose_after) if prose_before != prose_after else []
    changed_b, changed_a = set(), set()
    change = _changed_person(people_b, people_a)
    if change and not any(in_service("name", f) for f in change[0].parts):
        src, edit = change
        changed_b, changed_a = {f.pos for f in src.parts}, {f.pos for f in edit.parts}
        errors.append(finding("changed", "имя", "«%s» → «%s»" % (src.raw, edit.raw)))
    names_b, names_a = fb.of("name"), fa.of("name")
    source_quotes, edited_quotes = fb.of("quote"), fa.of("quote")
    after_words, after_exact, after_by2 = name_index(after, names_b, source_quotes)
    after_init_ngrams = None
    seen_exact_n, seen_names = set(), {}
    for f in names_b:
        fn = _norm(f.value.lower())
        if _mark_seen_name(seen_exact_n, seen_names, fn):
            continue
        if f.pos in changed_b or _has_name_match(f.value, fn, after_exact, after_by2):
            continue
        if f.value.isupper() and 2 <= len(f.value) <= 4:
            if after_init_ngrams is None:
                init_chars = [w[0].lower() for w in after_words if w]
                after_init_ngrams = {"".join(init_chars[i:i + k]) for k in (2, 3, 4)
                                     for i in range(max(0, len(init_chars) - k + 1))}
            if f.value.lower() in after_init_ngrams:
                continue
        if in_service("name", f):
            service.append(finding("lost", "имя или название", f.raw))
            continue
        errors.append(finding("lost", "имя или название", _name_with_initials(prose_before, f.pos, f.raw) or f.raw))
    before_words, before_exact, before_by2 = name_index(before, names_a, edited_quotes)
    seen_exact_n, seen_names = set(), {}
    for f in names_a:
        fn = _norm(f.value.lower())
        if _mark_seen_name(seen_exact_n, seen_names, fn):
            continue
        if f.pos not in changed_a and not _has_name_match(f.value, fn, before_exact, before_by2):
            checks.append(finding("added", "имя или название", f.raw))
    for kind, label in (("url", "ссылка"), ("email", "почта"), ("phone", "телефон")):
        vb = {f.value for f in fb.of(kind)}
        va = {f.value for f in fa.of(kind)}
        for v in sorted(vb - va):
            errors.append(finding("lost", label, v))
        for v in sorted(va - vb):
            errors.append(finding("added", label, v))
    # END_BLOCK_NAMES_DIFF

    # START_BLOCK_QUOTES_DIFF
    words = lambda s: re.findall(r"[\w\u0301]+(?:-[\w\u0301]+)*", s)
    _qkey = lambda w: _norm(w.replace("\u0301", "").lower())[:3]

    def _stress_pos(w: str) -> List[int]:
        out, seen_acutes = [], 0
        for idx_c, ch in enumerate(_norm(w.lower())):
            if ch == "\u0301":
                out.append(idx_c - seen_acutes)
                seen_acutes += 1
        return out

    def _same_qword(x: str, y: str, exact: bool = False) -> bool:
        if "\u0301" in x and "\u0301" in y and _stress_pos(x) != _stress_pos(y):
            return False
        xp, yp = x.replace("\u0301", ""), y.replace("\u0301", "")
        return (_norm(xp.lower()) == _norm(yp.lower())) if exact else stem_match(xp, yp)

    def _index_word_seq(seq):
        idx_map = {}
        for pos_i, w_i in enumerate(seq):
            idx_map.setdefault(_qkey(w_i), []).append(pos_i)
        return idx_map

    def _anchor(needle, index):
        offset, hits = 0, index.get(_qkey(needle[0]), ())
        for j in range(1, len(needle)):
            if not hits:
                break
            other = index.get(_qkey(needle[j]), ())
            if len(other) < len(hits):
                offset, hits = j, other
        return offset, hits

    def contains_indexed(seq, seq_idx, needle, exact=False):
        n = len(needle)
        if not n or len(seq) < n:
            return False
        limit = len(seq) - n
        k, hits = _anchor(needle, seq_idx)
        return any(0 <= i - k <= limit and all(_same_qword(seq[i - k + j], needle[j], exact) for j in range(n)) for i in hits)

    long_speech = any(f.speech and len(f.raw) > 80 for f in source_quotes)
    both_stressed = "\u0301" in before_st and "\u0301" in after_st
    if both_stressed or long_speech:
        def _mask_quote_st(s: str) -> str:
            p = _mask_code_fences(s)
            return _mask_spans(p, [(m.start(), m.end()) for m in HTML_ANY_TAG_RX.finditer(p)]) if "<" in p else p
        st_b_map = {}
        if both_stressed:
            for _, q_st, _ in _quotes(_mask_quote_st(before_st)):
                st_b_map.setdefault(CYR_STRESS_RX.sub("", q_st).lower(), []).append(q_st)
        target = _mask_quote_st(after_st if both_stressed else after)
        quotes_a = [words(q) for _, q, _ in _quotes(target, matching=long_speech)]
        after_q_words = words(after_st) if both_stressed else after_words
    else:
        st_b_map, quotes_a, after_q_words = {}, [words(f.raw) for f in edited_quotes], after_words
    quotes_a_exact = set() if both_stressed else {tuple(_norm(x.lower()) for x in q) for q in quotes_a}
    quotes_a_idx = {}
    for qi, q in enumerate(quotes_a):
        for pi, qw in enumerate(q):
            quotes_a_idx.setdefault(_qkey(qw), []).append((qi, pi))
    after_q_idx = _index_word_seq(after_q_words if source_quotes else ())
    before_q_idx = _index_word_seq(before_words if edited_quotes else ())

    def in_quotes_a(needle: List[str], exact: bool) -> bool:
        n = len(needle)
        k, hits = _anchor(needle, quotes_a_idx)
        return any(0 <= pi - k <= len(quotes_a[qi]) - n and
                   all(_same_qword(quotes_a[qi][pi - k + j], needle[j], exact) for j in range(n)) for qi, pi in hits)

    def _excerpts(src: str, dst: str) -> Tuple[str, str]:
        x, y = _fold_spaces(src).split(" "), _fold_spaces(dst).split(" ")
        left = right = 0
        n = min(len(x), len(y))
        while left < n and x[left] == y[left]:
            left += 1
        while right < n - left and x[-1 - right] == y[-1 - right]:
            right += 1
        left, right = max(0, left - 2), max(0, right - 2)
        start = sum(len(w) + 1 for w in x[:left])
        tail = sum(len(w) + 1 for w in x[len(x) - right:])

        def clip(text):
            return ("… " if left else "") + text[start:len(text) - tail] + (" …" if right else "")
        return clip(src), clip(dst)

    speech_b, speech_a = {}, {}
    added_excerpt = None
    seen, st_b_idx = set(), {}
    for f in source_quotes:
        k_q = CYR_STRESS_RX.sub("", f.value)
        if k_q in st_b_map:
            occ_i = st_b_idx.get(k_q, 0)
            st_b_idx[k_q] = occ_i + 1
            raw_q = st_b_map[k_q][occ_i] if occ_i < len(st_b_map[k_q]) else f.raw
        else:
            raw_q = f.raw
        w = words(raw_q)
        key = tuple(_norm(x.lower()) for x in w)
        plain = tuple(_norm(x.lower()) for x in words(f.raw)) if both_stressed else key
        unique = plain not in speech_b
        speech_b[plain] = None
        skey = (key, f.speech)
        if not w or skey in seen:
            continue
        seen.add(skey)
        if key in quotes_a_exact or in_quotes_a(w, f.speech):
            if unique and f.speech:
                speech_b[plain] = f.raw
            continue
        if contains_indexed(after_q_words, after_q_idx, w, f.speech):
            checks.append(finding("unquoted", "цитата", "«%s» без кавычек" % raw_q))
        elif not f.speech and in_service("quote", f):
            service.append(finding("lost", "цитата", raw_q))
        else:
            if (f.speech and len(raw_q) > (80 if before[f.pos] == '"' else 500)
                    and len(source_quotes) == len(edited_quotes) == 1 and edited_quotes[0].speech):
                raw_q, added_excerpt = _excerpts(raw_q, edited_quotes[0].raw)
            (errors if f.speech else checks).append(finding("lost", "цитата", "«%s»" % raw_q))
    seen = set()
    for f in edited_quotes:
        w = words(f.raw)
        key = tuple(_norm(x.lower()) for x in w)
        if speech_b.get(key):
            speech_a[key] = f.raw if f.speech and key not in speech_a else None
        if not w or key in seen:
            continue
        seen.add(key)
        probe = before_words, before_q_idx, w
        if not contains_indexed(*probe, f.speech):
            kind = "changed" if f.speech and contains_indexed(*probe) else "added"
            checks.append(finding(kind, "цитата", "«%s»" % (added_excerpt or f.raw)))

    def punctuation(s: str) -> List[str]:
        return re.findall(r"[\w\u0301\x60]+(?:-[\w\u0301\x60]+)*|([,.;:!?…—–()\[\]-])", _quote_scan(s))

    for key, dst in speech_a.items():
        src = speech_b[key]
        if dst and src != dst and punctuation(src) != punctuation(dst):
            checks.append(finding("punctuation", "цитата", "изменилась пунктуация в прямой речи: «%s» → «%s»" % (src, dst)))
    # END_BLOCK_QUOTES_DIFF

    # START_BLOCK_CODE_DIFF
    code_a = {f.value for f in fa.of("code")}
    flat_a = " ".join(after.split())
    for f in fb.of("code"):
        if f.value in code_a:
            continue
        if f.value in flat_a:
            checks.append(finding("unquoted", "код", "%s без оформления кода" % f.raw[:80]))
        else:
            errors.append(finding("lost", "код", f.raw[:80]))
    code_b = {f.value for f in fb.of("code")}
    flat_b = " ".join(before.split())
    for f in fa.of("code"):
        if f.value not in code_b and f.value not in flat_b:
            checks.append(finding("added", "код", f.raw[:80]))
    blocks_a = {f.value for f in fa.of("code_block")}
    for f in fb.of("code_block"):
        if f.value not in blocks_a and f.value not in flat_a:
            checks.append(finding("lost", "блок кода", f.raw[:80]))
    # END_BLOCK_CODE_DIFF

    # START_BLOCK_NEGATIONS_DIFF
    after_norm = _norm(prose_after.lower())
    before_norm = _norm(prose_before.lower())
    neg_b, neg_a = fb.of("negation"), fa.of("negation")
    if neg_b or neg_a:
        idx_a, idx_b = _TextIndex(after_norm), _TextIndex(before_norm)
    gone_cache, can_more_opt, polar_li_ok = {}, None, {}
    for f in neg_b:
        if f.hedge in ("нет", "нельзя"):
            gone = gone_cache.get(f.hedge)
            if gone is None:
                gone = not re.search(r"(?<![а-яё])%s(?![а-яё])" % f.hedge, after_norm)
                gone_cache[f.hedge] = gone
            if gone and f.hedge == "нельзя":
                if can_more_opt is None:
                    can = r"(?<![а-яё])можно(?![а-яё])"
                    can_more_opt = len(re.findall(can, after_norm)) > len(re.findall(can, before_norm))
                if can_more_opt:
                    item = finding("inverted", "отрицание", "«нельзя» пропало, а «можно» появилось")
                    (errors if len(neg_a) < len(neg_b) else checks).append(item)
                    continue
            if gone and len(neg_a) < len(neg_b):
                checks.append(finding("negation", "отрицание", "«%s» не найдено" % f.raw))
            continue
        word = f.value
        if word in ("только", "менее", "более", "свыше", "раньше", "позже", "позднее", "просто", "всегда", "совсем"):
            continue
        negated = idx_a.negated_word(word)
        if negated:
            continue
        hits = idx_a.occurrences(word)
        only_negated_in_source = idx_b.all_negated(word)
        if hits:
            if only_negated_in_source and idx_a.none_negated(word):
                if f.unit == "polar_li":
                    ok_li = polar_li_ok.get(word)
                    if ok_li is None:
                        ok_li = idx_a.all_questions(hits)
                        polar_li_ok[word] = ok_li
                    if ok_li:
                        continue
                item = finding("inverted", "отрицание", "«%s» в правке стоит без отрицания" % f.raw)
                (checks if f.unit == "contrast" or idx_a.all_instead(word) else errors).append(item)
        else:
            if idx_a.ne_prefix_count(word) <= idx_b.ne_prefix_count(word):
                checks.append(finding("negation", "отрицание", "«%s» не найдено, проверь, что смысл сохранён" % f.raw))
    seen = set()
    for f in neg_a:
        word = f.value
        if f.hedge not in ("не", "ни") or word in seen or word in (
                "только", "менее", "более", "свыше", "раньше", "позже", "позднее", "просто", "всегда", "совсем"):
            continue
        seen.add(word)
        src_hits = idx_b.occurrences(word)
        if src_hits and idx_b.none_negated(word) and idx_a.all_negated(word):
            if f.unit == "polar_li" and idx_b.all_questions(src_hits):
                continue
            checks.append(finding("inverted", "отрицание", "«%s» в правке стоит с отрицанием" % f.raw))
    # END_BLOCK_NEGATIONS_DIFF

    # START_BLOCK_MODALITY_DIFF
    modal_before = _mask_spans(prose_before, sorted((a, lead) for a, _, lead in offers))
    prose_before_norm = _fold_spaces(before_norm if modal_before == before else _norm(modal_before.lower()))
    prose_after_norm = _fold_spaces(after_norm)
    local, used_b, used_a = _local_checks(modal_before, prose_after, fb, fa)
    checks.extend(local)
    for label, rx in MODALITY:
        pat = r"(?<![а-яё])(?:%s)(?![а-яё])" % rx
        cues_b, cues_a = re.findall(pat, prose_before_norm), re.findall(pat, prose_after_norm)
        nb, na = len(cues_b), len(cues_a)
        if nb == na or nb - used_b[label] == na - used_a[label]:
            continue
        if label == "только" and (
                nb - used_b[label] - _additive_pairs(prose_before_norm, prose_after_norm)
                == na - used_a[label] - _additive_pairs(prose_after_norm, prose_before_norm)):
            continue
        if label == "если" and nb == 1 and not na:
            condition = re.search(pat + r"[^,;.!?\n]{1,160}", _fold_spaces(modal_before), re.I)
            if condition:
                raw = modal_before[condition.start():condition.end()].strip()
                checks.append(finding("modality", "условие", "не найдено «%s»" % raw))
                continue
        if label in ("может", "только") and len(set(cues_b + cues_a)) == 1:
            label = (cues_b or cues_a)[0]
        if nb > na:
            checks.append(finding("modality", "уверенность и охват", "«%s» встречается реже (%d → %d): не стало ли утверждение сильнее?" % (label, nb, na)))
        elif na > nb == 0:
            checks.append(finding("modality", "уверенность и охват", "появилось «%s», которого не было" % label))
    pat = r"(?<![а-яё])(?:%s)(?![а-яё])" % INTENSIFIERS
    nb, na = len(re.findall(pat, prose_before_norm)), len(re.findall(pat, prose_after_norm))
    if na > nb:
        checks.append(finding("modality", "уверенность и охват", "слов вроде «самый», «главный», «лучший» стало больше (%d → %d): не усилено ли утверждение?" % (nb, na)))
    # END_BLOCK_MODALITY_DIFF

    # START_BLOCK_MARKUP_DIFF
    emphasis = {"b", "strong", "i", "em", "mark", "u"}
    tags_b = Counter(t.lower() for t in HTML_TAG_RX.findall(prose_before))
    if sum(tags_b.values()) >= 2:
        tags_a = Counter(t.lower() for t in HTML_TAG_RX.findall(prose_after))
        for tag in sorted(tags_b):
            nb, na = tags_b[tag], tags_a[tag]
            if na < nb:
                (checks if tag in emphasis else errors).append(
                    finding("lost", "разметка", "<%s> %d → %d" % (tag, nb, na)))
        for tag in sorted(set(tags_a) - set(tags_b)):
            checks.append(finding("added", "разметка", "появился тег <%s>" % tag))
    # END_BLOCK_MARKUP_DIFF

    # START_BLOCK_BINDINGS
    pairs, pairs_by_unit, owner_groups_b, unowned_b = {}, {}, {}, {}
    _WS_MERGE_RX = re.compile(r"[ \t\u00a0]+")
    _TOK_RX = re.compile(r"[\w-]+")
    _GAP_DOT_RX = re.compile(r"[\s.]*")
    _GAP_WS_RX = re.compile(r"\s+")
    _COORD_VERB_RX = re.compile(r"\s*(?:[—–:]|[а-яё]+л[аио]?(?![а-яё]))")

    def _is_comparison_delta(facts: Facts, n: Fact) -> bool:
        if not facts.starts or n.sent >= len(facts.sentences):
            return False
        sent, rel = facts.sentences[n.sent], n.pos - facts.starts[n.sent]
        left = _norm(sent[max(0, rel - 80):rel])
        if not COMP_DELTA_BEFORE_NA_RX.search(left):
            return False
        end = rel + len(n.raw)
        return bool(COMP_DELTA_AFTER_RX.match(_norm(sent[end:end + 64])) or COMP_DELTA_BEFORE_REV_RX.search(left))

    def after_source(f: Fact) -> bool:
        if f.sent >= len(fb.starts):
            return False
        sent, end = fb.sentences[f.sent], f.pos - fb.starts[f.sent]
        gap = end
        while gap > 0 and sent[gap - 1].isspace():
            gap -= 1
        start = gap
        while start > 0 and (sent[start - 1].isalnum() or sent[start - 1] == "-"):
            start -= 1
        return gap < end and sent[start:gap].lower() in SOURCE_PREPOSITIONS

    def _after_comp_target_b(f: Fact) -> bool:
        if f.sent >= len(fb.starts):
            return False
        sent, rel = fb.sentences[f.sent], f.pos - fb.starts[f.sent]
        return bool(COMP_TARGET_LEFT_RX.search(_norm(sent[max(0, rel - 96):rel].lower())))

    people, spelt_exact, spelt = [], {}, {}

    def stem_key(word: str) -> str:
        return name_key(word, spelt_exact, spelt)

    number_at = {}

    def numbers_at(facts: Facts, sent: int) -> List[int]:
        by_sent = number_at.get(id(facts))
        if by_sent is None:
            by_sent = number_at[id(facts)] = {}
            for m in facts.of("number"):
                by_sent.setdefault(m.sent, []).append(m.pos - facts.starts[m.sent])
        return by_sent.get(sent, [])

    def _coord_sender_b(f: Fact) -> bool:
        if not (people and people[-1][0] == f.sent and people[-1][4]):
            return False
        if re.fullmatch(r"\s+и\s+", before[people[-1][2]:f.pos], re.I) is None:
            return False
        s0, sent = fb.starts[f.sent], fb.sentences[f.sent]
        ca, cb = clause_span(sent, f.pos - s0)
        s_nums, prev_rel, end_rel = numbers_at(fb, f.sent), people[-1][3] - s0, f.pos + len(f.raw) - s0
        while end_rel < cb:
            nxt_cap = re.match(r"[\s.]+([A-ZА-ЯЁ][\w-]*)", sent[end_rel:cb])
            if not nxt_cap:
                break
            end_rel += nxt_cap.end()
        if any(ca <= p < prev_rel for p in s_nums) and any(end_rel <= p < cb for p in s_nums):
            return False
        return _COORD_VERB_RX.match(_norm(sent[end_rel:min(cb, end_rel + 32)])) is None

    nums_b = fb.of("number")
    non_delta_b = [n for n in nums_b if not _is_comparison_delta(fb, n)]
    units_by_value = {}
    for n in non_delta_b:
        unit = unit_of(n)
        if unit:
            units_by_value.setdefault(n.value, set()).add(unit)
    mixed_units = {v for v, units in units_by_value.items() if len(units) > 1}
    if mixed_units:
        typed_sents = {n.sent for n in non_delta_b if n.unit and n.value in mixed_units}
        edit_names = {_norm(f.value.lower()) for f in fa.of("name")}
        names_b.extend(f for f in fb.of("subject") if f.sent in typed_sents and f.raw.isupper()
                       and _norm(f.value.lower()) in edit_names)
    for f in sorted(names_b, key=lambda x: x.pos):
        key = stem_key(f.value)
        if people and people[-1][0] == f.sent and people[-1][2] < f.pos and _WS_MERGE_RX.fullmatch(before[people[-1][2]:f.pos]):
            people[-1][1].add(key)
        else:
            people.append([f.sent, {key}, 0, f.pos, after_source(f) or _coord_sender_b(f) or _after_comp_target_b(f)])
        people[-1][2] = f.pos + len(f.raw)
    persons_map, key_to_pids, next_pid = {}, {}, 0
    for p in people:
        if len(p[1]) > 1:
            cands = set()
            for k in p[1]:
                cands.update(key_to_pids.get(k, ()))
            same_ids = [pid for pid in cands if persons_map[pid] <= p[1] or p[1] <= persons_map[pid]]
            merged = set(p[1])
            for pid in same_ids:
                g = persons_map.pop(pid)
                merged.update(g)
                for k in g:
                    key_to_pids[k].discard(pid)
            persons_map[next_pid] = merged
            for k in merged:
                key_to_pids.setdefault(k, set()).add(next_pid)
            next_pid += 1
    unclear = {k for k, pids in key_to_pids.items() if len(pids) > 1}
    for p in people:
        if len(p[1]) > 1:
            cand_ids = key_to_pids.get(next(iter(p[1])))
            have_ids = [pid for pid in cand_ids if p[1] <= persons_map[pid]] if cand_ids else []
        else:
            have_ids = list(key_to_pids.get(next(iter(p[1])), ()))
        p[1] = persons_map[have_ids[0]] - unclear if len(have_ids) == 1 else (set() if have_ids else set(p[1]))
    people = [p for p in people if p[1]]
    groups_by_key = {}
    for p in people:
        p[1] = groups_by_key.setdefault(frozenset(p[1]), p[1])
    groups = list(groups_by_key.values())

    people_by_sent, pstarts_by_sent, pnext_by_sent = {}, {}, {}
    for p in people:
        people_by_sent.setdefault(p[0], []).append(p)
        pstarts_by_sent.setdefault(p[0], []).append(p[3])
    for s_id, plist in people_by_sent.items():
        nxt_arr = [len(plist)] * len(plist)
        for k_p in range(len(plist) - 2, -1, -1):
            nxt_arr[k_p] = nxt_arr[k_p + 1] if (plist[k_p][1] == plist[k_p + 1][1] and plist[k_p][4] == plist[k_p + 1][4]) else k_p + 1
        pnext_by_sent[s_id] = nxt_arr

    def owners_in(sent: int, lo: int, hi: int, receivers_only: bool = False, limit: int = 0) -> List[set]:
        owners, plist = [], people_by_sent.get(sent)
        if not plist:
            return owners
        pstarts, pnext = pstarts_by_sent[sent], pnext_by_sent[sent]
        idx_p = bisect.bisect_left(pstarts, lo)
        while idx_p < len(plist) and pstarts[idx_p] < hi:
            p = plist[idx_p]
            if not (receivers_only and p[4]) and p[1] not in owners:
                owners.append(p[1])
                if limit and len(owners) >= limit:
                    break
            idx_p = pnext[idx_p]
        return owners

    sent_owners_b, clauses_b, cspans_b_cache = {}, {}, {}
    if people_by_sent:
        for n in non_delta_b:
            if n.sent not in sent_owners_b:
                sent_owners_b[n.sent] = owners_in(n.sent, 0, 1 << 62, False, 2)
            owners = sent_owners_b[n.sent]
            if len(owners) > 1 and fb.starts:
                s0 = fb.starts[n.sent]
                if n.sent not in clauses_b:
                    who_b = lambda a, b: owners_in(n.sent, s0 + a, s0 + b, True, 2)
                    spans_b = list_clauses(fb.sentences[n.sent], numbers_at(fb, n.sent), who_b)
                    clauses_b[n.sent] = spans_b if is_list(fb.sentences[n.sent], numbers_at(fb, n.sent), who_b, spans_b) else None
                if clauses_b[n.sent]:
                    a, b = clause_span(fb.sentences[n.sent], n.pos - s0, clauses_b[n.sent])
                    owners = owners_in(n.sent, s0 + a, s0 + b, True, 2)
                else:
                    receivers = owners_in(n.sent, 0, 1 << 62, True, 2)
                    if len(receivers) == 1:
                        owners = receivers
            elif len(owners) == 1 and fb.starts:
                s0, sent_b = fb.starts[n.sent], fb.sentences[n.sent]
                cached_cs = cspans_b_cache.get(n.sent)
                if cached_cs is None:
                    cspans, other_ok = clause_spans(sent_b), False
                    if len(cspans) > 1:
                        s_nums = sorted(numbers_at(fb, n.sent))
                        other_with_owner = [(oa, ob) for oa, ob in cspans if owners_in(n.sent, s0 + oa, s0 + ob, False, 1)]
                        other_ok = bool(other_with_owner) and all(
                            (bisect.bisect_left(s_nums, ob) > bisect.bisect_left(s_nums, oa))
                            or re.match(r"^(?:а|но|однако|зато|тогда\s+как|при\s+этом)(?![а-яё])", _norm(sent_b[oa:ob].lstrip().lower()))
                            or (oa >= 2 and sent_b[oa - 2] == ";")
                            for oa, ob in other_with_owner)
                    cached_cs = cspans_b_cache[n.sent] = (cspans, other_ok)
                cspans, other_ok = cached_cs
                if len(cspans) > 1 and other_ok:
                    ca, cb = clause_span(sent_b, n.pos - s0, cspans)
                    if not owners_in(n.sent, s0 + ca, s0 + cb, False, 1):
                        owners = []
            unit = unit_of(n)
            if len(owners) == 1:
                pairs.setdefault(n.value, set()).update(owners[0])
                if unit and n.value in mixed_units:
                    pairs_by_unit.setdefault(n.value, {}).setdefault(unit, set()).update(owners[0])
                owner_groups_b.setdefault(n.value, {}).setdefault(frozenset(owners[0]), set()).add(unit)
            else:
                unowned_b.setdefault(n.value, Counter())[unit] += 1
    typed_values = {v for v, groups_by_unit in pairs_by_unit.items()
                    if len(groups_by_unit) > 1
                    and any(owners != next(iter(groups_by_unit.values())) for owners in groups_by_unit.values())}
    all_owners = set().union(*pairs.values()) if pairs else set()
    owners_by2, mixed_owners_by2, unclear_by2, key_to_gidxs = {}, {}, {}, {}
    for o in all_owners:
        for bk in _name_keys(o):
            owners_by2.setdefault(bk, []).append(o)
    mixed_units.intersection_update(pairs, unowned_b)
    if mixed_units:
        for o in set().union(*groups):
            for bk in _name_keys(o):
                mixed_owners_by2.setdefault(bk, []).append(o)
    for k in unclear:
        for bk in _name_keys(k):
            unclear_by2.setdefault(bk, []).append(k)
    for gidx, g in enumerate(groups):
        for k in g:
            key_to_gidxs.setdefault(k, []).append(gidx)
    someone = "?"

    def _match_owner_set(word: str, by2: Dict[str, List[str]]) -> set:
        if not by2:
            return set()
        return {cand for bk in _name_keys(_norm(word.lower())) for cand in by2.get(bk, ()) if _same_name_case_fleeting(cand, word)}

    def _scan_sent_tokens(sent: str, owners_by2):
        found = [(m.start(), m.end(), m.group()) for m in _TOK_RX.finditer(sent)]
        n_tok = len(found)
        if not n_tok or (not owners_by2 and not unclear_by2):
            return [], [], []
        sent_low = _norm(sent.lower())
        src_starts, comp_flags = [-1] * n_tok, [False] * n_tok
        sender, sender_src, prev_sender, prev_src, ct = False, -1, False, -1, False
        for i, (s_i, e_i, tok_i) in enumerate(found):
            gap_prev = sent[found[i - 1][1]:s_i] if i > 0 else ""
            is_up = tok_i[:1].isupper()
            ct = bool(is_up and (COMP_TARGET_LEFT_RX.search(sent_low[max(0, s_i - 96):s_i]) or (ct and _GAP_DOT_RX.fullmatch(gap_prev))))
            comp_flags[i] = ct
            if i > 0 and found[i - 1][2].lower() in SOURCE_PREPOSITIONS and is_up:
                sender, sender_src = True, found[i - 1][0]
            elif sender and is_up and _GAP_DOT_RX.fullmatch(gap_prev):
                sender = True
            elif (prev_sender and i >= 2 and found[i - 1][2].lower() == "и" and is_up
                  and _GAP_WS_RX.fullmatch(sent[found[i - 2][1]:found[i - 1][0]]) and _GAP_WS_RX.fullmatch(gap_prev)):
                k_end, j_k = e_i, i + 1
                while j_k < n_tok and found[j_k][2][:1].isupper() and _GAP_DOT_RX.fullmatch(sent[k_end:found[j_k][0]]):
                    k_end = found[j_k][1]
                    j_k += 1
                sender = _COORD_VERB_RX.match(sent_low[k_end:k_end + 32]) is None
                sender_src = prev_src if sender else -1
            else:
                sender, sender_src = False, -1
            if sender:
                src_starts[i], prev_sender, prev_src = sender_src, True, sender_src
            elif prev_sender and tok_i.lower() == "и" and i > 0 and _GAP_WS_RX.fullmatch(gap_prev):
                prev_sender = True
            else:
                prev_sender, prev_src = False, -1
        hits = [_match_owner_set(tok_i, owners_by2) for _, _, tok_i in found]
        uncs = [bool(not hits[i] and unclear_by2 and _match_owner_set(found[i][2], unclear_by2)) for i in range(n_tok)]
        active, active_starts = [], []
        for i in range(n_tok):
            if not hits[i] and not uncs[i]:
                continue
            s_i, e_i, _ = found[i]
            gidxs = tuple(sorted({gidx for o in hits[i] for gidx in key_to_gidxs.get(o, ())}))
            sup_all, sup_recv = [], []
            if uncs[i]:
                for step in (-1, 1):
                    j = i + step
                    while 0 <= j < n_tok and comp_flags[j]:
                        j += step
                    if 0 <= j < n_tok and hits[j] and _GAP_DOT_RX.fullmatch(sent[e_i:found[j][0]] if j > i else sent[found[j][1]:s_i]):
                        sup_all.append((found[j][0], found[j][1]))
                    j = i + step
                    while 0 <= j < n_tok and (comp_flags[j] or src_starts[j] >= 0):
                        j += step
                    if 0 <= j < n_tok and hits[j] and _GAP_DOT_RX.fullmatch(sent[e_i:found[j][0]] if j > i else sent[found[j][1]:s_i]):
                        sup_recv.append((found[j][0], found[j][1]))
            active.append((s_i, e_i, hits[i], uncs[i], src_starts[i], comp_flags[i], gidxs, sup_all, sup_recv))
            active_starts.append(s_i)
        m_act = len(active)
        next_diff = [m_act] * m_act
        for k_a in range(m_act - 2, -1, -1):
            cur, nxt = active[k_a], active[k_a + 1]
            next_diff[k_a] = next_diff[k_a + 1] if (cur[4] < 0 and not cur[5] and nxt[4] < 0 and not nxt[5] and cur[6] == nxt[6]) else k_a + 1
        return active, active_starts, next_diff

    def _query_named(scan, a: int, b: int, receivers_only: bool = False) -> set:
        active, active_starts, _ = scan
        if not active:
            return set()
        owners, idx_a = set(), bisect.bisect_left(active_starts, a)
        while idx_a < len(active) and active[idx_a][0] < b:
            s_i, e_i, hit_i, is_unc, src_s, comp_f, _, sup_all, sup_recv = active[idx_a]
            idx_a += 1
            if e_i > b or comp_f or (receivers_only and src_s >= a):
                continue
            if hit_i:
                owners.update(hit_i)
            elif is_unc and not any(a <= ja and jb <= b for ja, jb in (sup_recv if receivers_only else sup_all)):
                owners.add(someone)
        return owners

    def _query_who(scan, a: int, b: int) -> List[set]:
        active, active_starts, next_diff = scan
        if not active:
            return []
        found_g, idx_a = [], bisect.bisect_left(active_starts, a)
        while idx_a < len(active) and active[idx_a][0] < b:
            s_i, e_i, _, _, src_s, comp_f, gidxs, _, _ = active[idx_a]
            if e_i <= b and not comp_f and not (src_s >= a) and gidxs:
                for gidx in gidxs:
                    if gidx not in found_g:
                        found_g.append(gidx)
                        if len(found_g) >= 2:
                            return [groups[found_g[0]], groups[found_g[1]]]
            idx_a = next_diff[idx_a] if (src_s < 0 and not comp_f) else idx_a + 1
        return [groups[gidx] for gidx in found_g]

    seen_near = {}

    def near(facts, n) -> set:
        mixed = bool(n.unit and n.value in mixed_units)
        key = (id(facts), n.sent, mixed)
        if key not in seen_near:
            sent = facts.sentences[n.sent] if n.sent < len(facts.sentences) else ""
            scan = _scan_sent_tokens(sent, mixed_owners_by2 if mixed and mixed_owners_by2 else owners_by2)
            here, clauses = _query_named(scan, 0, len(sent), False), None
            if facts.starts and len({gidx for o in here for gidx in key_to_gidxs.get(o, ())}) > 1:
                who_s = lambda a, b: _query_who(scan, a, b)
                spans = list_clauses(sent, numbers_at(facts, n.sent), who_s)
                if is_list(sent, numbers_at(facts, n.sent), who_s, spans):
                    clauses = ([a for a, _ in spans], [(a, b, _query_named(scan, a, b, True)) for a, b in spans])
            seen_near[key] = (here, clauses)
        here, clauses = seen_near[key]
        if clauses:
            offset = n.pos - facts.starts[n.sent]
            c_starts, c_list = clauses
            ci = bisect.bisect_right(c_starts, offset) - 1
            if ci >= 0 and c_list[ci][0] <= offset < c_list[ci][1]:
                return c_list[ci][2] or here
        return here

    swapped_after_pos = set()
    if len(all_owners) >= 2 or mixed_owners_by2:
        near_b, near_unit_b = {}, {}
        for n in nums_b:
            here = near(fb, n)
            near_b.setdefault(n.value, set()).update(here)
            unit = unit_of(n)
            if unit and n.value in typed_values:
                near_unit_b.setdefault((n.value, unit), set()).update(here)
        for buckets in (near_b, near_unit_b):
            for nb in buckets.values():
                extra = {gk for k in nb for gidx in key_to_gidxs.get(k, ()) for gk in groups[gidx]}
                nb.update(extra)
        candidates, seen_owners_a, unowned_a = [], {}, Counter()
        for n in fa.of("number"):
            want = pairs.get(n.value)
            if not want or _is_comparison_delta(fa, n):
                continue
            unit = unit_of(n)
            key = (n.value, unit)
            here = near(fa, n)
            if not here:
                unowned_a[key] += 1
                continue
            nearby = near_b[n.value]
            if unit and n.value in typed_values:
                want = pairs_by_unit[n.value].get(unit)
                if not want:
                    continue
                nearby = near_unit_b[key]
            matched = here & want
            if n.value in unowned_b and matched:
                seen_owners_a.setdefault(key, set()).update(matched)
            if not matched and someone not in here and here - nearby:
                candidates.append((n, here, want))
        kept = {v for v in pairs.keys() & unowned_b.keys()
                if all(not og.isdisjoint(seen_owners_a.get((v, unit), ()))
                       for og, units in owner_groups_b[v].items() for unit in units)}
        for n, here, want in candidates:
            unit = unit_of(n)
            if n.value in kept and unowned_b[n.value][unit] > unowned_a[(n.value, unit)]:
                unowned_b[n.value][unit] -= 1
                continue
            swapped_after_pos.add(n.pos)
            errors.append(finding("swap", "привязка", "%s в исходнике относится к «%s», в правке стоит рядом с «%s»" % (
                               n.raw, "/".join(sorted(want)), "/".join(sorted(here)))))
    errors.extend(_item_swap_errors(fb, fa, before, after, swapped_after_pos))
    if prose_before != prose_after:
        checks.extend(_binding_checks(fb, fa, prose_before, prose_after, people_b, people_a))
    # END_BLOCK_BINDINGS

    counts: Dict[str, int] = {}
    for k in ("number", "date", "name", "url", "phone", "quote", "negation"):
        items = fb.of(k)
        counts[k] = len(items) + ((len(omitted) + paired_years + reviewed) if k == "number" else 0)
        if k in ("number", "date", "name", "quote"):
            for key, group in service_items[k].items():
                if in_service(k, group[0]):
                    counts[k] -= len(group)
    return {"errors": _dedupe(errors), "checks": _dedupe(checks),
            "service": _dedupe(service), "counts": counts}


def _dedupe(items: List[Dict]) -> List[Dict]:
    seen, out = set(), []
    for it in items:
        key = (it["kind"], it["what"], it["detail"])
        if key not in seen:
            seen.add(key)
            out.append(it)
    return out
