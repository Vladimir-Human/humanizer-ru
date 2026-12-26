

def _ordinal(raw: str) -> Tuple[int, str]:
    if raw[0].isdecimal():
        digits, _, suffix = raw.partition("-")
        return int(digits), suffix.lower()
    words = raw.lower().split()
    n, suffix = _ORDINALS[words[-1]]
    for word in reversed(words[:-1]):
        prefix = WORD_NUM[word]
        if n >= (100 if prefix >= 100 else 10):
            return 0, suffix
        n += prefix
    return n, suffix


def _units_match(u1: str, u2: str) -> bool:
    return u1 == u2 or (u1 == "¥" and u2 in ("JPY", "CNY")) or (u2 == "¥" and u1 in ("JPY", "CNY"))


def _calendar_day(day: int, month: int, year: str = "") -> bool:
    if not 1 <= month <= 12:
        return False
    last = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[month - 1]
    if month == 2 and year:
        y = int(year)
        if y % 4 or (y % 100 == 0 and y % 400):
            last = 28
    return 1 <= day <= last


def _hour_unit(text: str, start: int, end: int, value: str, unit: str) -> str:
    """A scheduled hour can lack a day part. Neither duration nor «на» alone implies a clock."""
    if unit not in ("", "ч") or len(value) > 2 or not value.isdecimal() or int(value) > 23:
        return unit
    cue = AT_HOUR_RX.search(text[max(0, start - 48):start])
    if not cue or (not unit and cue.group()[0].lower() == "к"):
        # Ratios are not hours.
        return unit
    tail = text[end:end + 20]
    if not unit and not (re.match(rf"[{SEP}]*(?:$|[.,;!?…\n\r»)]|(?:в|у|на|по)\b)", tail, re.I)
                         or ZONE_RX.match(tail)):
        return unit  # «в три раза», «в два этапа»
    if re.match(r"\s+(?:работы|пути|езды|сна|ожидания)\b", tail, re.I):
        return unit
    return "время?" if 1 <= int(value) <= 12 and text[start] != "0" else "время"


def _canon_num(raw: str, scale: int = 1) -> str:
    """Shift the decimal point on the matched digits. Long unsigned IDs keep every zero."""
    s = SEP_STRIP_RX.sub("", raw) if len(raw) >= 5 else raw
    shift = len(str(scale)) - 1
    if len(s) >= 16 and ACCT_RX.fullmatch(s):
        return s + "0" * shift
    if not s.isascii():
        s = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in s)
    whole, _, frac = s.lstrip("+−-").replace(",", ".").partition(".")
    whole = (whole + frac[:shift].ljust(shift, "0")).lstrip("0") or "0"
    frac = frac[shift:].rstrip("0")
    sign = "-" if s.startswith(("-", "−")) and (whole != "0" or frac) else ""
    return sign + whole + ("." + frac if frac else "")


def _fmt(v: float) -> str:
    # Only finite word-lexicon arithmetic, never digit literals.
    if not math.isfinite(v):
        return str(v)
    return str(int(v)) if v == int(v) else ("%.12g" % v)


def _match_unit(text: str, pos: int):
    um = UNIT_RX.match(text, pos)
    if not um:
        return None
    raw_u = um.group(1)
    if raw_u.lower() == "с":
        if raw_u != "с":
            return None  # uppercase spaced "С" ("1 С") is not seconds
        if (CLOCK_AFTER_FROM_RX.match(text, um.end()) and
                re.search(r"(?<![\w.,])\d{1,2}\.\d{2}$", text[max(0, pos - 7):pos])):
            return None  # The preposition starts a time interval, not seconds.
        tail = text[um.end():um.end() + 24]
        if tail.startswith("."):
            dm = BARE_S_DOT_LOWER_RX.match(_norm(tail))
            if dm and dm.group(1) not in BARE_S_ALLOW:
                return None  # "52 с. текста" -> pages, not seconds
        else:
            wm = BARE_S_NEXT_WORD_RX.match(_norm(tail))
            if wm and wm.group(1).lower() not in BARE_S_ALLOW:
                return None  # "500 с доставкой", "50 с лишним", "500 с НДС" -> preposition
    return um


def _mask_spans(text: str, spans: List[Tuple[int, int]]) -> str:
    if not spans:
        return text
    out: List[str] = []
    pos = 0
    for a, b in spans:
        if a < pos:
            a = pos
        if a < b:
            out.append(text[pos:a])
            out.append(" " * (b - a))
            pos = b
    out.append(text[pos:])
    return "".join(out)


_PROSE_FENCE_TAGS = frozenset(("", "markdown", "md", "text", "txt", "plain", "plaintext"))


def _is_code_fence(info: str, fbody: str) -> bool:
    letters = re.findall(r"[A-Za-zА-Яа-яЁё]", fbody)
    if sum(1 for x in letters if x > "z") < 0.3 * max(1, len(letters)):
        return True
    parts = info.strip().split(None, 1)
    tag = parts[0].lower() if parts else ""
    if tag in _PROSE_FENCE_TAGS:
        return False
    lits = _code_literal_spans(fbody, False)
    if not lits:
        return False
    outside = []
    p = 0
    for ls, le in lits:
        outside.append(fbody[p:ls])
        p = le
    outside.append(fbody[p:])
    out_letters = re.findall(r"[A-Za-zА-Яа-яЁё]", "".join(outside))
    return bool(out_letters) and sum(1 for x in out_letters if x > "z") < 0.3 * len(out_letters)


def _code_fence_spans(text: str) -> List[Tuple[int, int, int, int, bool]]:
    if "```" not in text and "~~~" not in text:
        return []
    out, n, pos, in_fence, f_char, f_len, open_s, body_s, f_info = [], len(text), 0, False, "", 0, 0, 0, ""
    while pos < n:
        nl = text.find("\n", pos)
        line_end, next_pos = (n, n) if nl < 0 else (nl, nl + 1)
        eff_end = line_end - 1 if line_end > pos and text[line_end - 1] == "\r" else line_end
        i = pos
        while i < eff_end and text[i] == " " and i - pos < 4:
            i += 1
        if i - pos <= 3 and i < eff_end and text[i] in ("`", "~"):
            ch, j = text[i], i
            while j < eff_end and text[j] == ch:
                j += 1
            if j - i >= 3:
                rest = text[j:eff_end]
                if not in_fence:
                    if nl >= 0 and (ch == "~" or "`" not in rest):
                        in_fence, f_char, f_len, open_s, body_s, f_info, pos = True, ch, j - i, pos, next_pos, rest, next_pos
                        continue
                elif ch == f_char and j - i >= f_len and not rest.strip(" \t"):
                    out.append((open_s, line_end, body_s, pos, _is_code_fence(f_info, text[body_s:pos])))
                    in_fence, pos = False, next_pos
                    continue
        pos = next_pos
    return out


def _inline_code_spans(s: str, skip_spans: List[Tuple[int, int]]) -> List[Tuple[int, int, int, int]]:
    if "`" not in s:
        return []
    out, n, fi, n_skip, i = [], len(s), 0, len(skip_spans), 0
    while i < n:
        while fi < n_skip and skip_spans[fi][1] <= i:
            fi += 1
        if fi < n_skip and skip_spans[fi][0] <= i < skip_spans[fi][1]:
            i = skip_spans[fi][1]
            continue
        bt = s.find("`", i)
        if bt < 0:
            break
        while fi < n_skip and skip_spans[fi][1] <= bt:
            fi += 1
        if fi < n_skip and skip_spans[fi][0] <= bt < skip_spans[fi][1]:
            i = skip_spans[fi][1]
            continue
        bs, k = 0, bt - 1
        while k >= 0 and s[k] == "\\":
            bs += 1
            k -= 1
        run_end = bt
        while run_end < n and s[run_end] == "`":
            run_end += 1
        run_len = run_end - bt
        if bs & 1:
            i = run_end
            continue
        nl = s.find("\n", run_end)
        limit = n if nl < 0 else nl
        if fi < n_skip and skip_spans[fi][0] < limit:
            limit = skip_spans[fi][0]
        cur, matched = run_end, False
        while cur < limit:
            cpos = s.find("`", cur, limit)
            if cpos < 0:
                break
            cend = cpos
            while cend < limit and s[cend] == "`":
                cend += 1
            if cend - cpos == run_len and cpos > run_end:
                out.append((bt, cend, run_end, cpos))
                i, matched = cend, True
                break
            cur = cend
        if not matched:
            i = run_end
    return out


def _mask_code_fences(text: str) -> str:
    return _mask_spans(text, [(a, b) for a, b, _, _, is_code in _code_fence_spans(text) if is_code])


def _quote_scan(text: str) -> str:
    # Backticks delimit quoted commands.
    return _mask_spans(text, [(a + 1, b - 1) for a, b in _code_spans(text)]) if "`" in text else text


def _quotes(text: str, matching: bool = False) -> List[Tuple[int, str, bool]]:
    """Use the same spans and speech cues for the plain and stress-preserving passes."""
    quote_text = _fold_spaces(_quote_scan(text))
    out = []
    for m in QUOTE_RX.finditer(quote_text):
        q = text[m.start() + 1:m.end() - 1].strip()
        dash = DASH_AFTER_RX.match(quote_text[m.end():m.end() + 8])
        speech = bool(COLON_BEFORE_QUOTE_RX.search(quote_text[max(0, m.start() - 24):m.start()]) or
                      (dash and (dash.group(1) or q.endswith(("?", "!", "…")))))
        if not speech:
            k_left = m.start() - 1
            while k_left >= 0 and quote_text[k_left] in " \t\u00a0>*_—–-":
                k_left -= 1
            if k_left < 0 or quote_text[k_left] == "\n":
                line_start = quote_text[k_left + 1:m.start()]
                if LINE_EM_RX.fullmatch(line_start):
                    speech = True
                elif LINE_HY_RX.fullmatch(line_start):
                    k_right = m.end()
                    while k_right < len(quote_text) and quote_text[k_right] in ".!?…*_ \t\u00a0":
                        k_right += 1
                    speech = (k_right == len(quote_text) or quote_text[k_right] in "\r\n")
        # External punctuation is not a quotation mark.
        if matching or speech or not m.group(1):
            out.append((m.start(), q, speech))
    return out
