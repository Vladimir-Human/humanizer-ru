"""Plan or apply a release-version bump in a disposable, exclusive checkout."""
import argparse
import bisect
import datetime
import json
import os
import re
import stat
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

try:
    import tomllib
except ImportError:  # Python 3.8-3.10
    tomllib = None


SKILL = "skills/humanizer-ru/SKILL.md"
MARKET = ".claude-plugin/marketplace.json"
JSON_FILES = (".claude-plugin/plugin.json", MARKET, ".codex-plugin/plugin.json",
              ".cursor-plugin/plugin.json", "gemini-extension.json")
XML = ".grace/context/requirements.xml"
HTML = "site/index.html"
LLMS = "site/llms.txt"
PROJECTS = ("pyproject.toml", "mcp/pyproject.toml")
CORE = (SKILL,) + JSON_FILES + (XML, HTML, LLMS)
LOG = "CHANGELOG.md"
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
PROBE = "__humanizer_probe__"


class Invalid(ValueError):
    pass


def plain_version(value):
    if not isinstance(value, str) or not re.fullmatch(VERSION, value):
        raise Invalid("ожидалась версия MAJOR.MINOR.PATCH без ведущих нулей")
    return value


def order(version):
    # No integer overflow, integer-string digit limit or lexicographic 9 > 10.
    return tuple((len(part), part) for part in version.split("."))


def one(items, meaning):
    items = list(items)
    if len(items) != 1:
        raise Invalid("%s: ожидалось одно вхождение, найдено %d" % (meaning, len(items)))
    return items[0]


def pairs(items):
    data = {}
    for key, value in items:
        if key in data:
            raise Invalid("повторяется ключ " + key)
        data[key] = value
    return data


def decode_json(text):
    def reject(value):
        raise Invalid("недопустимое значение JSON: " + value)
    return json.loads(text, object_pairs_hook=pairs, parse_constant=reject)


def at(obj, path):
    for key in path:
        obj = obj[key]
    return obj


@dataclass(frozen=True)
class Slot:
    field: str
    left: int
    right: int
    old: str


def locate(text, old, getter, expected, label):
    """Change one literal in memory. Only the intended parsed field may witness it."""
    plain_version(old)
    found = []
    for match in re.finditer(re.escape(old), text):
        trial = text[:match.start()] + PROBE + text[match.end():]
        try:
            witnessed = getter(trial)
        except (ValueError, TypeError, KeyError, IndexError, ET.ParseError):
            continue
        if witnessed == expected:
            found.append(match)
    match = one(found, label)
    return Slot(label, match.start(), match.end(), old)


def skill_slots(text):
    header = re.match(r"\A---[ \t]*\r?\n(?P<body>.*?)^---[ \t]*\r?$",
                      text, re.S | re.M)
    if not header:
        raise Invalid("нет ограниченного frontmatter")
    body = header["body"]
    # The release contract uses plain top-level keys. Do not ignore a quoted
    # duplicate, a top-level YAML merge or a differently spelled alias.
    for item in body.splitlines():
        if item.strip() and not item.startswith((" ", "\t", "#")):
            if not re.match(r"^[a-zA-Z_][\w.-]*:", item):
                raise Invalid("неподдерживаемый ключ frontmatter")
    marker = one(re.finditer(r"^metadata:[^\r\n]*", body, re.M), "metadata")
    if marker.group().rstrip() != "metadata:":
        raise Invalid("metadata должна быть блоком")
    tail = body[marker.end():]
    stop = re.search(r"^(?![ \t#\r\n]).", tail, re.M)
    block = tail[:stop.start()] if stop else tail
    lines = re.finditer(r"^(?P<indent>[ \t]+)(?P<entry>[^ \t#\r\n][^\r\n]*)",
                        block, re.M)
    entries = list(lines)
    if not entries or any("\t" in line["indent"] for line in entries):
        raise Invalid("неоднозначные отступы metadata")
    depth = min(len(line["indent"]) for line in entries)
    for child in entries:
        if len(child["indent"]) == depth and not re.match(r"^[\w.-]+:", child["entry"]):
            raise Invalid("неподдерживаемый ключ metadata")
    line = one((line for line in entries if len(line["indent"]) == depth and
                re.match(r"version[ \t]*:", line["entry"])), "metadata.version")
    m = re.fullmatch(r'version:[ \t]+"(' + VERSION + r')"[ \t]*(?:#[^\r\n]*)?',
                     line["entry"])
    if not m:
        raise Invalid('ожидалось version: "MAJOR.MINOR.PATCH"')
    start = header.start("body") + marker.end() + line.start("entry") + m.start(1)
    return [Slot("metadata.version", start, start + len(m[1]), m[1])]


def json_slots(text, rel):
    path = ("plugins", 0, "version") if rel == MARKET else ("version",)

    def get(source):
        obj = decode_json(source)
        if not isinstance(obj, dict) or obj.get("name") != "humanizer-ru":
            raise Invalid("не тот манифест")
        if rel == MARKET and at(obj, ("plugins", 0, "name")) != "humanizer-ru":
            raise Invalid("plugins[0] не humanizer-ru")
        return at(obj, path)

    return [locate(text, plain_version(get(text)), get, PROBE,
                   "plugins[0].version" if rel == MARKET else "version")]


def xml_slots(text):
    def get(source):
        if re.search(r"<!DOCTYPE\b", source):
            raise Invalid("DTD в файле требований не поддерживается")
        node = ET.fromstring(source)
        if node.tag != "requirements" or node.get("project") != "humanizer-ru":
            raise Invalid("не тот корневой элемент требований")
        return node.attrib["version"]
    return [locate(text, plain_version(get(text)), get, PROBE, "requirements@version")]


class JsonLd(HTMLParser):
    def __init__(self, text):
        super().__init__(convert_charrefs=False)
        self.source = text
        self.starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.active = False
        self.records = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            values = [v for k, v in attrs if k == "type"]
            if len(values) > 1:
                raise Invalid("у script несколько атрибутов type")
            self.active = bool(values and (values[0] or "").strip().lower() ==
                               "application/ld+json")

    def handle_data(self, data):
        if self.active:
            line, column = self.getpos()
            self.records.append((self.starts[line - 1] + column, data))

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False


def html_slots(text):
    parser = JsonLd(text)
    parser.feed(text)
    parser.close()
    if parser.active:
        raise Invalid("незакрытый script JSON-LD")
    candidates = []
    for start, source in parser.records:
        data = decode_json(source)
        if (isinstance(data, dict) and data.get("@type") == "SoftwareApplication"
                and data.get("name") == "humanizer-ru"):
            old = plain_version(data.get("softwareVersion"))
            slot = locate(source, old, lambda s: decode_json(s)["softwareVersion"],
                          PROBE, "softwareVersion")
            candidates.append(Slot(slot.field, start + slot.left, start + slot.right, old))
    return [one(candidates, "JSON-LD SoftwareApplication humanizer-ru")]


def llms_slots(text):
    headings = re.finditer(r"^## [^\r\n]*\(Agent Skills & Plugins, v([^()\r\n]+)\)"
                           r"[ \t]*\r?$", text, re.M)
    m = one(headings, "заголовок Agent Skills & Plugins")
    return [Slot("Agent Skills & Plugins", m.start(1), m.end(1), plain_version(m[1]))]


# Conservative TOML subset for older stdlib installations. Unknown syntax
# is an error, never an excuse to apply a regex to an unparsed document.
# The primary 3.11+ path uses the full standard-library TOML parser.
_TOKENS = re.compile(
    r'(?P<space>[ \t]+)|(?P<comment>\#[^\r\n]*)|(?P<nl>\r?\n)'
    r'|(?P<basic>"(?:\\[^\r\n]|[^"\\\r\n])*")'
    r"|(?P<literal>'[^'\r\n]*')|(?P<bare>[A-Za-z0-9_-]+)"
    r'|(?P<symbol>[\[\]{}=.,])')


class SmallToml:
    def __init__(self, source):
        if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", source):
            raise Invalid("управляющий символ в TOML")
        self.tokens = []
        pos = 0
        while pos < len(source):
            m = _TOKENS.match(source, pos)
            if not m:
                raise Invalid("синтаксис TOML требует Python 3.11+")
            if m.lastgroup not in ("space", "comment"):
                self.tokens.append((m.lastgroup, m.group()))
            pos = m.end()
        self.tokens.append(("eof", ""))
        self.i = 0
        self.data = {}
        self.tables = set()
        self.values = set()

    def peek(self, kind=None, value=None):
        k, v = self.tokens[self.i]
        return (kind is None or k == kind) and (value is None or v == value)

    def take(self, kind=None, value=None):
        if not self.peek(kind, value) or self.peek("eof"):
            raise Invalid("неожиданный токен TOML: %r" % (self.tokens[self.i][1],))
        k, v = self.tokens[self.i]
        self.i += 1
        return k, v

    def skip_lines(self):
        while self.peek("nl"):
            self.take()

    def string(self):
        kind, value = self.take()
        if any(ord(ch) < 32 and ch != "\t" or ord(ch) == 127 for ch in value):
            raise Invalid("управляющий символ в строке TOML")
        if kind == "basic":
            # Fail closed on unsupported TOML escapes instead of accepting JSON-only \/ .
            if re.search(r'\\(?!["\\bfnrtu])', value):
                raise Invalid("экранирование TOML требует Python 3.11+")
            result = json.loads(value)
            if any(0xD800 <= ord(ch) <= 0xDFFF for ch in result):
                raise Invalid("недопустимый Unicode TOML")
            return result
        if kind == "literal":
            return value[1:-1]
        raise Invalid("ожидалась строка TOML")

    def key(self):
        if self.peek("bare"):
            return self.take()[1]
        return self.string()

    def value(self):
        if self.peek("basic") or self.peek("literal"):
            return self.string()
        if self.peek("symbol", "["):
            self.take()
            items = []
            self.skip_lines()
            while not self.peek("symbol", "]"):
                items.append(self.value())
                self.skip_lines()
                if self.peek("symbol", "]"):
                    break
                self.take("symbol", ",")
                self.skip_lines()
            self.take("symbol", "]")
            return items
        if self.peek("symbol", "{"):
            self.take()
            items = {}
            if not self.peek("symbol", "}"):
                while True:
                    key = self.key()
                    self.take("symbol", "=")
                    if key in items:
                        raise Invalid("повторяется ключ TOML: " + key)
                    items[key] = self.value()
                    if self.peek("symbol", "}"):
                        break
                    self.take("symbol", ",")
            self.take("symbol", "}")
            return items
        raw = self.take("bare")[1]
        if raw in ("true", "false"):
            return raw == "true"
        if re.fullmatch(r"-?(?:0|[1-9][0-9]*)", raw):
            return int(raw)
        raise Invalid("тип значения TOML требует Python 3.11+")

    def parse(self):
        scope = ()
        table = self.data
        self.skip_lines()
        while not self.peek("eof"):
            if self.peek("symbol", "["):
                self.take()
                keys = [self.key()]
                while self.peek("symbol", "."):
                    self.take()
                    keys.append(self.key())
                self.take("symbol", "]")
                scope = tuple(keys)
                if scope in self.tables:
                    raise Invalid("повторяется таблица TOML")
                self.tables.add(scope)
                table = self.data
                for n, key in enumerate(keys, 1):
                    if tuple(keys[:n]) in self.values:
                        raise Invalid("таблица конфликтует со значением TOML")
                    table = table.setdefault(key, {})
            else:
                key = self.key()
                self.take("symbol", "=")
                if key in table:
                    raise Invalid("повторяется ключ TOML: " + key)
                table[key] = self.value()
                self.values.add(scope + (key,))
            if not self.peek("eof") and not self.peek("nl"):
                raise Invalid("ожидался конец строки TOML")
            self.skip_lines()
        return self.data


def load_toml(source):
    return tomllib.loads(source) if tomllib is not None else SmallToml(source).parse()


def project_slots(text, require_core=False):
    data = load_toml(text)
    project = data["project"]
    if not isinstance(project, dict):
        raise Invalid("[project] должна быть таблицей")
    path = ("project", "version")
    old = plain_version(at(data, path))
    slots = [locate(text, old, lambda s: at(load_toml(s), path), PROBE, "project.version")]
    groups = []
    if "dependencies" in project:
        groups.append(("project", "dependencies"))
    if "optional-dependencies" in project:
        optional = project["optional-dependencies"]
        if not isinstance(optional, dict):
            raise Invalid("project.optional-dependencies должна быть таблицей")
        groups.extend(("project", "optional-dependencies", k) for k in optional)
    for group in groups:
        deps = at(data, group)
        if not isinstance(deps, list) or not all(isinstance(x, str) for x in deps):
            raise Invalid("ожидался список строк зависимостей")
        for index, req in enumerate(deps):
            name = re.match(r"^\s*([A-Za-z0-9][A-Za-z0-9_.-]*)", req)
            if not name or re.sub(r"[-_.]+", "-", name[1].lower()) != "humanizer-ru-tools":
                continue
            pin = re.fullmatch(r"\s*[A-Za-z0-9_.-]+(?:\[[^]\r\n]+\])?\s*==\s*("
                               + VERSION + r")\s*(?:;[^\r\n]+)?", req)
            if not pin:
                raise Invalid("для humanizer-ru-tools требуется точное закрепление ==X.Y.Z")
            path_to_pin = group + (index,)
            expected = req[:pin.start(1)] + PROBE + req[pin.end(1):]
            label = ".".join(group) + "[%d]" % index
            slots.append(locate(text, pin[1], lambda s, p=path_to_pin: at(load_toml(s), p),
                                expected, label))
    if require_core:
        dependencies = project.get("dependencies", [])
        direct = [d for d in dependencies if re.fullmatch(
            r"\s*humanizer[-_.]+ru[-_.]+tools\s*==\s*" + VERSION + r"\s*", d, re.I | re.ASCII)]
        if len(direct) != 1:
            raise Invalid("MCP: нужна одна безусловная зависимость humanizer-ru-tools==X.Y.Z")
    return slots


def read_path(root, rel, optional=False):
    path = root
    parts = Path(rel).parts
    for n, part in enumerate(parts, 1):
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            if optional:
                return None
            raise Invalid("нет файла или каталога")
        if (stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0)
                & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
            raise Invalid("ссылки и точки повторного анализа не поддерживаются")
        if n < len(parts):
            if not stat.S_ISDIR(info.st_mode):
                raise Invalid("родитель не каталог")
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise Invalid("ожидался обычный файл без дополнительных жёстких ссылок")
    return (path.read_bytes(), stat.S_IMODE(info.st_mode))


@dataclass(frozen=True)
class Target:
    rel: str
    before: bytes
    mode: int
    slots: tuple


def inspect(root):
    targets, issues = [], []
    for rel in CORE + PROJECTS:
        try:
            result = read_path(root, rel, optional=rel in PROJECTS)
            if result is None:
                continue
            raw, mode = result
            source = raw.decode("utf-8")
            if source.startswith("\ufeff"):
                raise Invalid("нужен UTF-8 без BOM")
            if rel == SKILL:
                slots = skill_slots(source)
            elif rel in JSON_FILES:
                slots = json_slots(source, rel)
            elif rel == XML:
                slots = xml_slots(source)
            elif rel == HTML:
                slots = html_slots(source)
            elif rel == LLMS:
                slots = llms_slots(source)
            else:
                slots = project_slots(source, require_core=(rel == "mcp/pyproject.toml"))
            slots.sort(key=lambda s: s.left)
            end = 0
            for slot in slots:
                if slot.left < end or source[slot.left:slot.right] != slot.old:
                    raise Invalid("несовместимые или пересекающиеся поля")
                end = slot.right
            targets.append(Target(rel, raw, mode, tuple(slots)))
        except (ValueError, OSError, IndexError, KeyError, TypeError, ET.ParseError,
                RecursionError) as exc:
            issues.append("%s: %s" % (rel, exc))
    return targets, issues


def manual_note(root, version):
    """Read-only consistency check, not a review of release-note content."""
    try:
        raw, _ = read_path(root, LOG)
        source = raw.decode("utf-8")
    except (OSError, ValueError) as exc:
        return "%s: %s" % (LOG, exc)
    # Ignore commented/fenced examples; they are not release sections.
    visible, fence = [], None
    for line in re.sub(r"<!--.*?(?:-->|\Z)", "", source, flags=re.S).splitlines():
        marker = re.match(r"^ {0,3}([~\x60]{3,})(.*)$", line)
        if marker and len(set(marker[1])) == 1:
            if fence is None:
                fence = marker[1]
                continue
            if (marker[1][0] == fence[0] and len(marker[1]) >= len(fence)
                    and not marker[2].strip()):
                fence = None
                continue
        if fence is None:
            visible.append(line)
    for index, line in enumerate(visible):
        numbered = re.match(r"^## (?:\[(" + VERSION + r")\]|(" + VERSION + r"))(?=[ \t]|$)", line)
        if not numbered:
            continue
        if (numbered[1] or numbered[2]) != version:
            break
        for detail in visible[index + 1:]:
            if re.match(r"^##[ \t]", detail):
                break
            if not detail.lstrip().startswith("#") and re.search(r"\w", detail):
                return None
        return "%s: под заголовком %s нет ручной заметки" % (LOG, version)
    return "%s: верхний заголовок выпуска не соответствует %s" % (LOG, version)


@dataclass(frozen=True)
class Change:
    target: Target
    after: bytes


def make_plan(targets, version):
    changes = []
    for target in targets:
        source = target.before.decode("utf-8")
        for slot in reversed(target.slots):
            source = source[:slot.left] + version + source[slot.right:]
        after = source.encode("utf-8")
        if after != target.before:
            changes.append(Change(target, after))
    return changes


def stage(path, data, mode, role):
    fd, name = tempfile.mkstemp(prefix=".%s.%s-" % (path.name, role), dir=str(path.parent))
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(str(temp), mode)
    except BaseException:
        discard(temp)
        raise
    return temp


def discard(path):
    if path is None:
        return
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        print("Не удалось убрать временный файл %s: %s" % (path, exc), file=sys.stderr)


def unchanged(root, target, expected):
    if read_path(root, target.rel) != (expected, target.mode):
        raise Invalid("%s: изменилась после планирования; запись остановлена" % target.rel)


def commit(root, targets, changes):
    pending, backups, keep, installed = {}, {}, set(), []
    try:
        for change in changes:
            if not change.target.mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH):
                raise Invalid("%s: файл только для чтения" % change.target.rel)
        for change in changes:
            target = change.target
            path = root / target.rel
            pending[target.rel] = stage(path, change.after, target.mode, "new")
            backups[target.rel] = stage(path, target.before, target.mode, "original")
        for target in targets:
            unchanged(root, target, target.before)
        for rel in PROJECTS:
            if all(t.rel != rel for t in targets) and read_path(root, rel, optional=True) is not None:
                raise Invalid("%s: появился после планирования" % rel)
        for change in changes:
            target = change.target
            unchanged(root, target, target.before)
            try:
                os.replace(str(pending[target.rel]), str(root / target.rel))
            except BaseException:
                # Replacement can succeed before an exception is delivered.
                if not pending[target.rel].exists():
                    installed.append(change)
                raise
            else:
                installed.append(change)
        for change in changes:
            unchanged(root, change.target, change.after)
    except BaseException as cause:
        failures = []
        keep.update(backups[change.target.rel] for change in installed)
        for change in reversed(installed):
            target = change.target
            backup = backups[target.rel]
            try:
                unchanged(root, target, change.after)
                os.replace(str(backup), str(root / target.rel))
                keep.discard(backup)
            except (OSError, ValueError) as exc:
                failures.append("%s: %s; исходная копия: %s" % (target.rel, exc, backup))
        if failures:
            raise Invalid("Откат не завершён (%s).\n%s" % (cause, "\n".join(failures))) from cause
        raise
    finally:
        for temp in list(pending.values()) + list(backups.values()):
            if temp not in keep:
                discard(temp)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Invalid(message)


def main(argv=None):
    parser = Parser(description="Сверяет версии или обновляет их по одному плану.")
    parser.add_argument("version", nargs="?", help="новая версия MAJOR.MINOR.PATCH")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="только сверка текущих версий")
    group.add_argument("--dry-run", action="store_true", help="показать план без записи")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1],
                        help="корень рабочей копии")
    parser.add_argument("--date", help="дата выпуска YYYY-MM-DD для справки; журнал ведётся вручную")
    try:
        args = parser.parse_args(argv)
        if args.check:
            if args.version is not None or args.date is not None:
                raise Invalid("--check не принимает версию или дату")
        else:
            plain_version(args.version)
        if args.date is not None:
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", args.date):
                raise Invalid("формат даты: YYYY-MM-DD")
            datetime.date.fromisoformat(args.date)
    except ValueError as exc:
        print("Аргументы: %s" % exc, file=sys.stderr)
        return 2
    try:
        root = args.root.resolve(strict=True)
        targets, issues = inspect(root)
        current = next((t.slots[0].old for t in targets if t.rel == SKILL), None)
        if current is not None:
            for target in targets:
                for slot in target.slots:
                    # An optional packaging file may already be prepared for this release.
                    allowed = {current}
                    if target.rel in PROJECTS and not args.check:
                        allowed.add(args.version)
                    if slot.old not in allowed:
                        issues.append("%s: %s = %s, версия SKILL.md: %s"
                                      % (target.rel, slot.field, slot.old, current))
        if args.check and current is not None:
            note = manual_note(root, current)
            if note:
                issues.append(note)
        if issues:
            print("\n".join(issues), file=sys.stderr)
            return 1
        if args.check:
            print("Версии согласованы: %s." % current)
            return 0
        if order(args.version) <= order(current):
            print("Новая версия должна быть больше %s." % current, file=sys.stderr)
            return 2
        changes = make_plan(targets, args.version)
        note = manual_note(root, args.version)
        if note:
            print("Нужна ручная проверка: " + note, file=sys.stderr)
        if args.date:
            print("Дата для ручной заметки: %s." % args.date)
        for change in changes:
            old = ", ".join(dict.fromkeys(s.old for s in change.target.slots))
            print("%s: %s -> %s" % (change.target.rel, old, args.version))
        if args.dry_run:
            return 0
        commit(root, targets, changes)
        print("Версии обновлены. CHANGELOG.md не изменён; публикация не запускалась.")
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print("Не удалось обновить версии: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
