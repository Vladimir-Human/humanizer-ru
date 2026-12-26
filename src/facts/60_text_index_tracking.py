

_CLAUSE_CONJ_WORDS = frozenset(("но", "а", "и", "однако", "зато", "или"))


class _TextIndex:
    def __init__(self, text: str):
        self.text = text
        self.stops = [m.start() for m in re.finditer(r"[.!?\n]", text)]
        self.buckets = {}
        for m in re.finditer(_NEG_TARGET, text):
            self.buckets.setdefault(m.group()[:3], []).append((m.start(), m.end(), m.group()))
        self._occ, self._neg, self._instead = {}, {}, {}
        self._all_neg, self._none_neg, self._all_inst = {}, {}, {}
        self._neg_words = self._ne_pref = None
        self._neg_word, self._ne_count = {}, {}

    def occurrences(self, word: str) -> List[Tuple[int, int]]:
        got = self._occ.get(word)
        if got is None:
            got = [(a, b) for a, b, w in self.buckets.get(word[:3], ())
                   if not (w in ("больше", "меньше") and word not in ("больше", "меньше"))
                   and stem_match(w, word, strict=True)]
            self._occ[word] = got
        return got

    def negated(self, word: str) -> List[bool]:
        got = self._neg.get(word)
        if got is None:
            got = [self.negated_at(a, b) for a, b in self.occurrences(word)]
            self._neg[word] = got
        return got

    def instead(self, word: str) -> List[bool]:
        got = self._instead.get(word)
        if got is None:
            got = [self.instead_at(a, b) for a, b in self.occurrences(word)]
            self._instead[word] = got
        return got

    def all_negated(self, word: str) -> bool:
        got = self._all_neg.get(word)
        if got is None:
            got = self._all_neg[word] = all(self.negated(word))
        return got

    def none_negated(self, word: str) -> bool:
        got = self._none_neg.get(word)
        if got is None:
            got = self._none_neg[word] = not any(self.negated(word))
        return got

    def all_instead(self, word: str) -> bool:
        got = self._all_inst.get(word)
        if got is None:
            plain = [i for i, n in zip(self.instead(word), self.negated(word)) if not n]
            got = self._all_inst[word] = bool(plain) and all(plain)
        return got

    def negation_words(self) -> Dict[str, List[str]]:
        if self._neg_words is None:
            buckets = {}
            for m in NEG_WORDS_SCAN_RX.finditer(self.text):
                buckets.setdefault(m.group(2)[:3], []).append(m.group(2))
            self._neg_words = buckets
        return self._neg_words

    def negated_word(self, word: str) -> bool:
        got = self._neg_word.get(word)
        if got is None:
            got = self._neg_word[word] = any(stem_match(w, word, strict=True)
                                             for w in self.negation_words().get(word[:3], ()))
        return got

    def ne_prefix_count(self, word: str) -> int:
        got = self._ne_count.get(word)
        if got is None:
            if self._ne_pref is None:
                buckets = {}
                for m in re.finditer(r"(?<![а-яё])не([а-яё]{4,})", self.text):
                    buckets.setdefault(m.group(1)[:3], []).append(m.group(1))
                self._ne_pref = buckets
            got = self._ne_count[word] = sum(
                1 for w in self._ne_pref.get(word[:3], ()) if stem_match(w, word, strict=True) and name_match(w, word))
        return got

    def sentence(self, start: int, end: int) -> Tuple[int, int]:
        i, j = bisect.bisect_left(self.stops, start), bisect.bisect_left(self.stops, end)
        return (self.stops[i - 1] + 1 if i else 0), (self.stops[j] if j < len(self.stops) else len(self.text))

    def all_questions(self, hits) -> bool:
        end = -1
        for a, b in hits:
            if a >= end:
                start, end = self.sentence(a, b)
                if not re.search(r"(?<![а-яё])ли(?![а-яё])", self.text[start:end]):
                    return False
        return True

    def negated_at(self, start: int, end: int) -> bool:
        s_from, s_to = self.sentence(start, end)
        txt, i, prev_conj = self.text, start, False
        for _ in range(3):
            while i > s_from and txt[i - 1].isspace():
                i -= 1
            if i <= s_from:
                break
            w_end = i
            while i > s_from and not txt[i - 1].isspace():
                i -= 1
            tok = txt[i:w_end]
            st = tok.rstrip("»\"'*_)")
            if st.endswith(";") or (prev_conj and (st.endswith((",", "—", "–")) or tok in ("—", "–"))):
                break
            letters = re.sub(r"[^а-яё]", "", tok) if w_end - i <= 24 else ""
            if letters == "нет" and st.endswith(","):
                break
            if letters in NEG_WORDS:
                return True
            prev_conj = letters in _CLAUSE_CONJ_WORDS
        j = end
        saw_sep = txt[end:min(s_to, end + 2)].lstrip("»\"'*_)").startswith((",", ";", "—", "–"))
        for _ in range(4):
            while j < s_to and txt[j].isspace():
                j += 1
            if j >= s_to:
                break
            w_start = j
            while j < s_to and not txt[j].isspace():
                j += 1
            tok = txt[w_start:j]
            letters = re.sub(r"[^а-яё]", "", tok) if j - w_start <= 24 else ""
            if saw_sep and letters in _CLAUSE_CONJ_WORDS:
                break
            if letters in NEG_WORDS:
                return True
            st = tok.rstrip("»\"'*_)")
            if st.endswith(";"):
                break
            saw_sep = st.endswith((",", "—", "–")) or tok in ("—", "–")
        return False

    def instead_at(self, start: int, end: int) -> bool:
        s_from, _ = self.sentence(start, end)
        return bool(re.search(r"(?<![а-яё])вместо\s+того,?\s+чтобы\s+$", self.text[max(s_from, start - 48):start]))


FOOTNOTE_MARK_RX = re.compile(
    r"\[(?:\d{1,4}(?:[ \t\u00a0]*[,;–—-][ \t\u00a0]*(?:(?:с|стр|т|ч|гл|п|ст|разд|прим|вып|кн|pp?|s)\.?[ \t\u00a0]*)?\d{1,4})*)\]$"
    r"|\[\^[A-Za-zА-Яа-яЁё0-9_-]{1,20}\]$|\[[А-ЯЁA-Z][^\]\n]{1,40}\d{4}[^\]]*\]$|\(\d{1,3}\)$", re.I)
LIST_NUM_RX = re.compile(r"\d+[.)]")


def _is_table_header_pipe(text: str, pipe_pos: int) -> bool:
    line_s = text.rfind("\n", 0, pipe_pos) + 1
    if not text[line_s:pipe_pos].strip(" \t"):
        return False
    line_e = text.find("\n", pipe_pos)
    line_e = len(text) if line_e < 0 else line_e
    line = text[line_s:line_e]
    if any(c.isdigit() for c in line):
        return False
    if line_s > 0:
        prev_line = text[text.rfind("\n", 0, line_s - 1) + 1:line_s - 1].strip()
        if prev_line.startswith("|") or prev_line.count("|") >= 2:
            return False
    if line_e < len(text):
        next_e = text.find("\n", line_e + 1)
        next_line = text[line_e + 1:len(text) if next_e < 0 else next_e]
        if TABLE_SEP_LINE_RX.match(next_line) or ("|" in next_line and any(c.isdigit() for c in next_line)):
            return True
    return len([c for c in line.strip().strip("|").split("|") if c.strip()]) >= 3


_CELL_PHRASE_RX = re.compile(r"[\w-]+[ \t\u00a0*_]+[а-яё]{2,}")


def _is_initial(text: str, pos: int) -> bool:
    i = pos - 1
    while i >= 0:
        ch = text[i]
        if ch in ",;":
            return False
        if ch == "|":
            if not text[text.rfind("\n", 0, i) + 1:i].strip(" \t") or _is_table_header_pipe(text, i):
                return True
            return bool(_CELL_PHRASE_RX.match(text[pos:pos + 40]))
        if ch == "\n" or ch in "!?…:":
            return True
        if ch == ".":
            return not ABBREV_CAP_RX.search(_norm(text[max(0, i - 24):i + 1].lower()))
        if ch in "])":
            mark = FOOTNOTE_MARK_RX.search(text[max(0, i - 64):i + 1])
            if mark:
                i -= len(mark.group())
                continue
        if (ch.isalnum() and not (ch.isdigit() and LIST_NUM_RX.match(text[i:min(pos, i + 16)]))) or ch.isalpha():
            return False
        i -= 1
    return True


ASSISTANT_UTM_SOURCES = frozenset(
    "chatgpt.com openai copilot.com perplexity.ai claude.ai gemini.google.com grok.com chat.deepseek.com deepseek.com".split())


def _is_assistant_utm(param: str) -> bool:
    key, _, value = param.partition("=")
    return key.lower() == "utm_source" and unquote(value).strip().lower() in ASSISTANT_UTM_SOURCES


def strip_utm(url: str) -> Tuple[str, int]:
    """Drop the assistant's utm_source tail, keep the author's utm tags, other parameters,
    the '?' (when something is left) and the fragment."""
    try:
        parts = urlsplit(url)
    except ValueError:  # a bracketed IPv6 host the link pattern cut short: leave it as is
        return url, 0
    if not parts.query:
        return url, 0
    # A link copied from HTML keeps "&amp;" between its parameters.
    sep = "&amp;" if "&amp;" in parts.query else "&"
    params = re.split(r"&(?:amp;)?", parts.query)
    kept = [x for x in params if not _is_assistant_utm(x)]
    if len(kept) == len(params):
        return url, 0
    return urlunsplit(parts._replace(query=sep.join(kept))), len(params) - len(kept)


def _is_emoji(ch: str) -> bool:
    cp = ord(ch)
    return (0x1F000 <= cp <= 0x1FAFF or 0x2600 <= cp <= 0x27BF or 0x2300 <= cp <= 0x23FF
            or 0x2B00 <= cp <= 0x2BFF or 0x2190 <= cp <= 0x21FF or 0x25A0 <= cp <= 0x25FF
            or cp in (0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139,
                      0x2934, 0x2935, 0x3030, 0x303D, 0x3297, 0x3299)
            or 0x1F3FB <= cp <= 0x1F3FF)


_ANY_INV_SCAN_RX = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f"
    r"\u2800\u3164\ufe00-\ufe0f\ufeff\uffa0\ufffc\U000e0000-\U000e007f\U000e0100-\U000e01ef]")


def _strip_invisibles(chunk: str, prev_ch: str = "", next_ch: str = "") -> Tuple[str, int]:
    if not _ANY_INV_SCAN_RX.search(chunk):
        return chunk, 0
    def _ignorable_ahead(cp: int) -> bool:
        return (cp in INVISIBLE_CPS or cp in SPACE_SPOOFERS or cp in (0x200D, 0x200C)
                or 0xFE00 <= cp <= 0xFE0F or 0xE0000 <= cp <= 0xE007F or 0xE0100 <= cp <= 0xE01EF)

    next_kept_pos = -1

    def _next_kept(idx: int) -> str:
        nonlocal next_kept_pos
        if next_kept_pos < idx:
            next_kept_pos = idx
            while next_kept_pos < len(chunk) and _ignorable_ahead(ord(chunk[next_kept_pos])):
                next_kept_pos += 1
        return chunk[next_kept_pos] if next_kept_pos < len(chunk) else next_ch

    out = []
    removed = 0
    in_flag = False
    for i, ch in enumerate(chunk):
        cp = ord(ch)
        if in_flag and 0xE0020 <= cp <= 0xE007F:
            out.append(ch)
            if cp == 0xE007F:
                in_flag = False
            continue
        left_c = out[-1] if out else prev_ch
        if cp in (0x1F3F4, 0x1F3F3):
            in_flag = True
        elif not (in_flag and cp == 0xFE0F and left_c and ord(left_c) in (0x1F3F4, 0x1F3F3)):
            in_flag = False
        if cp in SPACE_SPOOFERS:
            removed += 1
            if left_c and left_c not in _WS:
                right_c = _next_kept(i + 1)
                if right_c and right_c not in _WS:
                    out.append(" ")
            continue
        if (cp in INVISIBLE_CPS or 0xFE00 <= cp <= 0xFE0E
                or 0xE0000 <= cp <= 0xE007F or 0xE0100 <= cp <= 0xE01EF):
            removed += 1
            continue
        if cp == 0xFE0F:
            right_c = _next_kept(i + 1)
            if ((left_c and _is_emoji(left_c))
                    or (bool(left_c) and left_c in "0123456789#*" and right_c == "\u20e3")):
                out.append(ch)
                continue
            removed += 1
            continue
        if cp == 0x200D:
            if out:
                prev_ok = _is_emoji(out[-1]) or (out[-1] == "\ufe0f" and (
                    (len(out) >= 2 and _is_emoji(out[-2]))
                    or (len(out) == 1 and bool(prev_ch) and _is_emoji(prev_ch))
                ))
            else:
                prev_ok = bool(prev_ch) and _is_emoji(prev_ch)
            right_c = _next_kept(i + 1)
            if prev_ok and right_c and _is_emoji(right_c):
                out.append(ch)
                continue
            removed += 1
            continue
        out.append(ch)
    return "".join(out), removed


def _is_ident_char(c: str) -> bool:
    return ("a" <= c <= "z") or ("A" <= c <= "Z") or ("0" <= c <= "9") or ("а" <= c <= "я") or ("А" <= c <= "Я") or c in "_$ёЁ"


def _code_literal_spans(body: str, allow_backtick: bool) -> List[Tuple[int, int]]:
    spans: List[Tuple[int, int]] = []
    n = len(body)
    i = 0
    prev_sig = "\n"
    prev_word_start = -1
    prev_word_end = -1
    regex_fail_until = -1
    while i < n:
        ch = body[i]
        if ch in " \t\f\v":
            i += 1
            continue
        if ch in "\r\n":
            prev_sig = "\n"
            prev_word_start = prev_word_end = -1
            i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = body[i + 1]
            if nxt == "/" and (i == 0 or body[i - 1] != ":"):
                nl = body.find("\n", i + 2)
                i = n if nl < 0 else nl
                continue
            if nxt == "*":
                end_c = body.find("*/", i + 2)
                if end_c < 0:
                    break
                prev_sig = " "
                prev_word_start = prev_word_end = -1
                i = end_c + 2
                continue
        if ch in ("'", '"') and body[i:i + 3] == ch * 3:
            end_q = body.find(ch * 3, i + 3)
            if end_q >= 0:
                spans.append((i, end_q + 3))
                prev_sig = ch
                prev_word_start = prev_word_end = -1
                i = end_q + 3
            else:
                prev_sig = ch
                prev_word_start = prev_word_end = -1
                i += 3
            continue
        if ch in ("'", '"'):
            k = i + 1
            closed = False
            while k < n:
                ck = body[k]
                if ck == "\\" and k + 1 < n and body[k + 1] != "\n":
                    k += 2
                    continue
                if ck == ch:
                    closed = True
                    k += 1
                    break
                if ck in "\r\n":
                    break
                k += 1
            if closed:
                spans.append((i, k))
            prev_sig = ch
            prev_word_start = prev_word_end = -1
            i = k
            continue
        if allow_backtick and ch == "`":
            k = i + 1
            closed = False
            while k < n:
                ck = body[k]
                if ck == "\\" and k + 1 < n:
                    k += 2
                    continue
                if ck == "`":
                    closed = True
                    k += 1
                    break
                k += 1
            if closed:
                spans.append((i, k))
            prev_sig = "`"
            prev_word_start = prev_word_end = -1
            i = k
            continue
        if ch == "/" and i >= regex_fail_until:
            prev_kw = prev_word_end > prev_word_start and body[prev_word_start:prev_word_end] in _REGEX_KW
            if prev_sig in _REGEX_PREV or prev_kw:
                k = i + 1
                in_cls = False
                closed_rx = False
                while k < n:
                    ck = body[k]
                    if ck in "\r\n":
                        break
                    if ck == "\\" and k + 1 < n and body[k + 1] not in "\r\n":
                        k += 2
                        continue
                    if ck == "[":
                        in_cls = True
                    elif ck == "]" and in_cls:
                        in_cls = False
                    elif ck == "/" and not in_cls:
                        closed_rx = True
                        break
                    k += 1
                if closed_rx and k > i + 1:
                    f_end = k + 1
                    seen_f = set()
                    valid_f = True
                    while f_end < n and body[f_end] in _REGEX_FLAGS:
                        if body[f_end] in seen_f:
                            valid_f = False
                            break
                        seen_f.add(body[f_end])
                        f_end += 1
                    after_c = body[f_end] if f_end < n else ""
                    if valid_f and not (after_c and (_is_ident_char(after_c) or after_c == "/")):
                        spans.append((i, f_end))
                        prev_sig = "/"
                        prev_word_start = prev_word_end = -1
                        i = f_end
                        continue
                regex_fail_until = k
        if _is_ident_char(ch) and not ("0" <= ch <= "9"):
            ws = i
            i += 1
            while i < n and _is_ident_char(body[i]):
                i += 1
            prev_sig = body[i - 1]
            prev_word_start, prev_word_end = ws, i
            continue
        prev_sig = ch
        prev_word_start = prev_word_end = -1
        i += 1
    return spans


def _code_spans(s: str) -> List[Tuple[int, int]]:
    all_fences = _code_fence_spans(s)
    spans: List[Tuple[int, int]] = []
    skip_inline: List[Tuple[int, int]] = []
    for open_s, close_e, body_s, body_e, is_code in all_fences:
        if is_code:
            spans.append((open_s, close_e))
            skip_inline.append((open_s, close_e))
        else:
            skip_inline.append((open_s, body_s))
            skip_inline.append((body_e, close_e))
    for full_s, full_e, _, _ in _inline_code_spans(s, skip_inline):
        spans.append((full_s, full_e))
    spans.sort()
    return spans


def _strip_code_invisibles(code: str) -> Tuple[str, int]:
    if code.lstrip(" ").startswith(("```", "~~~")):
        nl = code.find("\n")
        last_nl = code.rfind("\n")
        if 0 <= nl < last_nl:
            head, body, tail, allow_bt = code[:nl + 1], code[nl + 1:last_nl], code[last_nl:], True
        else:
            head, body, tail, allow_bt = "", code, "", False
    elif code.startswith("`"):
        k = 0
        while k < len(code) and code[k] == "`":
            k += 1
        if len(code) >= 2 * k and code.endswith("`" * k):
            head, body, tail, allow_bt = code[:k], code[k:-k], code[-k:], k >= 2
        else:
            head, body, tail, allow_bt = "", code, "", False
    else:
        head, body, tail, allow_bt = "", code, "", False
    sub_parts, c_pos = [], 0
    for s, e in _code_literal_spans(body, allow_bt):
        sub_parts += [body[c_pos:s], body[s:e]]
        c_pos = e
    sub_parts.append(body[c_pos:])
    sub_parts[0] = head + sub_parts[0]
    sub_parts[-1] = sub_parts[-1] + tail
    removed = 0
    for j in range(0, len(sub_parts), 2):
        seg = sub_parts[j]
        if not seg:
            continue
        prev_c = sub_parts[j - 1][-1] if j > 0 and sub_parts[j - 1] else ""
        next_c = sub_parts[j + 1][0] if j + 1 < len(sub_parts) and sub_parts[j + 1] else ""
        seg, n = _strip_invisibles(seg, prev_c, next_c)
        sub_parts[j] = seg
        removed += n
    return "".join(sub_parts), removed


def _strip_prose_stress(s: str) -> str:
    if "\u0301" not in s:
        return s
    parts, pos = [], 0
    for a, b in _code_spans(s):
        parts += [PROSE_STRESS_RX.sub(lambda m: "" if m.group(1) else m.group(0), s[pos:a]), s[a:b]]
        pos = b
    parts.append(PROSE_STRESS_RX.sub(lambda m: "" if m.group(1) else m.group(0), s[pos:]))
    return "".join(parts)


def _strip_tracking(text: str, keep_stress: bool = False) -> str:
    def fix_url(m: "re.Match") -> str:
        url = _fact_url(m)
        return strip_utm(url)[0] + m.group()[len(url):]

    def fix_homo(m: "re.Match") -> str:
        word = m.group(1)
        return m.group(0) if word is None else unicodedata.normalize("NFC", word.translate(HOMOGLYPH_TRANS))

    # Code blocks (<30% Cyrillic) and `inline code` keep citations, links, homoglyphs and literals
    # untouched; unquoted paste invisibles and prose ``` blocks are cleaned.
    for _ in range(3):
        spans = _code_spans(text)
        parts, pos = [], 0
        for s, e in spans:
            parts += [text[pos:s], text[s:e]]
            pos = e
        parts.append(text[pos:])
        changed = False
        for i in range(1, len(parts), 2):
            parts[i], inv_c = _strip_code_invisibles(parts[i])
            if inv_c:
                changed = True
        for i in range(0, len(parts), 2):
            chunk = parts[i]
            if not chunk:
                continue
            prev_ch = parts[i - 1][-1] if i > 0 and parts[i - 1] else ""
            next_ch = parts[i + 1][0] if i + 1 < len(parts) and parts[i + 1] else ""
            for _ in range(4):
                step = 0
                for _ in range(8):
                    chunk, n = CITATION_RX.subn("", chunk)
                    n_xml = 0
                    if "<" in chunk:
                        chunk, n_xml = CITE_XML_PAIR_RX.subn(r"\1", chunk)
                    step += n + n_xml
                    if not (n or n_xml):
                        break
                if "<" in chunk:
                    chunk, n_open = CITE_XML_OPEN_RX.subn("", chunk)
                    step += n_open
                if "://" in chunk or "w." in chunk or "W." in chunk:
                    before_url = chunk
                    chunk = re.sub(URL_RX, fix_url, chunk)
                    if chunk != before_url:
                        step += 1
                chunk, inv_n = _strip_invisibles(chunk, prev_ch, next_ch)
                if step or inv_n:
                    changed = True
                if not step and not inv_n:
                    break
            if re.search(r"[А-Яа-яЁё]", chunk):
                normed = unicodedata.normalize("NFC", PROSE_HOMO_RX.sub(fix_homo, chunk))
            else:
                normed = chunk if chunk.isascii() else unicodedata.normalize("NFC", chunk)
            out_chunk = normed if keep_stress else PROSE_STRESS_RX.sub(
                lambda m: "" if m.group(1) else m.group(0), normed
            )
            if out_chunk != parts[i]:
                changed = True
            parts[i] = out_chunk
        text = "".join(parts)
        if not changed or ("`" not in text and "~" not in text):
            break
    return text
