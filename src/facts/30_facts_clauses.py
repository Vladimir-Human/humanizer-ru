

@dataclass
class Fact:
    kind: str
    value: str
    raw: str
    sent: int
    pos: int
    hedge: str = ""
    unit: str = ""
    speech: bool = False  # quote: direct speech or a quote after a colon


@dataclass
class Facts:
    items: List[Fact] = field(default_factory=list)
    sentences: List[str] = field(default_factory=list)
    starts: List[int] = field(default_factory=list)  # offset of each sentence in the text

    def of(self, kind: str) -> List[Fact]:
        return [f for f in self.items if f.kind == kind]


def clause_spans(sentence: str) -> List[Tuple[int, int]]:
    spans, start = [], 0
    for m in re.finditer(r"[;,]\s", sentence):
        spans.append((start, m.start()))
        start = m.end()
    spans.append((start, len(sentence)))
    return spans


ITEM_HEAD_RX = re.compile(r"(?:(?:[Вв]|[Вв]о|[Уу]|[Кк]|[Кк]о|[Дд]ля)\s+)?[*_«\"]*[A-ZА-ЯЁ]")
ITEM_PAD_RX = re.compile(r"[*_]*")
AND_SPLIT_RX = re.compile(r"(?<!\s)\s+и\s+")
SRC_PREP_TAIL_RX = re.compile(r"(?<![а-яё])(?:от|через)\s+[A-ZА-ЯЁ][\w.\s-]*$", re.I)
_CAP_WORD_RX = re.compile(r"[A-ZА-ЯЁ][\w-]*")
_LOWER_CYR_RX = re.compile(r"[а-яё]{2,}")


def _item_head(sentence: str, start: int, end: int, numbers) -> bool:
    part = sentence[start:min(end, start + 32)]
    if ITEM_HEAD_RX.match(part):
        return True
    return (start + len(ITEM_PAD_RX.match(part).group(0))) in numbers


def _clean_appos_head(sentence: str, a: int, b: int) -> bool:
    last_end = -1
    for m in _CAP_WORD_RX.finditer(sentence, a, b):
        last_end = m.end()
    return last_end >= 0 and _LOWER_CYR_RX.search(sentence, last_end, b) is None


def _merge_appositives(sentence: str, spans: List[Tuple[int, int]], numbers: List[int], who) -> List[Tuple[int, int]]:
    if len(spans) < 3 or not numbers:
        return spans
    nums_sorted = sorted(numbers)
    num_set = set(nums_sorted)
    has_num = lambda a, b: bisect.bisect_left(nums_sorted, b) > bisect.bisect_left(nums_sorted, a)
    slen = len(sentence)

    def _valid_mid(a: int, b: int) -> bool:
        return not has_num(a, b) and not who(a, b) and not APPOS_STOP_RX.match(_norm(sentence[a:b].lstrip().lower()))

    expanded = []
    for idx, (a, b) in enumerate(spans):
        did_split = False
        if idx + 2 < len(spans) and b < slen and sentence[b] == "," and has_num(a, b):
            m1, m2 = spans[idx + 1], spans[idx + 2]
            if (m1[1] < slen and sentence[m1[1]] == "," and _valid_mid(*m1)
                    and (has_num(*m2) or (idx + 3 < len(spans) and m2[1] < slen and sentence[m2[1]] == ","
                                         and _valid_mid(*m2) and has_num(*spans[idx + 3])))):
                last_and = None
                for am in AND_SPLIT_RX.finditer(sentence, a, b):
                    last_and = am
                if last_and is not None:
                    and_s, and_e = last_and.start(), last_and.end()
                    if (has_num(a, and_s) and not has_num(and_e, b) and _item_head(sentence, and_e, b, num_set)
                            and len(who(and_e, b)) == 1 and _clean_appos_head(sentence, and_e, b)):
                        expanded.extend(((a, and_s), (and_e, b)))
                        did_split = True
        if not did_split:
            expanded.append((a, b))

    out, i, n = [], 0, len(expanded)
    while i < n:
        merged = False
        if i + 2 < n:
            a_i, b_i = expanded[i]
            if (not has_num(a_i, b_i) and b_i < slen and sentence[b_i] == ","
                    and len(who(a_i, b_i)) == 1 and _clean_appos_head(sentence, a_i, b_i)):
                for j in (i + 2, i + 3):
                    if j >= n or not all(expanded[k][1] < slen and sentence[expanded[k][1]] == "," for k in range(i, j)):
                        break
                    if not all(_valid_mid(*expanded[k]) for k in range(i + 1, j)):
                        continue
                    a_j, b_j = expanded[j]
                    if not has_num(a_j, b_j) or APPOS_STOP_RX.match(_norm(sentence[a_j:b_j].lstrip().lower())):
                        continue
                    am = AND_SPLIT_RX.search(sentence, a_j, b_j)
                    if not who(a_j, am.start() if am else b_j):
                        out.append((a_i, b_j))
                        i = j + 1
                        merged = True
                        break
        if not merged:
            out.append(expanded[i])
            i += 1
    return out


def _split_and(sentence: str, a: int, b: int, numbers: List[int], who,
               memo: Optional[Dict[Tuple[int, int], List[Tuple[int, int]]]] = None) -> List[Tuple[int, int]]:
    if memo is not None and (a, b) in memo:
        return memo[(a, b)]
    ands = [(a + m.start(), a + m.end()) for m in AND_SPLIT_RX.finditer(sentence[a:b])]
    if not ands:
        return [(a, b)]
    nums_sorted = sorted(numbers)
    if bisect.bisect_left(nums_sorted, b) <= bisect.bisect_left(nums_sorted, a):
        return [(a, b)]
    num_set = set(nums_sorted)
    k_len = len(ands)
    starts_i = [a] + [nxt for _, nxt in ands]
    head_ok = [_item_head(sentence, nxt, b, num_set) for _, nxt in ands]
    split_choice = [None] * (k_len + 1)
    tail_who_cache = [None] * (k_len + 1)

    def get_tail_who(idx: int) -> list:
        cached = tail_who_cache[idx]
        if cached is not None:
            return cached
        if idx < k_len and tail_who_cache[idx + 1] is not None and len(tail_who_cache[idx + 1]) > 1:
            if not SRC_PREP_TAIL_RX.search(sentence[starts_i[idx]:ands[idx][0]]):
                tail_who_cache[idx] = tail_who_cache[idx + 1]
                return tail_who_cache[idx]
        got = who(starts_i[idx], b)
        tail_who_cache[idx] = got
        return got

    get_tail_who(k_len)
    valid_js_rev = []
    for i in range(k_len - 1, -1, -1):
        nxt_i = ands[i][1]
        if head_ok[i] and bisect.bisect_left(nums_sorted, b) > bisect.bisect_left(nums_sorted, nxt_i):
            if split_choice[i + 1] is not None or len(get_tail_who(i + 1)) == 1:
                valid_js_rev.append(i)
        if not valid_js_rev:
            continue
        a_i = starts_i[i]
        lo_num = bisect.bisect_left(nums_sorted, a_i)
        if lo_num >= len(nums_sorted) or nums_sorted[lo_num] >= b:
            continue
        first_num = nums_sorted[lo_num]
        max_j = valid_js_rev[0]
        if ands[max_j][0] > first_num and who(a_i, ands[max_j][0]):
            lo_v, hi_v = 0, len(valid_js_rev) - 1
            while lo_v < hi_v:
                mid_v = (lo_v + hi_v + 1) >> 1
                mj = valid_js_rev[mid_v]
                if ands[mj][0] > first_num and who(a_i, ands[mj][0]):
                    lo_v = mid_v
                else:
                    hi_v = mid_v - 1
            j = valid_js_rev[lo_v]
            mid_end = ands[j][0]
            left_who = who(a_i, mid_end)
            if len(left_who) == 1 and (split_choice[j + 1] is not None or get_tail_who(j + 1) != left_who):
                split_choice[i] = (mid_end, j + 1)
        if split_choice[i] is None:
            get_tail_who(i)

    res, cur = [], 0
    while split_choice[cur] is not None:
        mid_e, nxt_idx = split_choice[cur]
        res.append((starts_i[cur], mid_e))
        cur = nxt_idx
    res.append((starts_i[cur], b))
    if memo is not None:
        memo[(a, b)] = res
    return res


def list_clauses(sentence: str, numbers: List[int], who) -> List[Tuple[int, int]]:
    spans = _merge_appositives(sentence, clause_spans(sentence), numbers, who)
    out = []
    for a, b in spans:
        out.extend(_split_and(sentence, a, b, numbers, who))
    return out


def clause_span(sentence: str, offset: int, clauses: Optional[List[Tuple[int, int]]] = None) -> Tuple[int, int]:
    spans = clauses if clauses is not None else clause_spans(sentence)
    if spans:
        i = bisect.bisect_right(spans, (offset, 1 << 62)) - 1
        if i >= 0 and spans[i][0] <= offset < spans[i][1]:
            return spans[i]
    return 0, len(sentence)


def is_list(sentence: str, numbers: List[int], who,
            clauses: Optional[List[Tuple[int, int]]] = None) -> bool:
    spans = clauses if clauses is not None else list_clauses(sentence, numbers, who)
    nums_sorted, found = sorted(numbers), 0
    for a, b in spans:
        if bisect.bisect_left(nums_sorted, b) > bisect.bisect_left(nums_sorted, a) and len(who(a, b)) == 1:
            found += 1
            if found >= 2:
                return True
    return False


def split_sentences(text: str) -> List[Tuple[int, str]]:
    out, start = [], 0
    for m in re.finditer(r"(?<=[.!?…])\s+(?=[«\"(A-ZА-ЯЁ0-9])|\n+", text):
        if "\n" not in m.group() and m.start() > 0 and text[m.start() - 1] == ".":
            left = _norm(text[max(0, m.start() - 24):m.start()].lower())
            nxt_ch = text[m.end():m.end() + 1]
            if (nxt_ch.isdigit() and ABBREV_DIGIT_RX.search(left)) or (not nxt_ch.isdigit() and ABBREV_CAP_RX.search(left)):
                continue
        out.append((start, text[start:m.start()]))
        start = m.end()
    out.append((start, text[start:]))
    return [(s, t) for s, t in out if t.strip()]
