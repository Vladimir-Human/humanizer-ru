

def _read(path: str, encoding: str = "utf-8-sig") -> str:
    if path == "-":
        # Bytes, not sys.stdin: on Windows it decodes with the console code page (cp1251), and two
        # identical UTF-8 texts with the source piped in gave four false errors (found 2026-11-09).
        buf = getattr(sys.stdin, "buffer", None)
        if buf is not None:
            return buf.read().decode(encoding)
        return sys.stdin.read()
    with open(path, encoding=encoding) as fh:
        return fh.read()


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    as_json = False
    encoding = "utf-8-sig"
    pos: List[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            pos.extend(args[i + 1:])
            break
        if a in ("-h", "--help"):
            print(__doc__)
            return 0
        if a == "--json":
            as_json = True
        elif a == "--encoding":
            if i + 1 >= len(args):
                print("Не указана кодировка после --encoding.", file=sys.stderr)
                return 2
            i += 1
            encoding = args[i]
        elif a.startswith("--encoding="):
            encoding = a.split("=", 1)[1]
            if not encoding:
                print("Не указана кодировка после --encoding=.", file=sys.stderr)
                return 2
        elif a.startswith("-") and a != "-":
            print("Неизвестный параметр: %s" % a, file=sys.stderr)
            return 2
        else:
            pos.append(a)
        i += 1
    if len(pos) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    if pos[0] == "-" and pos[1] == "-":
        print("Нельзя передать «-» (stdin) сразу для обоих файлов.", file=sys.stderr)
        return 2
    try:
        before, after = _read(pos[0], encoding), _read(pos[1], encoding)
    except LookupError as exc:
        print("Неизвестная кодировка: %s" % exc, file=sys.stderr)
        return 2
    except UnicodeDecodeError as exc:
        print("Не могу декодировать файл в %s (попробуй --encoding cp1251): %s" % (encoding, exc), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print("Не могу прочитать файл: %s" % exc, file=sys.stderr)
        return 2
    result = compare(before, after)
    if as_json:
        payload = dict(result)
        payload["receipt"] = receipt(result)
        payload["receipt_hint"] = receipt_hint(result)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(render(result) + "\n\n" + receipt_hint(result))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
