

# START_CONTRACT: extract
# PURPOSE: Extract checkable facts.
# INPUTS: text (str); edited (bool) ignores emphasis between hedge and number.
# OUTPUTS: Facts with numbers (value, unit, hedge), dates, times («время?» without
# day part), urls, emails, names, quotes, negations; pos/raw locate source spans.
# SIDE_EFFECTS: none.
# END_CONTRACT: extract
def extract(text: str, edited: bool = False, stripped: bool = False) -> Facts:
    if not stripped:
        text = _strip_tracking(text)
    facts = Facts()
    facts.calendar_years = {}  # digit offset -> (start, year)
    sents = split_sentences(text)
    facts.sentences = [t for _, t in sents]
    facts.starts = [s for s, _ in sents]
    all_fences = _code_fence_spans(text)
    code_fence_ranges = [(a, b) for a, b, _, _, is_code in all_fences if is_code]
    prose_text = _mask_spans(text, code_fence_ranges)
    prior_taken: List[Tuple[int, int]] = []
    prior_starts: List[int] = []
    pass_taken: List[Tuple[int, int]] = []

    def flush_taken() -> None:
        nonlocal prior_taken, prior_starts
        if not pass_taken:
            return
        merged: List[Tuple[int, int]] = []
        for s, e in sorted(prior_taken + pass_taken):
            if merged and s <= merged[-1][1]:
                if e > merged[-1][1]:
                    merged[-1] = (merged[-1][0], e)
            else:
                merged.append((s, e))
        prior_taken = merged
        prior_starts = [s for s, _ in merged]
        pass_taken.clear()

    def take(a: int, b: int) -> None:
        if a < b:
            pass_taken.append((a, b))

    def sent_of(pos: int) -> int:
        return max(0, bisect.bisect_right(facts.starts, pos) - 1)

    def free(a: int, b: int) -> bool:
        if prior_taken:
            i = bisect.bisect_right(prior_starts, a) - 1
            if i >= 0 and prior_taken[i][1] > a:
                return False
            if i + 1 < len(prior_taken) and prior_taken[i + 1][0] < b:
                return False
        for k in range(len(pass_taken) - 1, -1, -1):
            ps, pe = pass_taken[k]
            if pe <= a:
                break
            if b > ps and a < pe:
                return False
        return True

    has_cyr = bool(re.search(r"[А-Яа-яЁё]", text))
    has_curr_sym = any(c in text for c in "$€£¥₽")
    _unit_lead = SEP + "&%₽$€£¥°"

    def upgrade_pound(unit: str, num_pos: int) -> str:
        if unit == "фунт" and POUND_MONEY_RX.search(_norm(text[max(0, num_pos - 36):num_pos])):
            return "£"
        return unit

    def hedge_before(pos: int) -> str:
        if not has_cyr or pos == 0:
            return ""
        left = _norm(text[max(0, pos - 40):pos].lower())
        if not CYR_ANY_RX.search(left):
            return ""
        hm = HEDGE_BEFORE_RX.search(left)
        if not hm:
            return ""
        raw_h = hm.group(1) or hm.group(3) or hm.group(4)
        h = HEDGE_CLEAN_RX.sub(" ", raw_h).strip()
        if hm.group(2) == "за" and h in ("не позже", "не позднее", "не раньше"):
            h += " за"
        return h

    # START_BLOCK_URLS
    if "://" in text or "w." in text or "W." in text:
        for m in re.finditer(URL_RX, text):
            url = _fact_url(m)
            facts.items.append(Fact("url", _url_key(url), url, sent_of(m.start()), m.start()))
            take(m.start(), m.start() + len(url))
        flush_taken()
    if "@" in text:
        for m in re.finditer(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text):
            if free(m.start(), m.end()):
                facts.items.append(Fact("email", m.group().lower(), m.group(), sent_of(m.start()), m.start()))
                take(m.start(), m.end())
        flush_taken()
    if has_cyr:
        for m in ACCT_FIELD_RX.finditer(text):
            pos = m.start(1)
            if free(pos, m.end()) and not (_match_unit(text, m.end()) or SCALE_RX.match(text, m.end())):
                facts.items.append(Fact("number", _canon_num(m.group(1)), m.group(1), sent_of(pos), pos))
                take(pos, m.end())
        flush_taken()
    if "+" in text or "8" in text:
        phone_rx = (r"(?<!\d[.,])(?<![\w+])(?:\+\d{1,3}[ \xa0-]?|8[ \xa0-]?)\(?\d{3,5}\)?[ \xa0-]?"
                    r"\d{1,3}[ \xa0-]?\d{2}[ \xa0-]?\d{2}(?![\w-]|[.,]\d)")
        for m in re.finditer(phone_rx, text):
            digits = re.sub(r"\D", "", m.group())
            if free(m.start(), m.end()) and 10 <= len(digits) <= 15:
                if len(digits) == 11 and digits[0] == "8":
                    digits = "7" + digits[1:]
                facts.items.append(Fact("phone", digits, m.group(), sent_of(m.start()), m.start()))
                take(m.start(), m.end())
        flush_taken()
    nbsp_spans: List[Tuple[int, int]] = []
    if "&" in text:
        for m in HTML_ENTITY_RX.finditer(text):
            if not free(m.start(), m.end()):
                continue
            if m.group().lower() == "&nbsp;":
                nbsp_spans.append((m.start(), m.end()))
            else:
                take(m.start(), m.end())
        flush_taken()
    # END_BLOCK_URLS

    # START_BLOCK_DATES_TIMES
    norm_text = _norm(text)
    if "." in text:
        for m in re.finditer(r"(?<![\w.])(?:v(?=\d))?(\d+(?:\.\d+)+)(?![\w]|\.\d)", text, re.I):
            parts = m.group(1).split(".")
            cue = m.group()[0] in "vV" or VERSION_CUE_RX.search(text[max(0, m.start() - 24):m.start()])
            if not cue and len(parts) == 2:
                continue
            if (not cue and len(parts) == 3 and max(len(parts[0]), len(parts[1])) <= 2
                    and (len(parts[2]) == 4 or len(parts[1]) == len(parts[2]) == 2)
                    and _calendar_day(int(parts[0]), int(parts[1]), parts[2])):
                continue
            if free(m.start(), m.end()):
                facts.items.append(Fact("number", m.group(1), m.group(), sent_of(m.start()), m.start()))
                take(m.start(), m.end())
        flush_taken()
    if has_cyr:
        for m in DATE_NAMED_RX.finditer(norm_text):
            days = [_ordinal(d)[0] for d in (m.group(1), m.group(2)) if d]
            month = MONTH_STEM.get(m.group(3).lower()[:3], 0)
            year, end = m.group(4), m.end()
            unit = _match_unit(text, end) if year else None
            if unit and unit.group(1) == "с" and CLOCK_AFTER_FROM_RX.match(text, unit.end()):
                unit = None
            if year and not YEAR_MARK_RX.match(text, end) and (
                    not ("1800" <= year <= "2100") or AMOUNT_TAIL_RX.match(text, end)
                    or unit or SCALE_RX.match(text, end)):
                year, end = "", m.end(3)
            if not all(_calendar_day(d, month, year) for d in days) or not free(m.start(), end):
                continue
            bound_range = m.group(2) and re.search(r"\b(?:по|до)\b", norm_text[m.end(1):m.start(2)], re.I)
            for index, day in enumerate(days):
                hedge_pos = m.start(2) if index and bound_range else m.start()
                facts.items.append(Fact("date", "%02d.%02d" % (day, month), text[m.start():end],
                                        sent_of(m.start()), m.start(), hedge_before(hedge_pos)))
            if year:
                facts.calendar_years[m.start(4)] = (m.start(), year)
                facts.items.append(Fact("number", year, year, sent_of(m.start()), m.start(4)))
            take(m.start(), end)
        flush_taken()
    if "." in text:
        for m in DATE_DOT_RX.finditer(text):
            if free(m.start(), m.end()):
                d_num, m_num = int(m.group(1)), int(m.group(2))
                if _calendar_day(d_num, m_num, m.group(3)):
                    facts.items.append(Fact("date", "%02d.%02d" % (d_num, m_num),
                                            m.group(), sent_of(m.start()), m.start(), hedge_before(m.start())))
                    year = m.group(3) if len(m.group(3)) == 4 else "20" + m.group(3)
                    facts.calendar_years[m.start(3)] = (m.start(), year)
                    facts.items.append(Fact("number", year, m.group(3), sent_of(m.start()), m.start(3)))
                    take(m.start(), m.end())
        flush_taken()

    def _ratio_cue_before(pos: int) -> bool:
        s_idx = sent_of(pos)
        s0 = facts.starts[s_idx] if s_idx < len(facts.starts) else 0
        win = _norm(text[max(s0, pos - 36):pos].lower())
        return bool(RATIO_CUE_RX.search(win) and not TIME_PREP_RX.search(win))

    def clock(m, h, mm="00", part="", unit="время", end=None):
        if h == 12 and part == "ночи":
            h = 0
        elif 0 < h < 12 and (part in ("дня", "вечера") or part == "ночи" and h >= 10):
            h += 12
        p, end = m.start(), end or m.end()
        v = str(h) if mm == "00" else "%d:%s" % (h, mm)
        facts.items.append(Fact("number", v, text[p:end], sent_of(p), p, hedge_before(p), unit))
        take(p, end)

    if ":" in text or "." in text:
        for m in TIME_RX.finditer(text):
            if text[m.end(1)] == "." and (
                    _match_unit(text, m.end()) or (text[m.end():m.end() + 1] in "-–—" and HYPHEN_UNIT_RX.match(norm_text, m.end()))
                    or PREFIX_TIME_CURR_RX.search(text[max(0, m.start() - 6):m.start()])
                    or re.search(r"(?<![\w.,])[+\-−]$", text[max(0, m.start() - 2):m.start()])
                    or re.search(r"[$€£¥₽][ \u00a0\u202f]*[+\-−]?\d+(?:[.,]\d+)?[ \t\u00a0]*[–—-][ \t\u00a0]*$",
                                 text[max(0, m.start() - 24):m.start()])
                    or SCALE_RX.match(text, m.end())):
                continue
            if text[m.end(1)] == ":" and _ratio_cue_before(m.start()):
                continue
            if free(m.start(), m.end()):
                h, end = int(m[1]), m.end()
                part = re.compile(rf"[{SEP}\t]+(утра|дня|вечера|ночи)\b", re.I).match(text, end)
                if 0 < h <= 12 and part and free(end, part.end()):
                    clock(m, h, m[2], part[1].lower(), end=part.end())
                else:
                    clock(m, h, m[2])
        flush_taken()
    if has_cyr:
        for m in CLOCK_WORD_RX.finditer(norm_text):
            if not free(m.start(), m.end()):
                continue
            if m[1]:
                clock(m, 0 if m[1].lower() in ("полночь", "полуночи") else 12)
            elif m[5]:
                unit = _hour_unit(text, m.start(), m.end(), "1", "")
                if unit:
                    clock(m, 1, unit=unit)
            else:
                num, part = (m[2] or "один").lower(), m[4].lower()
                if part != "дня" or not m[2] or m[3]:
                    clock(m, int(num) if num.isdecimal() else WORD_NUM.get(num, 1), part=part)
        flush_taken()

    def _add_ratio(a_raw: str, b_raw: str, raw: str, pos: int) -> None:
        va, vb = _canon_num(a_raw), _canon_num(b_raw)
        if va != vb:
            facts.items.append(Fact("ratio", "%s:%s" % (va, vb), raw, sent_of(pos), pos))

    if ":" in prose_text:
        for m in RATIO_COLON_RX.finditer(prose_text):
            if free(m.start(), m.end()):
                a_raw, b_raw = (m.group(1), m.group(2)) if m.group(1) is not None else (m.group(3), m.group(4))
                _add_ratio(a_raw, b_raw, m.group(), m.start())
    if has_cyr:
        for m in RATIO_K_RX.finditer(prose_text):
            if free(m.start(), m.end()):
                _add_ratio(m.group(1), m.group(2), m.group(), m.start())
        for m in RATIO_NA_RX.finditer(prose_text):
            if free(m.start(), m.end()) and _ratio_cue_before(m.start()):
                _add_ratio(m.group(1), m.group(2), m.group(), m.start())
        seen_wk_pos = set()
        for m in WEEKDAY_RX.finditer(prose_text):
            if free(m.start(), m.end()):
                day = WEEKDAY_NUM[_norm(m.group(1).lower())]
                facts.items.append(Fact("date", "день недели %d" % day, m.group(), sent_of(m.start()), m.start()))
                seen_wk_pos.add(m.start())
        for m in WEEKDAY_WED_RX.finditer(prose_text):
            g = next(k for k in (1, 2, 3, 4) if m.group(k) is not None)
            ws, we = m.start(g), m.end(g)
            if ws not in seen_wk_pos and free(ws, we):
                if g == 1 and not WED_DATE_CUE_RX.match(prose_text, we):
                    modifier = m.group().lower().split()[1:-1]
                    if (not modifier or modifier[0] in ("эту", "ту")) and _wed_environment(
                            prose_text, m.start(), we, not modifier):
                        continue
                seen_wk_pos.add(ws)
                facts.items.append(Fact("date", "день недели 3", m.group(g), sent_of(ws), ws))
        for m in WEEKDAY_RANGE_RX.finditer(prose_text):
            for g in (1, 2):
                ws, we = m.start(g), m.end(g)
                if ws not in seen_wk_pos and free(ws, we):
                    seen_wk_pos.add(ws)
                    facts.items.append(Fact("date", "день недели %d" % WEEKDAY_ABBR[m.group(g).lower()], m.group(g),
                                            sent_of(ws), ws))
        for rx in (WEEKDAY_DATE_RX, WEEKDAY_PREP_RX):
            for m in rx.finditer(prose_text):
                ws, we = m.start(1), m.end(1)
                if ws not in seen_wk_pos and free(ws, we):
                    seen_wk_pos.add(ws)
                    facts.items.append(Fact("date", "день недели %d" % WEEKDAY_ABBR[m.group(1).lower()],
                                            m.group(1), sent_of(ws), ws))
        for m in MONTH_ANY_RX.finditer(text):
            if m.group()[0].isupper():
                k = m.start() - 1
                while k >= 0 and text[k] in " \t\xa0":
                    k -= 1
                if k >= 0 and text[k] not in ".!?…\n:—–-«\"(*#>|":
                    continue
            if free(m.start(), m.end()):
                month = MONTH_ANY_NUM[next(g for g in m.groups() if g).lower()]
                facts.items.append(Fact("month", str(month), m.group(), sent_of(m.start()), m.start()))
    # END_BLOCK_DATES_TIMES

    # START_BLOCK_NUMBERS
    def qty_tail(end, unit=False):
        q = end
        while q < len(text) and text[q] in SEP + "\t":
            q += 1
        return (_match_unit(text, q) or SCALE_RX.match(" " + text[q:q+32]) or not unit and (
                AMOUNT_TAIL_RX.match(text, end) or re.compile(r"[‰‱]|[+−–—-]\s*[0-9]").match(text, q)))

    def label_fact(p, end, value):
        return Fact("number", str(value), text[p:end], sent_of(p), p, hedge_before(p), "номер")

    low = text.lower()
    labels = "этап" in low or "шаг" in low
    stage_text = re.sub(r"(?<!\w)__([^_\r\n]{1,80})__(?!\w)",
                        lambda m: "**" + m[1] + "**" if re.search("этап|шаг", m[1], re.I) else m[0],
                        prose_text) if labels and "__" in prose_text else prose_text
    facts.rank_heads, facts.stage_refs = {}, {}
    bound_ends = set()
    if has_cyr:
        scan = _norm(stage_text)
        legacy = any(w in low for w in ("пункт", "тур", "раунд"))
        for rx in ([LABEL_RX] if labels else []) + ([ORDERED_RX] if legacy else []):
            for m in rx.finditer(scan):
                case = {"": "й", "а": "го", "у": "му", "е": "м", "ом": "м"}[(m[4] or "").lower()]
                arms = []
                for g in ((1, 2) if m[1] else (2,)):
                    rank = m[g].rsplit(None, 2)[0] if m[g].lower().endswith("счету") else m[g]
                    n, suffix = _ordinal(rank)
                    p, end = m.start(g), m.end(g) if g == 1 else m.end()
                    if n and suffix == case and free(p, end):
                        arms.append((g, p, end, n, len(rank)))
                if rx is ORDERED_RX and arms and arms[-1][0] != 2:
                    continue
                for g, p, end, n, size in arms:
                    facts.items.append(label_fact(p, end, n))
                    take(p, p + size)
                    take(m.end(g), end)
                    facts.rank_heads[p] = m[3].lower()
                    if g == 2:
                        bound_ends.add(end)
            flush_taken()
        bare = None
        for m in re.finditer(rf"^ {{0,3}}(?:#{{1,6}}{_SPACE})?(?:[*]{{2}}|__)?((шаг|этап){_SPACE}([а-я]+))(?=:| [—–] )", scan, re.I | re.M) if labels else ():
            p = m.start(1)
            n, case = _ORDINALS.get(m[3].lower(), (0, ""))
            if case == "й" and free(p, m.end()):
                bare = bare or _unquoted_rows(text, all_fences)
                if bare[p] == " ":
                    continue
                facts.items.append(label_fact(p, m.end(), n))
                facts.rank_heads[p] = m[2].lower()
                take(p, m.end())
        for m in re.finditer(rf"(?<!\w)на{_SPACE}(([0-9]{{1,3}}){_SPACE}этапе)\b", stage_text, re.I) if labels else ():
            if free(m.start(1), m.end()):
                facts.items.append(label_fact(m.start(1), m.end(), m[2]))
                take(m.start(1), m.end())
                bound_ends.add(m.end())
        flush_taken()

    def quantity_after(m):
        head = m[0].split()[0]
        return (m.start() + len(head) in bound_ends or "№" not in m[0] and
                re.search(r"(?<!\w)(\*{0,2}|_{1,2})(?:этом|данном|том|каждом|одном|текущем|этот|данный)\1[ \t\u00a0\u202f]+$",
                          text[max(0, m.start()-32):m.start()], re.I))

    roman_text = None
    alternative = re.compile(rf"{_SPACE}(?:или|либо){_SPACE}([0-9]{{1,3}})(?=$|[\s.,:;!?…»)\]\"])(?![.,:]\w)", re.I)
    for m in re.finditer(rf"(?<![^\s(«\[\"*])(?:этап|шаг)(?:а|у|е|ом)?{_SPACE}(?:№[{SEP}\t]*)?(\*{{0,2}})([0-9]{{1,3}}|(?-i:[IVXLCDM]{{1,12}}))\1"
                         r"(?=\*{0,2}(?:$|[\s.,:;!?…»)\]\"]))(?![.,:]\w)", stage_text, re.I) if labels else ():
        if free(m.start(), m.end()) and not (qty_tail(m.end()) or quantity_after(m)):
            value = m[2]
            if not value.isdecimal():
                roman_text = roman_text or _label_prose(text, all_fences)
                if roman_text[m.start(2)] == " " or len(value) == 1 and re.compile(
                        rf"\.{_SPACE}[A-ZА-ЯЁ]\.").match(text, m.end()):
                    continue
                if not re.fullmatch(r"(?:CM|CD|D?C{0,3})(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})", value):
                    continue
                weights = dict(I=1, V=5, X=10, L=50, C=100, D=500, M=1000)
                digits = [weights[c] for c in value]
                value = sum(-x if x < y else x for x, y in zip(digits, digits[1:] + [-1]))
                take(m.start(2), m.end(2))
            facts.stage_refs[m.start(2)] = label_fact(m.start(), m.end(), value)
            alt = alternative.match(stage_text, m.end())
            if alt and free(alt.start(1), alt.end()) and not qty_tail(alt.end()):
                p = alt.start(1)
                facts.items.append(label_fact(p, alt.end(), alt[1]))
                facts.rank_heads[p] = "шаг" if m[0].lower().startswith("шаг") else "этап"
                take(p, alt.end())
    flush_taken()
    for m in re.finditer(r"(?i)(?:вариант|шаг|этап|пункт|раздел|часть|глава|блок)\s+(\d+)", text):
        if m[0].lower().startswith(("этап", "шаг")) and (quantity_after(m) or
                (n := NUM_RX.match(text, m.start(1))) and qty_tail(n.end(), True)):
            continue
        take(m.start(1), m.end(1))
    sp = "[ \\t\\u00a0\\u202f]"
    for m in re.finditer(r"(?m)^[ \t\u00a0\u202f\ufeff]*(?:>%s*)*(?:#{1,6}%s+)?(?:[-*+]%s+)?(?:\*\*|__|\*|_)?"
                         r"(\d{1,2})[.)](?=[ \t\u00a0\u202f*_])" % (sp, sp, sp), text):
        take(m.start(1), m.end(1))
    for m in re.finditer(r"(\d)\ufe0f?\u20e3", text):
        take(m.start(1), m.end(1))
    flush_taken()

    def read_number(start: int, digits: str, glued: bool = True, prefix_unit: str = "") -> Optional[Tuple[str, str, int]]:
        end = start + len(digits)
        scale, unit = 1, ""

        def _take_unit(m_u, fallback_prefix: bool) -> None:
            nonlocal unit, end
            if m_u:
                u_m = _canon_unit(m_u.group(1))
                if not prefix_unit or (u_m and _units_match(u_m, prefix_unit)):
                    unit = prefix_unit if (prefix_unit and u_m == "¥") else u_m
                    end = m_u.end()
                elif fallback_prefix:
                    unit = prefix_unit
            if not unit and prefix_unit and fallback_prefix:
                unit = prefix_unit

        if glued and text[end:end + 1].isalpha():
            gm = GLUED_UNIT_RX.match(text, end)
            if gm:
                _take_unit(gm, True)
            else:
                gsm = GLUED_SCALE_RX.match(text, end)
                if gsm:
                    scale = SCALE[gsm.group(1)]
                    end = gsm.end()
                    _take_unit(_match_unit(text, end), True)
                elif text[end] in ("к", "k") and not text[end + 1:end + 2].isalpha():
                    scale = 1000
                    end += 1
                    _take_unit(_match_unit(text, end), True)
                else:
                    return None
        else:
            em_end = end + (2 if text[end:end + 2] in ("**", "__") else (1 if text[end:end + 1] in ("*", "_") else 0))
            ch_em = text[em_end:em_end + 1]
            if ch_em and ch_em in SEP:
                sc = SCALE_RX.match(text, em_end)
                if sc:
                    scale = SCALE[sc.group(1).lower()]
                    end = em_end = sc.end()
                    ch_em = text[em_end:em_end + 1]
            um = _match_unit(text, em_end) if (ch_em and (ch_em in _unit_lead or ch_em.isalpha())) else None
            if um:
                _take_unit(um, True)
            elif not prefix_unit and text[end:end + 1] in "-–—":
                hm = HYPHEN_UNIT_RX.match(norm_text, end)
                if hm:
                    unit, end = COMPOUND_UNIT[hm.group(1).lower()], hm.end()
            elif prefix_unit:
                unit = prefix_unit
        unit = upgrade_pound(unit, start)
        value = _canon_num(digits, scale)
        if (unit == "г" and text[end - 1:end].lower() == "г" and scale == 1
                and len(value) == 4 and value.isdigit() and "1800" <= value <= "2100"):
            unit = "год"
        return value, unit, end

    for m in NUM_RX.finditer(text):
        digits = m.group()
        num_start = m.start()
        prefix_unit = ""
        neg_prefix = False
        pm = PREFIX_CURR_RX.search(text[max(0, m.start() - 6):m.start()]) if has_curr_sym else None
        if pm and free(m.start() - len(pm.group(0)), m.start()):
            num_start = m.start() - len(pm.group(0))
            prefix_unit = UNIT_CANON.get(pm.group(2).lower(), pm.group(2))
            if (pm.group(1) or pm.group(3)) in ("-", "−") and not digits.startswith(("-", "−", "+")):
                neg_prefix = True
        if not free(num_start, m.end()):
            continue
        end = m.end()
        if not prefix_unit and text[end:end + 1] in ("х", "x"):
            dm = DIM_RX.match(text, end)
            if dm:
                first = read_number(m.start(), digits, glued=False)
                if first is None:
                    continue
                value, unit, end1 = first
                facts.items.append(Fact("number", value, text[m.start():end1], sent_of(m.start()),
                                        m.start(), hedge_before(m.start()), ""))
                second = read_number(end + 1, dm.group(1))
                if second is None:
                    continue
                value2, unit2, end2 = second
                facts.items.append(Fact("number", value2, text[end + 1:end2], sent_of(m.start()),
                                        end + 1, hedge_before(end + 1), unit2))
                take(m.start(), end2)
                continue
        got = read_number(m.start(), digits, prefix_unit=prefix_unit)
        if got is None:
            continue
        value, unit, end = got
        if neg_prefix and value != "0":
            value = value[1:] if value.startswith("-") else "-" + value
        if not unit and prefix_unit:
            unit = prefix_unit
        if has_cyr:
            unit = _hour_unit(text, num_start, end, value, unit)
        facts.items.append(Fact("number", value, text[num_start:end], sent_of(num_start),
                                num_start, hedge_before(num_start), unit))
        take(num_start, end)
    flush_taken()
    if has_cyr:
        for m in COMPOUND_NUM_RX.finditer(norm_text):
            if free(m.start(), m.end()):
                v = float(COMPOUND_NUM[m.group(1).lower()])
                unit = COMPOUND_UNIT[m.group(2).lower()]
                facts.items.append(Fact("number", _fmt(v), text[m.start():m.end()], sent_of(m.start()),
                                        m.start(), hedge_before(m.start()), unit))
                take(m.start(), m.end())
        flush_taken()
        for m in WORD_RX.finditer(norm_text):
            if not free(m.start(), m.end()):
                continue
            w0 = m.group(1).lower()
            v = float(WORD_NUM[w0])
            end = m.end()
            if w0 not in WORD_NO_CONT:
                while True:
                    nxt = WORD_CONT_RX.match(norm_text, end)
                    if not nxt or not free(nxt.start(), nxt.end()):
                        break
                    w = float(WORD_NUM.get(nxt.group(1).lower(), 1))
                    last_order = 100 if v % 100 == 0 and v >= 100 else (10 if v % 10 == 0 and v >= 20 else 1)
                    if last_order == 1 or w >= last_order or w != int(w):
                        break
                    v += w
                    end = nxt.end()
            sc = SCALE_RX.match(text, end)
            if sc:
                v *= SCALE[sc.group(1).lower()]
                end = sc.end()
            unit = ""
            um = _match_unit(text, end)
            if um:
                unit = upgrade_pound(_canon_unit(um.group(1)), m.start())
                end = um.end()
            value = _fmt(v)
            unit = _hour_unit(text, m.start(), end, value, unit)
            facts.items.append(Fact("number", value, text[m.start():end], sent_of(m.start()),
                                    m.start(), hedge_before(m.start()), unit))
            take(m.start(), end)
        flush_taken()
        for m in THOUSAND_RX.finditer(text):
            um = _match_unit(text, m.end())
            if not um or not free(m.start(), um.end()):
                continue
            hedge = hedge_before(m.start())
            if m.group().lower() == "тысячи" and not hedge:
                continue
            unit = upgrade_pound(_canon_unit(um.group(1)), m.start())
            if unit in ("₽", "$", "€", "£", "¥", "JPY", "CNY"):
                facts.items.append(Fact("number", "1000", text[m.start():um.end()], sent_of(m.start()),
                                        m.start(), hedge, unit))
                take(m.start(), um.end())
        flush_taken()
    if nbsp_spans:
        for a, b in nbsp_spans:
            take(a, b)
        flush_taken()
    num_idxs = [i for i, f in enumerate(facts.items) if f.kind == "number" and f.unit not in ("время", "время?")]
    num_idxs.sort(key=lambda i: facts.items[i].pos)
    for idx_pos in range(len(num_idxs) - 1):
        i1, i2 = num_idxs[idx_pos], num_idxs[idx_pos + 1]
        f1, f2 = facts.items[i1], facts.items[i2]
        if f1.sent != f2.sent:
            continue
        between = text[f1.pos + len(f1.raw):f2.pos]
        if (re.fullmatch(r"[–—-]", between) or (f1.hedge == "от" and
                re.fullmatch(rf"[{SEP}\t]+(?:до|по)[{SEP}\t]+", between, re.I))):
            facts.items[i1] = replace(f1, unit=f1.unit or f2.unit, hedge=f1.hedge or _RANGE_BOUNDS[0])
            facts.items[i2] = replace(f2, unit=f2.unit or f1.unit, hedge=f2.hedge or _RANGE_BOUNDS[1])
    # END_BLOCK_NUMBERS

    # START_BLOCK_NAMES_QUOTES
    tag_spans = [(m.start(), m.end()) for m in HTML_ANY_TAG_RX.finditer(prose_text)] if "<" in prose_text else []
    quote_text = _mask_spans(prose_text, tag_spans)
    for pos, q, speech in _quotes(quote_text):
        facts.items.append(Fact("quote", q.lower(), q, sent_of(pos), pos, speech=speech))

    cap_buckets: Optional[Dict[str, List[Tuple[int, str]]]] = None

    def _cap_elsewhere(word: str, pos: int) -> bool:
        nonlocal cap_buckets
        if cap_buckets is None:
            cap_buckets = {}
            for cm in NAME_RX.finditer(quote_text):
                cpos = cm.start()
                cword = cm.group(1)
                if not free(cpos, cpos + len(cword)) or _is_initial(quote_text, cpos):
                    continue
                for bk in _name_keys(_norm(cword.lower())):
                    cap_buckets.setdefault(bk, []).append((cpos, cword))
        for bk in _name_keys(_norm(word.lower())):
            for start_c, other in cap_buckets.get(bk, ()):
                if start_c != pos and _same_name_case(word, other):
                    return True
        return False

    for s_start, sent in sents:
        sent_clean = quote_text[s_start:s_start + len(sent)]
        for m in NAME_RX.finditer(sent_clean):
            word = m.group(1)
            pos = s_start + m.start()
            if not free(pos, pos + len(word)):
                continue
            first = _is_initial(quote_text, pos)
            if word in SENT_START_STOP or POLITE_PRONOUN.fullmatch(word):
                continue
            if first and not (_cap_elsewhere(word, pos) or _norm(word.lower()) in FIRST_NAME_FORMS
                              or _name_with_initials(quote_text, pos, word)):
                facts.items.append(Fact("subject", word, word, sent_of(pos), pos))
                continue
            facts.items.append(Fact("name", word, word, sent_of(pos), pos))
    # END_BLOCK_NAMES_QUOTES

    # START_BLOCK_NEGATIONS
    if has_cyr:
        low = _norm(prose_text.lower())
        low_stops = [sm.start() for sm in re.finditer(r"[.!?\n]", low)]
        for m in NEG_RX.finditer(low):
            if m.group(1):
                si = bisect.bisect_left(low_stops, m.end())
                s_end = low_stops[si] if si < len(low_stops) else len(low)
                contrast = bool(
                    re.search(r"(?:^|[^а-яё])а[ \t\u00a0\u202f]+$", low[max(0, m.start() - 4):m.start()])
                    or re.search(r",[ \t\u00a0\u202f]*а[ \t\u00a0\u202f]+(?!(?:еще|также|потом|затем)(?![а-яё]))",
                                 low[m.end():min(s_end, m.end() + 240)]))
                polar_li = bool(not contrast and m.group(1) == "не"
                                and re.match(r"[ \t\u00a0\u202f]+ли(?![а-яё])", low[m.end():m.end() + 8]))
                neg_kind = "contrast" if contrast else ("polar_li" if polar_li else "")
                facts.items.append(Fact("negation", m.group(2), m.group(), sent_of(m.start()), m.start(),
                                        hedge=m.group(1), unit=neg_kind))
            else:
                facts.items.append(Fact("negation", m.group(3), m.group(), sent_of(m.start()), m.start(),
                                        hedge=m.group(3)))
    # END_BLOCK_NEGATIONS

    # START_BLOCK_CODE
    def _code(s: str) -> str:
        return " ".join(s.split())
    skip_inline: List[Tuple[int, int]] = []
    for open_s, close_e, body_s, body_e, is_code in all_fences:
        if is_code:
            body = text[body_s:body_e]
            if _code(body):
                facts.items.append(Fact("code_block", _code(body), body.strip(), sent_of(open_s), open_s))
            skip_inline.append((open_s, close_e))
        else:
            skip_inline.append((open_s, body_s))
            skip_inline.append((body_e, close_e))
    for full_s, _, body_s, body_e in _inline_code_spans(text, skip_inline):
        raw_c = text[body_s:body_e]
        if _code(raw_c):
            facts.items.append(Fact("code", _code(raw_c), raw_c, sent_of(full_s), full_s))
    # END_BLOCK_CODE
    return facts
