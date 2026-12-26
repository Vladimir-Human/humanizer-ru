

def _pair_short_dates(mine: Facts, other: Facts) -> None:
    dm, do = Counter(f.value for f in mine.of("date")), Counter(f.value for f in other.of("date"))
    if not do and not dm:
        return
    peer = {"%02d.%02d" % (int(m.group(1)), int(m.group(2)))
            for f in other.of("number") if f.unit in ("", "время")
            for m in (re.fullmatch(r"(\d{1,2})\.(\d{2})", f.raw),) if m}
    known = set(do) | (set(dm) & peer)
    if not known:
        return
    nm, no = Counter(f.value for f in mine.of("number")), Counter(f.value for f in other.of("number"))
    # Reserve actual clock-range endpoints; another occurrence can still be a calendar date.
    clocks = {f.pos: f.raw for f in mine.of("number") if f.unit == "время"}
    bounds = set()
    if len(clocks) >= 2 and any("." in raw for raw in clocks.values()):
        token, gap = r"(\d{1,2}[:.]\d{2})", rf"[{SEP}\t]+"
        for start, sent in zip(mine.starts, mine.sentences):
            for m in re.finditer(rf"\bс{gap}{token}{gap}до{gap}{token}\b", sent, re.I):
                ends = [start + m.start(k) for k in (1, 2)]
                if (all(clocks.get(p) == raw for p, raw in zip(ends, m.groups()))
                        and any(":" in raw or not _calendar_day(*map(int, raw.split("."))) for raw in m.groups())):
                    bounds.update(ends)
    items = enumerate(mine.items)
    if bounds:
        items = sorted(items, key=lambda pair: pair[1].pos in bounds)
    for i, f in items:
        if f.kind != "number" or f.unit not in ("", "время"):
            continue
        m = re.fullmatch(r"(\d{1,2})\.(\d{2})", f.raw)
        if not m:
            continue
        key = "%02d.%02d" % (int(m.group(1)), int(m.group(2)))
        if key not in known:
            continue
        pos, sent = f.pos - mine.starts[f.sent], mine.sentences[f.sent]
        left = _norm(sent[max(0, pos - 60):pos].lower())
        right = _norm(sent[pos + len(f.raw):pos + len(f.raw) + 32].lower())
        inv = re.search(r"(?:№|\bномер)[ \t\u00a0\u202f]*[\w/-]+[ \t\u00a0\u202f]+от[ \t\u00a0\u202f]+$", left)
        alt = _canon_num(f.raw)
        if (VERSION_CUE_RX.search(left) or (not inv and RATIO_CUE_RX.search(left))
                or re.search(r"\b(?:в|доля|число|значение|цена|время|таймер)[: \t\u00a0\u202f]*$", left)
                or ZONE_RX.match(right) or re.match(rf"[{SEP}]+(?:утра|дня|вечера|ночи)\b", right)
                or (dm[key] >= do[key] and (f.pos in bounds or no[f.value] >= nm[f.value]
                                            or (alt != f.value and no[alt] > nm[alt])))):
            continue
        dm[key] += 1
        nm[f.value] -= 1
        mine.items[i] = replace(f, kind="date", value=key, unit="")


def _pair_dot_decimals(mine: Facts, other: Facts) -> List[Dict]:
    def count(facts: Facts, value: str) -> int:
        return sum(1 for f in facts.items if f.kind == "number" and f.value == value)

    def stems(facts: Facts, f: Fact) -> set:
        names = {_norm(x.value.lower()) for x in facts.items if x.kind in ("name", "subject") and x.sent == f.sent}
        out = {_norm(w.lower())[:4] for w in re.findall(r"[а-яё]{4,}", facts.sentences[f.sent], re.I) if _norm(w.lower()) not in names}
        if f.hedge:
            out.add("#" + HEDGE_SAME.get(f.hedge, f.hedge))
        return out

    dots = {}
    for i, f in enumerate(mine.items):
        if f.kind == "number" and f.unit == "время" and "." in f.raw and TIME_RX.fullmatch(f.raw):
            dots.setdefault(f.value, []).append(i)
    checks = []
    for value, idxs in dots.items():
        alt = _canon_num(mine.items[idxs[0]].raw)
        n = min(count(mine, value) - count(other, value), count(other, alt) - count(mine, alt), len(idxs))
        if n <= 0:
            continue
        twin = next(f.raw for f in other.items if f.kind == "number" and f.value == alt)
        if len(idxs) > n:
            dec_stems = set().union(*(stems(other, d) for d in other.items if d.kind == "number" and d.value == alt))
            time_stems = set().union(*(stems(other, t) for t in other.items if t.kind == "number" and t.value == value))
            other_order = [f.value == alt for f in other.items if f.kind == "number" and f.value in (alt, value)]

            def rank(pair: Tuple[int, int]) -> tuple:
                k, idx = pair
                f = mine.items[idx]
                sent, off = mine.sentences[f.sent], f.pos - mine.starts[f.sent]
                before_f = _norm(sent[:off].rstrip().lower())
                after_f = _norm(sent[off + len(f.raw):].lstrip().lower())
                time_prep = bool(re.search(r"(?<![а-яё])(?:в|к|до|после|с)$", before_f) and not re.match(r"раз(?:а|у|ом|е)?(?![а-яё])", after_f))
                st = stems(mine, f)
                return (time_prep, -(len(st & dec_stems) - len(st & time_stems)), not (k < len(other_order) and other_order[k]), idx)

            chosen = [idx for _, idx in sorted(enumerate(idxs), key=rank)[:n]]
        else:
            chosen = idxs
        for i in chosen:
            f = mine.items[i]
            mine.items[i] = replace(f, value=alt, unit="")
            checks.append({"kind": "unit", "what": "число", "detail": "%s и %s сверены как одно число: проверь, что это не время" % (f.raw, twin)})
    return checks


def _service_regions(before: str, after_norm: str) -> Tuple[List[Tuple[int, ...]], ...]:
    """Removed spans, notes eligible for service dates, and offers (start, end, end of introductory words)."""
    before = _fold_spaces(before)
    seps = list(SERVICE_SEP_RX.finditer(before))
    parts, prev = [], 0
    if seps:
        for m in seps:
            parts.append((prev, m.start()))
            prev = m.end()
        parts.append((prev, len(before)))
        head_rx = SERVICE_HEAD_RX
    else:
        for m in re.finditer(r"\r?\n[ \t]*\r?\n", before):
            parts.append((prev, m.start()))
            prev = m.end()
        parts.append((prev, len(before)))
        head_rx = SERVICE_HEAD_STRICT_RX
    while len(parts) > 1 and not before[parts[-1][0]:parts[-1][1]].strip():
        parts.pop()
    spans, tails, offers = [], [], []
    if len(parts) > 1:
        body = before[parts[0][0]:parts[0][1]].strip()
        if len(body) <= 300 and "\n" not in body and head_rx.match(body) and (SERVICE_SIZE_RX.search(body) or body.rstrip("*_ ").endswith(":")):
            spans.append(parts[0])
    i = len(parts) - 1
    while i > 0:
        a, b = parts[i]
        block = before[a:b]
        body = block.strip()
        if not SERVICE_TAIL_RX.match(body.split("\n", 1)[0]):
            break
        if re.match(r"(?i)^\W*(?:если|могу)\b", body):
            # Delivering a letter is not editing it. Nor does an offer own the next clause.
            offer = SERVICE_OFFER_RX.match(block)
            if not offer or not (SERVICE_ABOUT_RX.search(offer.group(1)) or SERVICE_SIZE_RX.search(offer.group(1))):
                break
            b = a + offer.end()
            offers.append((a, b, a + offer.start(1)))
        else:
            if not SERVICE_ABOUT_RX.search(body) or (not seps and not SERVICE_FIRST_RX.search(body)):
                break
            tails.append((a, b))
        spans.append((a, b))
        i -= 1
    after_lf = _fold_spaces(after_norm).replace("\r\n", "\n")
    kept = []
    for a, b in spans:
        key = _norm(before[a:b].strip().replace("\r\n", "\n").lower())[:20]
        if key and key not in after_lf:
            kept.append((a, b))
    kept_tails = [sp for sp in tails if sp in kept]
    if len(parts) > 1:
        for pa, pb in (parts[0], parts[-1]):
            part_str = before[pa:pb]
            if ")" not in part_str:
                continue
            for pm in SERVICE_PAREN_RX.finditer(part_str):
                line_s = part_str.rfind("\n", 0, pm.start()) + 1
                line_e_pos = part_str.find("\n", pm.end())
                line_e = len(part_str) if line_e_pos < 0 else line_e_pos
                line = part_str[line_s:line_e].strip()
                is_standalone = bool(re.fullmatch(r"[*_ \t]*\([^)\n]+\)\.?[*_ \t]*", line))
                is_heading_note = (len(line) <= 160 and (line.startswith(("#", "**", "__")) or line.rstrip("*_ \t").endswith(":"))
                                   and part_str[pm.end():line_e].strip("*_ \t:\r") == "")
                if not (is_standalone or is_heading_note):
                    continue
                sa, sb = pa + pm.start(), pa + pm.end()
                if any(a <= sa and sb <= b for a, b in kept):
                    continue
                key = _norm(before[sa:sb].strip().replace("\r\n", "\n").lower())[:20]
                if key and key not in after_lf:
                    kept.append((sa, sb))
    return kept, kept_tails, [sp for sp in offers if sp[:2] in kept]


def _service_spans(before: str, after_norm: str) -> List[Tuple[int, int]]:
    return _service_regions(before, after_norm)[0]


def _is_item_verb(w: str) -> bool:
    if ITEM_COPULA_RX.match(w) or ITEM_INTRO_VERB_RX.match(w):
        return True
    if re.search(r"(?:ться|тся|лся|лась|лось|лись|ает|яет|ует|еет|ают|яют|уют|еют|йте|йтесь)$", w):
        return True
    if len(w) >= 5 and w not in ITEM_NOUN_LI and re.search(r"[аеиоуыя]ли$", w):
        return True
    return False


def _item_word_match(a: str, b: str) -> bool:
    a, b = _norm(a.lower()), _norm(b.lower())
    if a == b:
        return True
    if len(a) < 3 or len(b) < 3:
        return False
    if len(a) == 3 and len(b) == 3 and a[:2] == b[:2] and a[2] in "йяюе" and b[2] in "йяюе":
        return True
    return _same_name_case(a, b)


def _item_word_keys(w: str) -> Tuple[str, ...]:
    w = _norm(w.lower())
    n = len(w)
    if n < 3:
        return (w,)
    keys = [w]
    if n == 3 and w[2] in "йяюе":
        keys.append("#3:" + w[:2])
    for k in range(n - 1, max(2, n - 4), -1):
        if _case_tail(w[k:]):
            stem = w[:k]
            if stem not in keys:
                keys.append(stem)
    return tuple(keys)


def _bmap_cands(bmap: dict, sig: Tuple[str, ...]) -> list:
    d = len(sig)
    if d == 0 or not bmap:
        return []
    best_pos = 0
    best_cnt = -1
    best_keys: Tuple[str, ...] = ()
    for pos_idx in range(d):
        wkeys = _item_word_keys(sig[pos_idx])
        cnt = 0
        for wk in wkeys:
            lst = bmap.get((d, pos_idx, wk))
            if lst:
                cnt += len(lst)
        if cnt == 0:
            return []
        if best_cnt < 0 or cnt < best_cnt:
            best_cnt = cnt
            best_pos = pos_idx
            best_keys = wkeys
            if cnt == 1:
                break
    if len(best_keys) == 1:
        return bmap.get((d, best_pos, best_keys[0]), [])
    seen = set()
    out = []
    for wk in best_keys:
        for item in bmap.get((d, best_pos, wk), ()):
            if item not in seen:
                seen.add(item)
                out.append(item)
    return out


def _bmap_put(bmap: dict, sig: Tuple[str, ...], val) -> None:
    d = len(sig)
    for pos_idx in range(d):
        for wk in _item_word_keys(sig[pos_idx]):
            bmap.setdefault((d, pos_idx, wk), []).append(val)


def _bmap_has_sig(bmap: dict, sig: Tuple[str, ...]) -> bool:
    return any(_item_sig_match(sig, other) for other in _bmap_cands(bmap, sig))


def _bmap_add_sig(bmap: dict, sig: Tuple[str, ...]) -> None:
    _bmap_put(bmap, sig, sig)


def _item_sig_match(a: Tuple[str, ...], b: Tuple[str, ...]) -> bool:
    return len(a) == len(b) and all(_item_word_match(x, y) for x, y in zip(a, b))


ITEM_HEDGE_PREPS = ITEM_VAL_PREPS | frozenset(("через", "к", "ко", "до", "с", "со"))
_ITEM_LEFT_CLEAN_RX = re.compile(
    r"^[ \t\u00a0\u202f]*(?:>[ \t\u00a0\u202f]*)*(?:#{1,6}[ \t\u00a0\u202f]+)?(?:[-•*+—–|][ \t\u00a0\u202f]*)*"
    r"(?:\*\*|__|\*|_)?(?:\d{1,2}[.)][ \t\u00a0\u202f]+)?")
_ITEM_TOK_RX = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+(?:-[A-Za-zА-Яа-яЁё0-9]+)*")
_ITEM_SEP_RX = re.compile(r"[:—–(|]")
_ITEM_LIST_MARKER_RX = re.compile(r"^[ \t>*_]*(?:[-•*+—–|]|\d{1,2}[.)])")


def _extract_item_label(left: str, right: str, is_first_clause: bool) -> Optional[Tuple[Tuple[str, ...], str]]:
    r_check = right.split("|", 1)[0] if "|" in right else right
    rw = re.findall(r"[\w-]+", r_check)
    if len(rw) > 3:
        return None
    for w in rw:
        wn = _norm(w.lower())
        if wn in ("был", "была", "было", "были", "будет", "будут", "есть", "нет", "нельзя", "можно") or _is_item_verb(wn):
            return None
    if ":" in left:
        after_colon = left[left.find(":") + 1:]
        sub_res = _extract_item_label(after_colon, right, False)
        if sub_res is not None:
            return sub_res
    left_clean = _ITEM_LEFT_CLEAN_RX.sub("", left)
    toks = [(m.group(), _norm(m.group().lower()), m.start(), m.end())
            for m in _ITEM_TOK_RX.finditer(left_clean)
            if not m.group().isdigit()]
    if not toks:
        return None
    # Strip trailing hedge preposition (e.g. «минимум за», «не более чем через») when no sep follows.
    if len(toks) > 2 and toks[-1][1] in ITEM_HEDGE_PREPS and not _ITEM_SEP_RX.search(left_clean[toks[-1][3]:]):
        pre_toks = toks[:-1]
        if pre_toks[-1][1] == "чем" or any(
            len(pre_toks) > len(hp) and tuple(t[1] for t in pre_toks[-len(hp):]) == hp for hp in HEDGE_TOK_PARTS
        ):
            toks = pre_toks
    if len(toks) > 1 and toks[-1][1] == "чем":
        toks = toks[:-1]
    for hp in HEDGE_TOK_PARTS:
        if len(toks) > len(hp) and tuple(t[1] for t in toks[-len(hp):]) == hp:
            toks = toks[:-len(hp)]
            break
    last_raw, last_norm, last_s, last_e = toks[-1]
    has_sep = bool(_ITEM_SEP_RX.search(left_clean[last_e:]))
    is_quoted = last_s > 0 and left_clean[last_s - 1] in "«„“\"'`"
    after_cls = len(toks) >= 2 and any(toks[-2][1].startswith(c) for c in ITEM_CLASSIFIERS)
    if last_norm in ITEM_BAD_NUM_PREPS and not (has_sep or is_quoted or last_raw[0].isupper() or after_cls):
        return None
    if len(toks) > 1 and toks[-1][1] in ITEM_VAL_PREPS and not _ITEM_SEP_RX.search(left_clean[toks[-1][3]:]):
        toks = toks[:-1]
    if len(toks) > 1 and ITEM_COPULA_RX.match(toks[-1][1]):
        toks = toks[:-1]
    while len(toks) > 1:
        if len(toks) > 2 and (toks[0][1], toks[1][1]) in (("при", "этом"), ("тогда", "как"), ("кроме", "того")):
            toks = toks[2:]
        elif len(toks) > 3 and (toks[0][1], toks[1][1], toks[2][1]) == ("в", "том", "числе"):
            toks = toks[3:]
        elif toks[0][1] in ("и", "а", "но", "да", "или", "либо", "также", "тоже", "причем",
                            "зато", "однако", "еще", "уже", "только", "лишь", "даже", "например",
                            "хотя", "если", "ведь"):
            toks = toks[1:]
        else:
            break
    if is_first_clause:
        intro_at = -1
        for k in range(len(toks) - 1):
            if ITEM_INTRO_VERB_RX.match(toks[k][1]):
                intro_at = k
        if intro_at >= 0:
            toks = toks[intro_at + 1:]
        if len(toks) > 2 and toks[0][1] in ("в", "во", "на", "по") and toks[1][1] in ITEM_LEAD_LOCATIVES:
            toks = toks[2:]
    while len(toks) > 1 and toks[0][1] in ITEM_LEAD_PREPS:
        toks = toks[1:]
    if any(toks[k][1] in ("и", "или", "либо", "да") for k in range(1, len(toks) - 1)):
        return None
    content = [t for t in toks if t[1] not in ITEM_STOP and t[1] not in WORD_NUM
               and t[1] not in ONE_FORMS and t[1] not in SCALE]
    if not (1 <= len(content) <= 3):
        return None
    if any(_is_item_verb(t[1]) for t in content):
        return None
    if len(content) == 1 and len(content[0][1]) < 2 and not content[0][0][0].isupper():
        return None
    if len(content) >= 2 and any(content[0][1].startswith(c) for c in ITEM_CLASSIFIERS):
        content = content[1:]
    sig = tuple(t[1] for t in content)
    return sig, " ".join(sig)


def _collect_item_data(facts: Facts, full_text: str):
    """Extract enumeration groups (2+ parallel item-number clauses in one sentence or list block)
    and all individual item-number clauses of `facts`."""
    nums_by_sent: Dict[int, List[Fact]] = {}
    for n in facts.of("number"):
        nums_by_sent.setdefault(n.sent, []).append(n)
    for s_list in nums_by_sent.values():
        if len(s_list) > 1:
            s_list.sort(key=lambda x: x.pos)

    def clause_item(sent: str, s0: int, a: int, b: int, s_nums: List[Fact], s_rels: List[int], is_first: bool):
        lo = bisect.bisect_left(s_rels, a)
        hi = bisect.bisect_left(s_rels, b)
        if hi - lo != 1:
            return None
        nf = s_nums[lo]
        ns = s_rels[lo]
        ne = ns + len(nf.raw)
        got = _extract_item_label(sent[a:ns], sent[ne:b], is_first)
        if got is None:
            return None
        return (got[0], got[1], nf)

    def split_item_and(sent: str, s0: int, c_a: int, c_b: int, s_nums: List[Fact], s_rels: List[int], is_first: bool):
        lo_all = bisect.bisect_left(s_rels, c_a)
        hi_all = bisect.bisect_left(s_rels, c_b)
        if hi_all - lo_all == 0:
            return []
        if hi_all - lo_all == 1:
            one = clause_item(sent, s0, c_a, c_b, s_nums, s_rels, is_first)
            return [one] if one is not None else []
        ands = [(c_a + m.start(), c_a + m.end()) for m in AND_SPLIT_RX.finditer(sent[c_a:c_b])]
        if not ands:
            return []
        and_ends = [m_end for m_end, _ in ands]
        k_len = len(ands)
        starts_i = [c_a] + [nxt for _, nxt in ands]
        dp_head: List[Optional[tuple]] = [None] * (k_len + 1)
        dp_next: List[int] = [-1] * (k_len + 1)
        dp_bmap: List[Optional[dict]] = [None] * (k_len + 1)
        dp_used: List[bool] = [False] * (k_len + 1)

        one_tail = clause_item(sent, s0, starts_i[k_len], c_b, s_nums, s_rels, False)
        if one_tail is not None:
            dp_head[k_len] = one_tail
            bmap_t: Dict[Tuple[int, str], List[Tuple[str, ...]]] = {}
            _bmap_add_sig(bmap_t, one_tail[0])
            dp_bmap[k_len] = bmap_t

        for i in range(k_len - 1, -1, -1):
            a_i = starts_i[i]
            cur_first = is_first if i == 0 else False
            lo_i = bisect.bisect_left(s_rels, a_i)
            cnt_rem = hi_all - lo_i
            if cnt_rem <= 0:
                continue
            if cnt_rem == 1:
                one_i = clause_item(sent, s0, a_i, c_b, s_nums, s_rels, cur_first)
                if one_i is not None:
                    dp_head[i] = one_i
                    bmap_i: Dict[Tuple[int, str], List[Tuple[str, ...]]] = {}
                    _bmap_add_sig(bmap_i, one_i[0])
                    dp_bmap[i] = bmap_i
                continue
            first_num_pos = s_rels[lo_i]
            second_num_pos = s_rels[lo_i + 1]
            j = max(i, bisect.bisect_right(and_ends, first_num_pos))
            while j < k_len and and_ends[j] <= second_num_pos:
                if dp_head[j + 1] is not None:
                    left_it = clause_item(sent, s0, a_i, and_ends[j], s_nums, s_rels, cur_first)
                    if left_it is not None and not _bmap_has_sig(dp_bmap[j + 1], left_it[0]):
                        dp_head[i] = left_it
                        dp_next[i] = j + 1
                        if not dp_used[j + 1]:
                            dp_used[j + 1] = True
                            bmap_cur = dp_bmap[j + 1]
                        else:
                            bmap_cur = {k: list(v) for k, v in dp_bmap[j + 1].items()}
                        _bmap_add_sig(bmap_cur, left_it[0])
                        dp_bmap[i] = bmap_cur
                        break
                j += 1

        if dp_head[0] is None:
            return []
        res = []
        cur = 0
        while cur >= 0 and dp_head[cur] is not None:
            res.append(dp_head[cur])
            cur = dp_next[cur]
        return res

    def make_group(raw_items: list):
        if len(raw_items) < 2:
            return None
        shared: List[str] = []
        if all(len(it[0]) >= 2 for it in raw_items):
            for tok in raw_items[0][0]:
                if all(any(_item_word_match(tok, w) for w in it[0]) for it in raw_items[1:]):
                    shared.append(tok)
        reduced = []
        for sig, disp, nf in raw_items:
            if shared:
                rem = tuple(w for w in sig if not any(_item_word_match(w, sh) for sh in shared))
                if rem:
                    sig, disp = rem, " ".join(rem)
            reduced.append((sig, disp, nf))
        # Drop signatures that appear twice in the same group with different values.
        vals_by_sig: Dict[Tuple[str, ...], set] = {}
        for sig, _, nf in reduced:
            vals_by_sig.setdefault(sig, set()).add(nf.value)
        uniq_sigs = list(vals_by_sig.keys())
        red_bmap: dict = {}
        for u_i, usig in enumerate(uniq_sigs):
            _bmap_put(red_bmap, usig, u_i)
        bad_sigs = set()
        for u_i, usig in enumerate(uniq_sigs):
            uvals = vals_by_sig[usig]
            if len(uvals) > 1 or any(
                u_j != u_i and vals_by_sig[uniq_sigs[u_j]] != uvals and _item_sig_match(usig, uniq_sigs[u_j])
                for u_j in _bmap_cands(red_bmap, usig)
            ):
                bad_sigs.add(usig)
        clean = [it for it in reduced if it[0] not in bad_sigs]
        if len(clean) < 2:
            return None
        first_sig = clean[0][0]
        if not any(sig != first_sig and not _item_sig_match(first_sig, sig) for sig, _, _ in clean[1:]):
            return None
        return (clean, tuple(shared))

    groups = []
    all_items = []
    single_run = []

    def flush_run():
        nonlocal single_run
        if len(single_run) >= 2:
            grp = make_group([it for _, it in single_run])
            if grp is not None:
                groups.append(grp)
        single_run = []

    for s_idx, sent in enumerate(facts.sentences):
        s0 = facts.starts[s_idx]
        s_nums = nums_by_sent.get(s_idx, [])
        if not s_nums:
            if not re.match(r"^[ \t|:-]+$", sent):
                flush_run()
            continue
        s_rels = [n.pos - s0 for n in s_nums]
        c_spans = clause_spans(sent)
        sent_items = []
        all_valid = True
        for c_idx, (a, b) in enumerate(c_spans):
            got_list = split_item_and(sent, s0, a, b, s_nums, s_rels, c_idx == 0)
            if not got_list and c_idx == 0 and ":" in sent[a:b]:
                col = sent.find(":", a, b)
                if bisect.bisect_left(s_rels, col) > bisect.bisect_left(s_rels, a) and \
                        bisect.bisect_left(s_rels, b) > bisect.bisect_left(s_rels, col + 1):
                    got_list = split_item_and(sent, s0, col + 1, b, s_nums, s_rels, False)
            if got_list:
                sent_items.extend(got_list)
            elif bisect.bisect_left(s_rels, b) > bisect.bisect_left(s_rels, a):
                all_valid = False
        all_items.extend(sent_items)
        if len(sent_items) >= 2 and all_valid:
            flush_run()
            grp = make_group(sent_items)
            if grp is not None:
                groups.append(grp)
        elif len(s_nums) == 1 and len(sent_items) == 1:
            if single_run:
                prev_idx = single_run[-1][0]
                prev_end = facts.starts[prev_idx] + len(facts.sentences[prev_idx])
                gap_txt = full_text[prev_end:s0]
                both_markers = bool(_ITEM_LIST_MARKER_RX.match(facts.sentences[prev_idx]) and _ITEM_LIST_MARKER_RX.match(sent))
                if re.search(r"\r?\n[ \t]*\r?\n", gap_txt) and not both_markers:
                    flush_run()
            single_run.append((s_idx, sent_items[0]))
        else:
            flush_run()
    flush_run()
    return groups, all_items


def _item_swap_errors(fb: Facts, fa: Facts, before: str, after: str, swapped_pos: set) -> List[Dict]:
    src_groups, src_all = _collect_item_data(fb, before)
    if not src_groups:
        return []
    edit_groups, edit_all = _collect_item_data(fa, after)
    if not edit_all:
        return []
    edit_shared_all: List[str] = []
    for _, sh in edit_groups:
        for w in sh:
            if not any(_item_word_match(w, x) for x in edit_shared_all):
                edit_shared_all.append(w)

    def reduce_sig(sig: Tuple[str, ...], disp: str, drop: List[str]) -> Tuple[Tuple[str, ...], str]:
        if drop and len(sig) >= 2:
            rem = tuple(w for w in sig if not any(_item_word_match(w, d) for d in drop))
            if rem:
                return rem, " ".join(rem)
        return sig, disp

    drop_cache: Dict[Tuple[str, ...], tuple] = {}

    def get_drop_index(drop: List[str]):
        dkey = tuple(drop)
        got = drop_cache.get(dkey)
        if got is not None:
            return got
        red_edit = [(reduce_sig(sig, disp, drop)[0], reduce_sig(sig, disp, drop)[1], nf)
                    for sig, disp, nf in edit_all]
        edit_idx_by_exact: Dict[Tuple[str, ...], List[int]] = {}
        edit_vals_by_exact: Dict[Tuple[str, ...], set] = {}
        for e_i, (esig, _, enf) in enumerate(red_edit):
            edit_idx_by_exact.setdefault(esig, []).append(e_i)
            edit_vals_by_exact.setdefault(esig, set()).add(enf.value)
        uniq_esigs = list(edit_idx_by_exact.keys())
        e_bmap: dict = {}
        for ue_i, esig in enumerate(uniq_esigs):
            _bmap_put(e_bmap, esig, ue_i)

        src_vals_exact: Dict[Tuple[str, ...], set] = {}
        for sig, disp, nf in src_all:
            ssig = reduce_sig(sig, disp, drop)[0]
            src_vals_exact.setdefault(ssig, set()).add(nf.value)
        uniq_ssigs = list(src_vals_exact.keys())
        s_bmap: dict = {}
        for us_i, ssig in enumerate(uniq_ssigs):
            _bmap_put(s_bmap, ssig, us_i)

        sig_lookup: Dict[Tuple[str, ...], Tuple[List[int], set, set]] = {}
        got = (red_edit, uniq_esigs, edit_idx_by_exact, edit_vals_by_exact, e_bmap,
               uniq_ssigs, src_vals_exact, s_bmap, sig_lookup)
        drop_cache[dkey] = got
        return got

    out: List[Dict] = []
    for g_items, g_shared in src_groups:
        cand_drop = list(g_shared)
        for w in edit_shared_all:
            if not any(_item_word_match(w, x) for x in cand_drop):
                cand_drop.append(w)
        if len(cand_drop) > len(g_shared):
            reduced_g = [(reduce_sig(sig, disp, cand_drop)[0], reduce_sig(sig, disp, cand_drop)[1], nf)
                         for sig, disp, nf in g_items]
            # Only use cand_drop if it keeps distinct source items distinct.
            rg_bmap: dict = {}
            seen_rg_pairs = set()
            clashed_drop = False
            for i, (rsig, _, _) in enumerate(reduced_g):
                pair_key = (g_items[i][0], rsig)
                if pair_key in seen_rg_pairs:
                    continue
                for j in _bmap_cands(rg_bmap, rsig):
                    if not _item_sig_match(g_items[i][0], g_items[j][0]) and _item_sig_match(rsig, reduced_g[j][0]):
                        clashed_drop = True
                        break
                if clashed_drop:
                    cand_drop = list(g_shared)
                    reduced_g = [(sig, disp, nf) for sig, disp, nf in g_items]
                    break
                seen_rg_pairs.add(pair_key)
                _bmap_put(rg_bmap, rsig, i)
        else:
            reduced_g = [(sig, disp, nf) for sig, disp, nf in g_items]
        # Merge identical item signatures within g_items that share one value.
        entries: List[Tuple[Tuple[str, ...], str, str]] = []
        ent_bmap: dict = {}
        seen_ent_exact = set()
        for sig, disp, nf in reduced_g:
            ekey = (sig, nf.value)
            if ekey in seen_ent_exact:
                continue
            seen_ent_exact.add(ekey)
            if any(entries[e_idx][2] == nf.value and _item_sig_match(sig, entries[e_idx][0])
                   for e_idx in _bmap_cands(ent_bmap, sig)):
                continue
            e_new = len(entries)
            entries.append((sig, disp, nf.value))
            _bmap_put(ent_bmap, sig, e_new)
        if len(entries) < 2:
            continue
        (red_edit, uniq_esigs, edit_idx_by_exact, edit_vals_by_exact, e_bmap,
         uniq_ssigs, src_vals_exact, s_bmap, sig_lookup) = get_drop_index(cand_drop)

        matched_ues_by_u: List[List[int]] = []
        edit_vals_by_u: List[set] = []
        src_vals_by_u: List[set] = []
        for sig_u, _, val_u in entries:
            cached = sig_lookup.get(sig_u)
            if cached is None:
                m_ues = [ue_i for ue_i in _bmap_cands(e_bmap, sig_u) if _item_sig_match(sig_u, uniq_esigs[ue_i])]
                e_vals: set = set()
                for ue_i in m_ues:
                    e_vals.update(edit_vals_by_exact[uniq_esigs[ue_i]])
                s_base: set = set()
                for us_i in _bmap_cands(s_bmap, sig_u):
                    if _item_sig_match(sig_u, uniq_ssigs[us_i]):
                        s_base.update(src_vals_exact[uniq_ssigs[us_i]])
                cached = (m_ues, e_vals, s_base)
                sig_lookup[sig_u] = cached
            m_ues, e_vals, s_base = cached
            matched_ues_by_u.append(m_ues)
            edit_vals_by_u.append(e_vals)
            src_vals_by_u.append(s_base if val_u in s_base else (s_base | {val_u}))

        donors_by_val: Dict[str, List[int]] = {}
        for v_idx, (_, _, val_v) in enumerate(entries):
            if val_v not in edit_vals_by_u[v_idx]:
                donors_by_val.setdefault(val_v, []).append(v_idx)
        if not donors_by_val:
            continue

        rebound: Dict[int, List[Tuple[str, Fact, List[str]]]] = {}
        for u_idx, (sig_u, disp_u, val_u) in enumerate(entries):
            if not edit_vals_by_u[u_idx] or val_u in edit_vals_by_u[u_idx]:
                continue
            cand_e_indices: List[int] = []
            for ue_i in matched_ues_by_u[u_idx]:
                cand_e_indices.extend(edit_idx_by_exact[uniq_esigs[ue_i]])
            if len(matched_ues_by_u[u_idx]) > 1:
                cand_e_indices.sort()
            hits_u = []
            for e_i in cand_e_indices:
                _, edisp, enf = red_edit[e_i]
                if enf.value in src_vals_by_u[u_idx]:
                    continue
                donors = [entries[v_idx][1] for v_idx in donors_by_val.get(enf.value, ()) if v_idx != u_idx]
                if donors:
                    hits_u.append((edisp, enf, donors))
            if hits_u:
                rebound[u_idx] = hits_u
        if len(rebound) < 2:
            continue
        ordered_hits = []
        for hits_u in rebound.values():
            for edisp, enf, donors in hits_u:
                ordered_hits.append((enf.pos, edisp, enf, donors))
        ordered_hits.sort(key=lambda x: x[0])
        for pos, edisp, enf, donors in ordered_hits:
            if pos in swapped_pos:
                continue
            swapped_pos.add(pos)
            out.append({
                "kind": "swap", "what": "привязка",
                "detail": "%s в исходнике относится к «%s», в правке стоит рядом с «%s»" % (
                    enf.raw, "/".join(sorted(set(donors))), edisp
                ),
            })
    return out


# START_BLOCK_LOCAL_LINKS
# START_CONTRACT: _link_changes
# PURPOSE: Ignore reordering and cancel repeated intact links before pairing residuals.
# INPUTS: Two streams of (anchor, value, original evidence), in text order.
# OUTPUTS: Only unambiguous one-to-one changes, including their multiplicity.
# SIDE_EFFECTS: none.
# END_CONTRACT: _link_changes
def _link_changes(before, after):
    def index(rows):
        groups = {}
        for key, value, raw in rows:
            group = groups.setdefault(key, {})
            entry = group.setdefault(value, [0, raw])
            entry[0] += 1
        return groups

    def residual(group, other):
        found = None
        for value, (count, raw) in group.items():
            n = count - other.get(value, (0,))[0]
            if n > 0:
                if found:
                    return None
                found = value, raw, n
        return found

    left, right = index(before), index(after)
    for key, group in left.items():
        if key in right:
            old, new = residual(group, right[key]), residual(right[key], group)
            if old and new and old[2] == new[2]:
                yield key, old[0], new[0], old[1], new[1], old[2]


_MODES = {word: mode for mode, forms in (
    ("allow", "можно вправе разрешен разрешено разрешена разрешены разрешается допускается"),
    ("can", "может могут можете можем могу"),
    ("advise", "рекомендуем рекомендуют рекомендуется рекомендовано советуем советуют"),
    ("require", "надо нужно необходимо требуется должен должна должны должно обязан обязана обязаны обязано "
                "обязателен обязательна обязательно обязательны"),
    ("ban", "нельзя запрещен запрещена запрещено запрещены запрещается"),
) for word in forms.split()}
_MODES["по желанию"] = "allow"
_ACTION_NOUNS = {"оплата": "оплатить", "возврат": "вернуть", "доставка": "доставить", "обмен": "обменять",
                 "вход": "войти", "проезд": "проехать", "проверка": "проверить", "отправка": "отправить"}
_INFINITIVE = re.compile(r"[а-я]{2,}(?:ть|ти|чь)(?:ся|сь)?")
_LINK_SPLIT = re.compile(r"[;:!?…\r\n]|[.,](?!\d)|(?<!\d)[.,]|\b(?:и|а|но|или)\b", re.I)
_LINK_WORDS = re.compile(r"(?:по желанию|вряд ли)\b|\d+(?:[.,]\d+)*|\w+(?:-\w+)*|[%₽$€+−]")
_LINK_LABELS = {"mode": "степень обязательности", "scope": "ограничение", "doubt": "уверенность", "polarity": "отрицание",
                "command": "усиление повелительной формы", "trend": "направление изменения",
                "venue": "открытие или закрытие"}
_LINK_KINDS = {"trend": "direction", "venue": "direction", "polarity": "inverted"}


def _modal_link(words):
    cues = [i for i, w in enumerate(words) if w in _MODES]
    if len(cues) != 1 or "ли" in words:
        return None
    i = cues[0]
    cue, rest = words[i], words[:i] + words[i + 1:]
    verbs = [w for w in rest if _INFINITIVE.fullmatch(w)]
    if not verbs:
        # Use an action noun only when no other predicate competes.
        verbs = [w for w in rest if w in _ACTION_NOUNS or w.endswith(("ние", "ция"))]
        if len(verbs) != 1:
            return None
        rest[rest.index(verbs[0])] = _ACTION_NOUNS.get(verbs[0], verbs[0])
    # Keep word order when several forms could be verbs (e.g. «печать»).
    key = tuple(sorted(rest)) if len(verbs) == 1 else ("", *rest)
    # Keep «не» and its scope: «не обязан платить» differs from «обязан не платить».
    mode = _MODES[cue]
    counted = "может" if cue == "можно" or mode == "can" else ""
    if i and words[i - 1] == "не":
        mode = "not-" + mode
    return key, (mode, counted)


_METRICS = frozenset("цена цены стоимость спрос выручка доход доходы расход расходы прибыль продажи доля "
                     "ставка ставки объем количество число уровень курс тариф тарифы затраты показатель".split())
_TREND = re.compile(
    r"((?:вы|под)?рос(?:л[аои])?|(?:вы)?раст(?:ет|ут)|(?:повысил|увеличил|поднял)[аои]?(?:ся|сь)?)|"
    r"упал[аои]?|пада(?:ет|ют)|упад(?:ет|ут)|(?:снизи|уменьши|сократи|понизи)л[аои]?(?:ся|сь)?")
_VENUES = frozenset("точку точка магазин офис склад филиал отделение кафе кассу касса пункт центр зал "
                    "ресторан завод школу школа музей станцию станция".split())
_OPEN_CLOSE = re.compile(r"(от|за)кр(?:ы(?:ть|л[аои]?|т[аоы]?|ва(?:ем|ет|ют|ю|ть|л[аои]?))|о(?:ет|ем|ют|ю|йте))(?:ся|сь)?")


def _venue_object(words, verb, place):
    # A shop can open an account. Require an adjacent object, fronted accusative or clear venue state.
    if place + 1 < len(words) and words[place + 1] in ("меню", "доступа", "зрения", "договора"):
        return False
    if verb < place:
        return place == verb + 1 or (place == verb + 2 and words[verb + 1].endswith(("ый", "ий", "ой", "ую", "юю", "ое", "ее")))
    return (verb == place + 1 or (verb == place + 2 and words[place + 1] == "мы")) and (
        words[place].endswith("у") or bool(re.search(r"(?:ыт[аоы]?|ся|сь|ли|ют|ем)$", words[verb])))


def _direction_links(words):
    if any(w in NEG_WORDS or w == "ли" for w in words):
        return
    # Bind the metric to ordered bounds and units, not just digits.
    if (sum(w in _METRICS for w in words) == 1 and
            any(w[:1].isdecimal() and p in ("на", "с", "со", "до", "в", "от") for p, w in zip(words, words[1:]))):
        hits = [(i, m) for i, w in enumerate(words) if (m := _TREND.fullmatch(w))]
        if len(hits) == 1:
            i, m = hits[0]
            yield ("trend", tuple(words[:i] + words[i + 1:])), ("up" if m.group(1) else "down", "")
    # «Открыть глаза», «закрыть вопрос» and bank accounts are not premises.
    venues = [i for i, w in enumerate(words) if w in _VENUES]
    if len(venues) == 1:
        hits = [(i, m) for i, w in enumerate(words) if (m := _OPEN_CLOSE.fullmatch(w))]
        if len(hits) == 1 and _venue_object(words, hits[0][0], venues[0]):
            i, m = hits[0]
            yield ("venue", tuple(words[:i] + words[i + 1:])), (m.group(1), "")


def _clause_links(text, flags, shared_neg):
    for part in _LINK_SPLIT.split(text):
        raw = part.strip()
        if not raw:
            continue
        words = _LINK_WORDS.findall(" ".join(_norm(raw.lower()).split()))
        link = _modal_link(words)
        if link and ("ban" in flags or "нельзя" not in words):
            yield ("mode", link[0]), link[1], raw
        if shared_neg and not link and "ли" not in words:
            hits = [i for i, w in enumerate(words) if w in shared_neg]
            if len(hits) == 1:
                i = hits[0]
                neg = i > 0 and words[i - 1] == "не"
                if words.count("не") == int(neg) and len(words) > 1 + neg:
                    rest = words[:i - 1] + words[i:] if neg else words
                    yield ("polarity", tuple(sorted(rest))), (neg, ""), raw
        if "scope" in flags:
            marks = [i for i, w in enumerate(words) if w in ("только", "лишь")]
            if not marks:
                yield ("scope", tuple(sorted(words))), ("", ""), raw
            elif len(marks) == 1:
                i = marks[0]
                if i and words[i - 1] == "не":
                    yield ("scope", tuple(sorted(words[:i - 1] + words[i + 1:]))), ("", ""), raw
                elif i + 1 < len(words) and words[i + 1] != "что" and not (i and words[i - 1] == "как"):
                    n = 2 if words[i + 1] in ITEM_LEAD_PREPS else 1
                    focus = " ".join(words[i + 1:i + 1 + n])
                    yield ("scope", tuple(sorted(words[:i] + words[i + 1:]))), (focus, "только"), raw
        if ("command" in flags and not any(w in ("не", "вы", "ли", "если") for w in words)
                and sum(bool(re.fullmatch(r"[а-я]{2,}[ийь]те", w)) for j, w in enumerate(words)
                        if not j or words[j - 1] not in ITEM_LEAD_PREPS) == 1):
            rest = [w for w in words if w != "обязательно"]
            yield ("command", tuple(sorted(rest))), (len(rest) != len(words), ""), raw
        if "doubt" in flags and any(re.fullmatch(r"[а-я]{3,}[еиуюая]т(?:ся)?", w) for w in words):
            rest = [w for w in words if w != "вряд ли"]
            yield ("doubt", tuple(sorted(rest))), (len(rest) != len(words), ""), raw
        for key, value in _direction_links(words):
            yield key, value, raw


def _local_checks(before: str, after: str, fb: Facts, fa: Facts):
    # A repeated negated verb can mask a changed argument; flag it locally, once.
    def negated(facts):
        return {f.value for f in facts.of("negation") if f.hedge == "не" and f.unit != "polar_li"
                and re.fullmatch(r"[а-я]+(?:л[аои]?|[еиуюая]т|[еи]м)(?:ся|сь)?", f.value)}

    # Consume only matched cues; a separate lost «может» still counts.
    used_b, used_a, changes = Counter(), Counter(), {}
    if before != after:
        flags = {topic for topic, rx in (("scope", r"только|лишь"), ("doubt", "вряд"), ("command", "обязательно"))
                 if re.search(rx, before, re.I) or re.search(rx, after, re.I)}
        # Check a surviving «нельзя» for rebinding; negation checks cover its loss.
        if re.search(r"\bнельзя\b", after, re.I):
            flags.add("ban")
        shared_neg = negated(fb) & negated(fa)
        rows = _link_changes(_clause_links(before, flags, shared_neg), _clause_links(after, flags, shared_neg))
        for (topic, _), old, new, src, edit, n in rows:
            if topic == "mode" and {old[0], new[0]} == {"can", "allow"}:
                continue  # ability vs permission is ambiguous; keep the generic check
            used_b[old[1]] += n
            used_a[new[1]] += n
            if old[0] != new[0]:
                changes.setdefault(topic, []).append("«%s» → «%s»" % (src, edit))
    items = [{"kind": _LINK_KINDS.get(k, "modality"),
              "what": _LINK_LABELS[k], "detail": "; ".join(parts)} for k, parts in changes.items()]
    return items, used_b, used_a


def _additive_pairs(src: str, dst: str) -> int:
    forms = Counter()
    for m in re.finditer(r"\bне\s+только\s+([^,;.!?\n]{1,120}),\s*но\s+и(?=\s+(\w+(?:-\w+)*))", src):
        left = m.group(1).split()
        if left:
            form = r"\s+".join(map(re.escape, left + ["и", m.group(2)]))
            forms[r"(?<!\w)" + form + r"(?![\w-])"] += 1
    # An existing plain phrase is not evidence that another clause survived.
    return sum(min(n, max(0, len(re.findall(rx, dst)) - len(re.findall(rx, src)))) for rx, n in forms.items())
# END_BLOCK_LOCAL_LINKS


# START_BLOCK_IDENTITY_LINKS
_PERSON_PART = re.compile(r"[А-ЯЁ][а-яё]+(?:-[А-ЯЁ][а-яё]+)?")
_LETTER_LABEL = re.compile(r"\b(?:план|вариант|пункт|раздел|приложение|группа|класс|корпус|тип|схема)\s+$", re.I)


@dataclass
class _PersonGroup:
    key: Tuple[str, ...]  # given name (or initials) first; empty for an ambiguous group
    raw: str
    parts: List[Fact]


def _name_with_initials(text: str, pos: int, word: str) -> str:
    # Initials can cross sentence splits. Keep the surname as anchor; report the full name.
    if not _PERSON_PART.fullmatch(word):
        return ""
    surname = re.search(r"(?:ов|ев|ёв|ин|ын|ский|ская|енко)[ауы]?$", word)
    m = re.search(r"(?<![\w-])(?:[А-ЯЁ]\.[ \t\u00a0\u202f]{0,4}){1,2}$(?!\n)", text[max(0, pos - 16):pos])
    if m:
        start = pos - len(m.group())
        if m.group().count(".") == 2 or (surname and not _LETTER_LABEL.search(text[max(0, start - 24):start])):
            return m.group() + word
    if surname:
        end = pos + len(word)
        m = re.match(r"[ \t\u00a0\u202f]{1,4}[А-ЯЁ]\.[ \t\u00a0\u202f]{0,4}[А-ЯЁ]\.(?!\w|[ \t\u00a0\u202f]*[А-ЯЁ])",
                     text[end:end + 20])
        if m:
            return word + m.group()
    return ""


def _person_groups(facts: Facts, text: str) -> List[_PersonGroup]:
    # Unknown capitalized groups compete for dates, not person IDs. Keep name roles distinct.
    groups = []
    for f in facts.of("name"):
        if groups:
            prev = groups[-1][-1]
            if f.sent == prev.sent and text[prev.pos + len(prev.raw):f.pos].isspace():
                groups[-1].append(f)
                continue
        groups.append([f])
    people = []
    for group in groups:
        first, last = group[0], group[-1]
        full = _name_with_initials(text, first.pos, first.raw) if len(group) == 1 else ""
        raw = full or text[first.pos:last.pos + len(last.raw)]
        key = tuple(_norm(n.raw.lower()) for n in group)
        if full:
            key = (_norm("".join(re.findall(r"[А-ЯЁ]\.", full)).lower()), key[0])
        elif len(group) > 3 or not all(_PERSON_PART.fullmatch(n.raw) for n in group):
            key = ()
        elif len(group) == 2 and key[1] in FIRST_NAME_FORMS and re.fullmatch(r"[а-я]{3,}[ое]в(?:[ау]|ым|ой)?", key[0]):
            # Derived surnames occur in FIRST_NAME_FORMS and can precede given names.
            key = key[::-1]
        elif (key[0] not in FIRST_NAME_FORMS or (len(group) > 1 and last.raw in FIRST_NAMES)
              or (len(group) == 3 and not re.search(r"(?:ич|вна|ична)$", key[1]))):
            key = ()
        people.append(_PersonGroup(key, raw, group))
    return people


def _same_key(a, b) -> bool:
    return len(a) == len(b) and ("." in a[0]) == ("." in b[0]) and all(_same_name_case_fleeting(x, y) for x, y in zip(a, b))


def _changed_person(left, right):
    a, b = [p for p in left if p.key], [p for p in right if p.key]
    if len(a) > 1 or len(b) > 1:
        a, b = ([p for p in a if not any(_same_key(p.key, q.key) for q in b)],
                [q for q in b if not any(_same_key(p.key, q.key) for p in a)])
    if len(a) != 1 or len(b) != 1:
        return None
    src, edit = a[0].key, b[0].key
    if min(len(src), len(edit)) < 2:
        return None
    if len(src) != len(edit) or ("." in src[0]) != ("." in edit[0]):
        return None if _same_name_case_fleeting(src[-1], edit[-1]) else (a[0], b[0])
    if not all(_same_name_case_fleeting(x, y) for x, y in zip(src, edit)):
        return a[0], b[0]
    return None


def _calendar_exchange(a, b, c, d):
    return all((w == z and x == y) or (w == x and y == z) for w, x, y, z in zip(a, b, c, d))


def _date_links(facts, people):
    dates = [d for d in facts.of("date") if d.value[:1].isdecimal()]
    if len(dates) < 2:
        return
    years = dict(facts.calendar_years.values())
    by_sent, names = {}, {}
    for d in sorted(dates, key=lambda f: f.pos):
        by_sent.setdefault(d.sent, []).append(d)
    for person in people:
        names.setdefault(person.parts[0].sent, []).append(person)
    for si, items in by_sent.items():
        if si not in names:
            continue
        s0, sent = facts.starts[si], facts.sentences[si]
        owners = names[si]
        starts = [p.parts[0].pos - s0 for p in owners]
        days = [d.pos - s0 for d in items]

        def who(a, b):
            i = bisect.bisect_left(starts, a)
            return [{j} for j in range(i, min(i + 2, len(starts))) if starts[j] < b]

        for a, b in list_clauses(sent, days, who):
            i = bisect.bisect_left(days, a)
            if i >= len(days) or days[i] >= b or (i + 1 < len(days) and days[i + 1] < b) or len(who(a, b)) != 1:
                continue
            owner = owners[bisect.bisect_left(starts, a)]
            if not owner.key:
                continue
            # Dates or participants open items; a second or incidental name is not an assignment.
            first = owner.parts[0]
            head = first.pos - owner.raw.index(first.raw) - s0
            prefix = sent[a:max(a, min(head, days[i]))].strip().lower()
            if prefix not in ("", "а", "но", "и") and not all(_is_emoji(c) or c in "*•-\ufe0f\u200d" for c in prefix):
                continue
            d = items[i]
            yield owner.key, (d.value, years.get(d.pos, "")), (owner.raw, d.raw)


# Match a sole quoted legal name and explicit field on the same or next line; reject competing fields.
_INN = re.compile(
    r'^[ \t\u00a0\u202f]*((?:ООО|АО|ОАО|ПАО|ЗАО)[ \t\u00a0\u202f]+(?:«[^«»|\r\n]+»|"[^"|\r\n]+"))'
    r'[ \t\u00a0\u202f]*(?:(?:\r?\n|[,;:—–-])[ \t\u00a0\u202f]*)?ИНН[ \t\u00a0\u202f]*(?:[:№][ \t\u00a0\u202f]*)?'
    r'([0-9]{10}(?:[0-9]{2})?)[ \t\u00a0\u202f]*[.;]?\r?$', re.M)


def _tax_links(text):
    for m in _INN.finditer(text):
        owner, digits = m.groups()
        key = " ".join(_norm(owner.lower()).split()).replace("«", '"').replace("»", '"')
        yield ("inn", key), digits, (owner, digits)


def _align_keys(lk, rk):
    lo, ro = set(lk) - set(rk), set(rk) - set(lk)
    m = {r: h[0] for r in ro for h in ([l for l in lo if _same_key(l, r)],) if len(h) == 1}
    c = Counter(m.values())
    return {r: l for r, l in m.items() if c[l] == 1}


# START_CONTRACT: _binding_checks
# PURPOSE: Report both sides of a reciprocal exchange once, not as lost facts.
# INPUTS: Extracted dates and names, code-masked prose; never the nearest number.
# OUTPUTS: Zero or one check per field type. Amount errors are independent.
# SIDE_EFFECTS: none.
# END_CONTRACT: _binding_checks
def _binding_checks(fb, fa, before, after, people_b, people_a):
    checks = []
    for kind, label, left, right in (
            ("date_binding", "дат", _date_links(fb, people_b), _date_links(fa, people_a)),
            ("tax_binding", "ИНН", _tax_links(before), _tax_links(after))):
        if kind == "date_binding":
            left, right = list(left), list(right)
            rm = _align_keys([k for k, _, _ in left], [k for k, _, _ in right])
            if rm:
                right = [(rm.get(k, k), v, r) for k, v, r in right]
            original = {tuple(raw): value for _, value, raw in left}
            edited = {tuple(raw): value for _, value, raw in right}
        delta = list(_link_changes(left, right))
        if kind == "tax_binding":
            # Report disjoint reciprocal swaps together; chains or repeated donors are ambiguous.
            mates = {row[1]: (row[2], row[5]) for row in delta}
            if not delta or len(mates) != len(delta) or any(
                    mates.get(row[2]) != (row[1], row[5]) for row in delta):
                continue
        else:
            if len(delta) != 2:
                continue
            x, y = delta
            if x[5] != y[5]:
                continue
            # Day/month and year can travel together, or one can stay with the owner.
            if not _calendar_exchange(original[tuple(x[3])], edited[tuple(x[4])],
                                      original[tuple(y[3])], edited[tuple(y[4])]):
                continue
        field = "ИНН " if kind == "tax_binding" else ""
        parts = ["%s — %s%s → %s" % (src[0], field, src[1], edit[1]) for _, _, _, src, edit, _ in delta]
        checks.append({"kind": kind, "what": "привязка " + label, "detail": "; ".join(parts)})
    return checks
# END_BLOCK_IDENTITY_LINKS


def _align_hours(src: dict, dst: dict) -> None:
    """Pair only surplus mentions. Move a comparison key, never infer a missing day part."""
    def surplus(group, other, unit):
        return min(len(group) - len(other),
                   sum(f.unit == unit for f in group) - sum(f.unit == unit for f in other))

    for h in range(1, 13):
        key, alt = str(h), str((h + 12) % 24)
        if key not in src or alt not in dst:
            continue
        count = min(surplus(src[key], dst.get(key, ()), "время?"),
                    surplus(dst[alt], src.get(alt, ()), "время"))
        if count <= 0:
            continue
        for f in src.pop(key):
            if count and f.unit == "время?":
                src.setdefault(alt, []).append(f)
                count -= 1
            else:
                src.setdefault(key, []).append(f)


def _one_change(old, new, key):
    """Cancel equal occurrences first; do not connect two competing replacements by order."""
    was, now = Counter(map(key, old)), Counter(map(key, new))
    lost, added = was - now, now - was
    if len(lost) == len(added) == 1:
        return next(v for v in old if key(v) in lost), next(v for v in new if key(v) in added)
    return None


def _time_change(before: str, after: str, b: Fact, a: Fact) -> Dict:
    def phrase(text, f):
        left = text[max(0, f.pos - 48):f.pos]
        cue = AT_HOUR_RX.search(left) or re.search(
            r"\b(?:на|до|после|продл\w+|длил\w+|займ\w+|в\s+течение)[ \u00a0\u202f]+$", left, re.I)
        return (cue.group() if cue else "") + f.raw

    if "ч" in (b.unit, a.unit):
        why = "проверь, не перепутаны ли время и длительность"
    else:
        why = ("в исходнике" if b.unit == "время?" else "в правке") + " не указана часть суток"
    return {"kind": "unit", "what": "время",
            "detail": "«%s» → «%s»: %s" % (phrase(before, b), phrase(after, a), why)}


_DURATIONS = frozenset(("мс", "с", "мин", "ч", "дн", "нед", "мес", "год"))
_TERM_RX = re.compile(rf"\b(за|через)[{SEP}]+$", re.I)
_LIMIT_RX = re.compile(rf"\b(?:лимит|квота)[:—–{SEP}]+$", re.I)
_OBJECT_RX = re.compile(rf"[{SEP}]+(?:[а-яё-]+(?:ых|их)[{SEP}]+)?[а-яё][а-яё-]+", re.I)
_PERIOD = rf"(?:(?:в|за)[{SEP}]+(час|день|сутки|неделю|месяц|год)|(ежечасно|ежедневно|еженедельно|ежемесячно|ежегодно))\b"
_PERIOD_BEFORE = re.compile(rf"\b{_PERIOD}$", re.I)
_PERIOD_AFTER = re.compile(rf"[{SEP}]+{_PERIOD}(?=[{SEP}]*(?:$|[.,;:!?\r\n)]|(?:и|или|а|на|для|по|с|в)\b))", re.I)
_PERIOD_SAME = {"сутки": "день", "неделю": "неделя", "ежечасно": "час", "ежедневно": "день",
                "еженедельно": "неделя", "ежемесячно": "месяц", "ежегодно": "год"}


# START_CONTRACT: _term_groups
# PURPOSE: Bind only adjacent qualifiers, never another limit's period in the same sentence.
# INPUTS: text and its extracted facts, with positions in that text.
# OUTPUTS: (qualifier type, value, optional object/unit) -> [(meaning, source fragment)].
# SIDE_EFFECTS: none.
# END_CONTRACT: _term_groups
def _term_groups(text: str, facts: Facts) -> dict:
    groups = {}
    labelled = re.search(r"\b(?:лимит|квота)\b", text, re.I)
    for f in facts.of("number"):
        if f.unit == "время":
            zone = ZONE_RX.match(text, f.pos + len(f.raw))
            # Capitalized abbreviations already participate in name comparison.
            if zone and zone.group(1) and zone.group(1)[0].isupper():
                continue
            name = (zone.group(1) or zone.group(2)).lower() if zone else ""
            if name == "московскому":
                name = "мск"
            groups.setdefault(("часовой пояс", f.value), []).append((name, f.raw + (zone.group() if zone else "")))
            continue
        if not (f.unit in _DURATIONS or f.hedge or labelled):
            continue
        left = text[max(0, f.pos - 64):f.pos]
        if f.unit in _DURATIONS:
            prep = _TERM_RX.search(left)
            if prep:
                key = ("срок", f.value, f.unit)
                groups.setdefault(key, []).append((prep.group(1).lower(), prep.group() + f.raw))
        limit = HEDGE_BEFORE_RX.search(_norm(left.lower())) if hedge_direction(f.hedge) else _LIMIT_RX.search(left)
        if not limit:
            continue
        end = f.pos + len(f.raw)
        obj = f.unit
        if not obj:
            noun = _OBJECT_RX.match(text, end)
            if not noun:
                continue
            obj, end = _norm(noun.group().strip().lower()), noun.end()
        # «в день открытия» describes a date, not a daily rate.
        period = _PERIOD_AFTER.match(text, end) or _PERIOD_BEFORE.search(left[:limit.start()].rstrip())
        if period:
            name = (period.group(1) or period.group(2)).lower()
            name = _PERIOD_SAME.get(name, name)
            key = ("период лимита", f.value, obj)
            groups.setdefault(key, []).append((name, text[f.pos:end]))
    return groups


def _term_changes(before: str, after: str, fb: Facts, fa: Facts) -> List[Dict]:
    old = _term_groups(before, fb)
    if not old:
        return []
    new, out = _term_groups(after, fa), []
    for key, group in old.items():
        pair = _one_change(group, new[key], lambda x: x[0]) if key in new else None
        if pair:
            (was, b), (now, a) = pair
            if key[0] == "срок":
                detail = "«%s» → «%s»: проверь, не изменился ли срок" % (b, a)
            elif key[0] == "часовой пояс":
                detail = "«%s» → «%s»: проверь часовой пояс" % (b, a)
            else:
                detail = "«%s»: %s → %s" % (b, was, now)
            out.append({"kind": "hedge", "what": key[0], "detail": detail})
    return out


def _hedge_detail(hedge: str, old: List[Fact], new: List[Fact]) -> str:
    if len(old) == len(new) == 1:
        a = new[0]
        cls = hedge_class(a.hedge)
        if {hedge_class(hedge), cls} in ({"≥", ">"}, {"≤", "<"}):
            change = "включена" if cls in ("≥", "≤") else "исключена"
            return "«%s %s» → «%s %s»: граница теперь %s" % (hedge, old[0].raw, a.hedge, a.raw, change)
    return "«%s» перед %s не найдено" % (hedge, old[0].raw)
