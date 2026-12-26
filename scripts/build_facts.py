#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сборка автономного скрипта сверки фактов из упорядоченных исходников."""

import argparse
import ast
import codecs
import hashlib
import io
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import tokenize


PRODUCT = Path("skills/humanizer-ru/scripts/check_facts.py")
SOURCES = Path("src/facts")
LIMIT = 262144  # exclusive; bytes of the complete standalone
# (fixed filename, first top-level binding); None starts at byte zero.
LAYOUT = (
    ("00_preamble.py", None),
    ("10_lexicon.py", "SEP"),
    ("20_normalization_names.py", "_norm"),
    ("30_facts_clauses.py", "Fact"),
    ("40_values_dates.py", "_ordinal"),
    ("50_extract.py", "extract"),
    ("60_text_index_tracking.py", "_CLAUSE_CONJ_WORDS"),
    ("70_relationships.py", "_pair_short_dates"),
    ("80_compare.py", "compare"),
    ("90_report_receipt.py", "KIND_RU"),
    ("99_cli.py", "_read"),
)
NAMES = tuple(name for name, _ in LAYOUT)


class Invalid(ValueError):
    """Некорректная структура исходников или результат сборки."""


def path_info(path):
    """lstat without silently following Windows junctions or Unix links."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (stat.S_ISLNK(info.st_mode) or
            getattr(info, "st_file_attributes", 0) &
            getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
        raise Invalid("Ссылки и точки повторной обработки запрещены: " + str(path))
    return info


def directory(path, missing_ok=False):
    info = path_info(path)
    if info is None and missing_ok:
        return False
    if info is None or not stat.S_ISDIR(info.st_mode):
        raise Invalid("Ожидается каталог: " + str(path))
    return True


def bounded_file(path, remaining=LIMIT, missing_ok=False):
    info = path_info(path)
    if info is None and missing_ok:
        return None
    if info is None or not stat.S_ISREG(info.st_mode):
        raise Invalid("Ожидается обычный файл: " + str(path))
    if info.st_size >= remaining:
        raise Invalid("Размер сборки должен быть меньше 262144 байт: " + str(path))
    with path.open("rb") as stream:
        data = stream.read(remaining)
    if len(data) >= remaining:
        raise Invalid("Превышен предел размера: " + str(path))
    return data


def bindings(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else (node.target,)
        return [n.id for target in targets for n in ast.walk(target)
                if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
    return []


def partition(data):
    """Validate, compile without execution, then slice original BYTES only."""
    if not 0 < len(data) < LIMIT:
        raise Invalid("Автономный скрипт пуст или достиг предела в 262144 байта.")
    if data.startswith(codecs.BOM_UTF8) or b"\r" in data:
        raise Invalid("Нужен UTF-8 без BOM; перевод строки — только LF.")
    if b"\x00" in data:
        raise Invalid("Нулевой байт в исходном скрипте.")
    encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    if codecs.lookup(encoding).name != "utf-8":
        raise Invalid("Кодировка исходного скрипта должна быть UTF-8.")
    data.decode("utf-8", "strict")
    tree = compile(data, str(PRODUCT), "exec", ast.PyCF_ONLY_AST, dont_inherit=True)
    compile(data, str(PRODUCT), "exec", dont_inherit=True)
    if any(isinstance(n, ast.ImportFrom) and n.level for n in ast.walk(tree)):
        raise Invalid("Относительный импорт несовместим с автономным скриптом.")
    wanted = {anchor: [] for _, anchor in LAYOUT[1:]}
    for i, node in enumerate(tree.body):
        for name in bindings(node):
            if name in wanted:
                wanted[name].append(i)
    offsets = [0]
    offsets.extend(match.end() for match in re.finditer(b"\n", data))
    cuts = [0]
    for _, anchor in LAYOUT[1:]:
        matches = wanted[anchor]
        if len(matches) != 1:
            raise Invalid("Якорь {}: найдено {}, требуется 1.".format(anchor, len(matches)))
        i = matches[0]
        if i == 0:
            raise Invalid("Перед первым якорем не осталось преамбулы.")
        previous_end = tree.body[i - 1].end_lineno
        node = tree.body[i]
        if previous_end is None or previous_end >= node.lineno:
            raise Invalid("Якорь должен начинать отдельный оператор: " + anchor)
        # End markers which close the PRECEDING block stay with it.
        # Never move a decorator or a leading START_CONTRACT across its def.
        cut_line = previous_end
        p = cut_line
        while p < node.lineno - 1:
            line = data[offsets[p]:offsets[p + 1]]
            if not line.strip():
                p += 1
            elif line.startswith(b"# END_BLOCK_"):
                p += 1
                cut_line = p
            else:
                break
        cut = offsets[cut_line]
        if cut <= cuts[-1]:
            raise Invalid("Нарушен порядок разделов у якоря " + anchor)
        cuts.append(cut)
    cuts.append(len(data))
    return tuple(data[start:end] for start, end in zip(cuts, cuts[1:]))


def require_digest(data, expected):
    digest = hashlib.sha256(data).hexdigest()
    if expected is not None and digest != expected.lower():
        raise Invalid("SHA-256 не совпал: получен " + digest)
    return digest


def assemble(parts_dir):
    directory(parts_dir)
    found = {p.name for p in parts_dir.iterdir()}
    expected = set(NAMES)
    if expected != found:
        missing = ", ".join(sorted(expected - found)) or "нет"
        extra = ", ".join(sorted(found - expected)) or "нет"
        raise Invalid("Состав src/facts отличается: отсутствуют {}; лишние {}.".format(
            missing, extra))
    pieces = []
    total = 0
    for name in NAMES:
        piece = bounded_file(parts_dir / name, LIMIT - total)
        if not piece or (name != NAMES[-1] and not piece.endswith(b"\n")) or piece.startswith(codecs.BOM_UTF8):
            raise Invalid("Пустой фрагмент, BOM или нет завершающего LF: " + name)
        pieces.append(piece)
        total += len(piece)
    data = b"".join(pieces)
    correct = partition(data)
    for name, actual, right in zip(NAMES, pieces, correct):
        if actual != right:
            raise Invalid("Содержимое пересекло границу раздела: " + name)
    return data


def seed(product, parts_dir, expected):
    if path_info(parts_dir) is not None:
        raise Invalid("Первичное разбиение отказано: src/facts уже существует.")
    data = bounded_file(product)
    digest = require_digest(data, expected)
    parts = partition(data)
    if b"".join(parts) != data:
        raise Invalid("Нарушена побайтовая обратимость разбиения.")
    parts_dir.parent.mkdir(exist_ok=True)
    parts_dir.mkdir(exist_ok=False)  # exclusive claim, even an empty directory is owned
    for name, part in zip(NAMES, parts):
        with (parts_dir / name).open("xb") as stream:
            if stream.write(part) != len(part):
                raise OSError("Неполная запись фрагмента: " + name)
    if assemble(parts_dir) != data:
        raise Invalid("Разбиение на диске не совпало с принятым скриптом.")
    return digest


def write_output(path, data):
    info = path_info(path)
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise Invalid("Нельзя заменить нештатный выходной файл: " + str(path))
    # Use a temporary file on the same volume; preserve the installed mode.
    fd, temp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".build-facts-")
    try:
        with os.fdopen(fd, "wb") as stream:
            if stream.write(data) != len(data):
                raise OSError("Неполная запись результата.")
        os.chmod(temp_name, stat.S_IMODE(info.st_mode) if info else 0o644)
        os.replace(temp_name, str(path))
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--split", action="store_true", help="Разбить принятый скрипт один раз.")
    group.add_argument("--check", action="store_true", help="Сравнить, ничего не записывая.")
    parser.add_argument("--expect-sha256", metavar="HEX", help="Проверить также независимый SHA-256.")
    args = parser.parse_args(argv)
    if args.expect_sha256 is not None and not re.fullmatch("[0-9a-fA-F]{64}", args.expect_sha256):
        parser.error("--expect-sha256: требуется 64 шестнадцатеричных знака")
    root = Path(__file__).resolve().parents[1]
    product, parts = root / PRODUCT, root / SOURCES
    try:
        for path in (product.parents[2], product.parents[1], product.parent):
            directory(path)
        directory(parts.parent, missing_ok=args.split)
        if args.split:
            digest = seed(product, parts, args.expect_sha256)
        else:
            data = assemble(parts)
            digest = require_digest(data, args.expect_sha256)
            old = bounded_file(product, missing_ok=True)
            if old != data:
                if args.check:
                    raise Invalid("Автономный скрипт отсутствует или отличается от сборки.")
                write_output(product, data)
        print("SHA-256: " + digest)
        return 0
    except (OSError, SyntaxError, LookupError, OverflowError, RecursionError, ValueError) as exc:
        print("Ошибка сборки: {}".format(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
