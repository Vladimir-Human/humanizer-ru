

def _norm(s: str) -> str:
    return s.replace("ё", "е").replace("Ё", "Е")


def _fold_spaces(s: str) -> str:
    # A scan view only: keep every offset, line boundary and original snippet.
    return s.replace("\u00a0", " ").replace("\u202f", " ")


CASE_ENDINGS = frozenset(("",) + tuple(
    "а я о е и ы у ю ой ей ою ею ом ем ам ям ами ями ах ях ов ев ий ия ие ии ию ием ией иею "
    "ья ье ью ьи ьей ьею ая ое ые ый ого его ому ему ым им ую ых их ыми ими".split()))
_BAD_EMPTY_TAILS = frozenset("ия ии ию ием ией иею ья ьи ьей ьею ая ое ые ый".split())
_FEM_IYA_TAILS = frozenset("ия ии ию ием ией иею ья ьи ьей ьею".split())
_MASC_CASE_TAILS = frozenset("а у ом е".split())
_FLEET_L_RX = re.compile(r"л[ео]([вдн])$")
_FLEET_CONS_RX = re.compile(r"[бвгджзклмнпрстфхцчшщ][ео]([лкц])$")
_FLEET_VOW_C_RX = re.compile(r"[аеиоуыэюя][ея]ц$")
_FLEET_SOFT_RX = re.compile(r"[ео](?:нь|вь)$")
_FLEET_EY_RX = re.compile(r"(?:соловей|воробей|муравей|ручей|улей)$")


def _fleeting_stems(w: str) -> Tuple[str, ...]:
    if not w or w[-1] not in "вднлкцьй":
        return (w,)
    out = [w]
    if _FLEET_L_RX.search(w):
        out.append(w[:-3] + "ль" + w[-1])
    if w.endswith("елец"):
        out.append(w[:-4] + "ельц")
    if len(w) >= 4:
        if _FLEET_CONS_RX.search(w):
            out.append(w[:-2] + w[-1])
        if _FLEET_VOW_C_RX.search(w):
            out.append(w[:-2] + "йц")
        if _FLEET_SOFT_RX.search(w):
            out.append(w[:-3] + w[-2])
    if _FLEET_EY_RX.search(w):
        out.append(w[:-2] + "ь")
    return tuple(dict.fromkeys(out))


def _case_tail(tail: str) -> bool:
    return tail in CASE_ENDINGS or tail in ("ь", "й")


def _build_first_name_forms() -> frozenset:
    forms = set()
    masc = ("",) + tuple("а у ом ем е ов ова ову овым овой ев ева еву евым евой".split())
    for raw_n in FIRST_NAMES:
        n = _norm(raw_n.lower())
        max_len = len(raw_n) + 3
        if n.endswith("я"):
            cands = [n[:-1] + t for t in ("я", "и", "е", "ю", "ей", "ею")]
        elif n.endswith("а"):
            cands = [n[:-1] + t for t in ("а", "ы", "и", "е", "у", "ой", "ою", "ей", "ею")]
        elif n.endswith("й"):
            cands = [n[:-1] + t for t in "й я ю ем е и ев ева еву евым евой".split()]
        elif n.endswith("ь"):
            cands = ["любовь", "любви", "любовью"] if n == "любовь" else [
                n[:-1] + t for t in "ь я ю ем е ев ева еву евым евой".split()]
        else:
            cands = [n + t for t in masc]
            for stem in _fleeting_stems(n)[1:]:
                cands.extend(stem + t for t in masc[1:])
        for c in cands:
            if len(c) <= max_len:
                forms.add(c)
    return frozenset(forms)


FIRST_NAME_FORMS = _build_first_name_forms()


_ASCII_LATIN_RX = re.compile(r"^[a-z]+$")


def _same_stem_core(x: str, y: str, allow_short: bool = True) -> bool:
    if x == y:
        return True
    n = 0
    for cx, cy in zip(x, y):
        if cx != cy:
            break
        n += 1
    min_len = min(len(x), len(y))
    min_k = 2 if (allow_short and min_len <= 4) else 3
    for k in range(n, min_k - 1, -1):
        tx, ty = x[k:], y[k:]
        ok = (tx in CASE_ENDINGS and ty in CASE_ENDINGS) if k == 2 else (_case_tail(tx) and _case_tail(ty))
        if ok and k >= min_len - 2:
            if (tx == "" and ty in _BAD_EMPTY_TAILS) or (ty == "" and tx in _BAD_EMPTY_TAILS):
                continue
            if (tx in _FEM_IYA_TAILS and ty in _MASC_CASE_TAILS) or (ty in _FEM_IYA_TAILS and tx in _MASC_CASE_TAILS):
                continue
            return True
    return False


def _same_name_stem(x: str, y: str, allow_short: bool = True) -> bool:
    if _same_stem_core(x, y, allow_short):
        return True
    if len(x) >= 5 and len(y) >= 5 and ("э" in x or "э" in y):
        if (_same_stem_core(x.replace("э", "а"), y.replace("э", "а"), allow_short)
                or _same_stem_core(x.replace("э", "е"), y.replace("э", "е"), allow_short)):
            return True
    if _ASCII_LATIN_RX.fullmatch(x) and _ASCII_LATIN_RX.fullmatch(y):
        if (len(x) >= 3 and y in (x + "s", x + "es")) or (len(y) >= 3 and x in (y + "s", y + "es")):
            return True
        if len(x) == len(y) >= 6 and x[:4] == y[:4] and sum(cx != cy for cx, cy in zip(x[4:], y[4:])) == 1:
            return True
    return False


def _same_name_case_fleeting(a: str, b: str, allow_short: bool = True) -> bool:
    an, bn = _norm(a.lower()), _norm(b.lower())
    if an == bn:
        return True
    if "-" in an and "-" in bn:
        pa, pb = an.split("-"), bn.split("-")
        if len(pa) == len(pb) and all(
            x == y or any(_same_name_stem(sx, sy, allow_short) for sx in _fleeting_stems(x) for sy in _fleeting_stems(y))
            for x, y in zip(pa, pb)
        ):
            return True
    return any(_same_name_stem(sa, sb, allow_short) for sa in _fleeting_stems(an) for sb in _fleeting_stems(bn))


_ADJ_SK_RX = re.compile(r"^[ьй]?ск(?:ий|ая|ое|ие|ого|ой|ому|им|ом|их|ими|ую)$")
_ADJ_SK_END_RX = re.compile(r"[ьй]?ск(?:ий|ая|ое|ие|ого|ой|ому|им|ом|их|ими|ую)$")


def _part_base_keys(part: str) -> List[str]:
    out = []
    stems = _fleeting_stems(part)
    if "э" in part and len(part) >= 5:
        stems = list(stems)
        for st in list(stems):
            if "э" in st and len(st) >= 5:
                for rep in ("а", "е"):
                    alt = st.replace("э", rep)
                    if alt not in stems:
                        stems.append(alt)
    for st in stems:
        if st not in out:
            out.append(st)
        L_st = len(st)
        if L_st >= 3 and st[-1] in "аяоеиыуюйьмхв":
            for cut in range(1, min(3, L_st - 2) + 1):
                if _case_tail(st[L_st - cut:]):
                    base = st[:L_st - cut]
                    if base not in out:
                        out.append(base)
    if part and "a" <= part[0] <= "z" and _ASCII_LATIN_RX.fullmatch(part):
        if len(part) >= 4 and part.endswith("s"):
            if part[:-1] not in out:
                out.append(part[:-1])
            if len(part) >= 5 and part.endswith("es") and part[:-2] not in out:
                out.append(part[:-2])
        if len(part) >= 6 and part[:4] not in out:
            out.append(part[:4])
    elif len(part) >= 6 and part[-1] in "йяеомху":
        am = _ADJ_SK_END_RX.search(part)
        if am and am.start() >= 4:
            base = part[:am.start()]
            if base not in out:
                out.append(base)
    return out


def _name_keys(wn: str) -> Tuple[str, ...]:
    if "-" in wn:
        parts = wn.split("-")
        first_k, last_k = _part_base_keys(parts[0]), _part_base_keys(parts[-1])
        out = [f"{a}-{b}" for a in first_k for b in last_k]
        if all(p[:1].isalpha() for p in parts[1:] if p):
            for fk in first_k:
                if fk not in out:
                    out.append(fk)
        if wn not in out:
            out.append(wn)
        return tuple(out)
    return tuple(_part_base_keys(wn))


def _adj_name_match(a: str, b: str) -> bool:
    an, bn = _norm(a.lower()), _norm(b.lower())
    for base_w, adj_w in ((an, bn), (bn, an)):
        if len(base_w) < 4 or len(adj_w) < 6:
            continue
        n = 0
        for cx, cy in zip(base_w, adj_w):
            if cx != cy:
                break
            n += 1
        for k in range(min(n, len(base_w)), 3, -1):
            if k >= len(base_w) - 2 and _case_tail(base_w[k:]) and _ADJ_SK_RX.fullmatch(adj_w[k:]):
                return True
    return False


def _same_name_case(a: str, b: str) -> bool:
    return _same_name_case_fleeting(a, b, allow_short=False)


def name_match(a: str, b: str) -> bool:
    if _same_name_case_fleeting(a, b, allow_short=True):
        return True
    for comp, plain in ((a, b), (b, a)):
        if "-" in comp and "-" not in plain:
            parts = comp.split("-")
            if len(parts[0]) >= 2 and parts[0][:1].isupper() and all(p[:1].islower() for p in parts[1:] if p):
                if _same_name_case_fleeting(parts[0], plain, allow_short=True):
                    return True
    return _adj_name_match(a, b)


def stem_match(a: str, b: str, strict: bool = False) -> bool:
    a, b = _norm(a.lower()), _norm(b.lower())
    if a == b:
        return True
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    if strict:
        return n >= max(4, min(len(a), len(b)) - 2) and n >= 0.6 * max(len(a), len(b))
    return n >= 3 and n >= min(len(a), len(b)) - 2
