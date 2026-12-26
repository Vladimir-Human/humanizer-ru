

KIND_RU = {"lost": "потеряно", "added": "появилось", "unit": "изменилась", "swap": "перепутано",
           "inverted": "перевёрнуто", "changed": "изменено",
           "fewer": "реже", "hedge": "потеряна", "negation": "проверь"}
# The verb agrees with the noun: «потеряна цитата», «потерян телефон», «потеряно число».
KIND_FEM = {"потеряно": "потеряна", "появилось": "появилась", "перевёрнуто": "перевёрнута",
               "перепутано": "перепутана"}
KIND_MASC = {"потеряно": "потерян", "появилось": "появился", "перевёрнуто": "перевёрнут",
                "перепутано": "перепутан", "изменено": "изменён"}
MASC_WHAT = {"телефон", "код", "номер этапа"}


def render(result: Dict) -> str:
    lines = ["Сверка фактов: исходник → правка"]
    c = result["counts"]
    lines.append("В исходнике: чисел %d, дат %d, имён и названий %d, ссылок %d, телефонов %d, цитат %d, "
                 "отрицаний %d." % (c["number"], c["date"], c["name"], c["url"], c["phone"], c["quote"],
                                    c["negation"]))
    if result["errors"]:
        lines.append("Ошибки (%d):" % len(result["errors"]))
        for e in result["errors"]:
            verb = KIND_RU.get(e["kind"], e["kind"])
            if e["what"] in MASC_WHAT:
                verb = KIND_MASC.get(verb, verb)
            elif e["what"].endswith("а"):
                verb = KIND_FEM.get(verb, verb)
            lines.append("  - %s %s: %s" % (verb, e["what"], e["detail"]))
    if result.get("service"):
        lines.append("Убрано вместе со служебными строками чат-бота (не ошибка, но проверь, что это не текст автора):")
        for e in result["service"]:
            lines.append("  - %s: %s" % (e["what"], e["detail"]))
    if result["checks"]:
        lines.append("Проверь глазами (%d):" % len(result["checks"]))
        for e in result["checks"]:
            lines.append("  - %s: %s" % (e["what"], e["detail"]))
    lines.append("Итог: " + ("есть ошибки, верни факты в текст" if result["errors"] else
                             "проверить вручную — %d" % len(result["checks"]) if result["checks"] else
                             "ошибок не найдено (это не гарантия смысла: перечитай условия и связи)"))
    return "\n".join(lines)


# START_BLOCK_RECEIPT
# The notes line the skill copies word for word (SKILL.md step 6, R-RECEIPT): written by the script,
# so its numbers are the script's. M4 on 2026-11-09: agents that retold the report in their own words
# gave other numbers in 3 of 9 lines («8 чисел, телефон» for 9 numbers and 1 phone).
RECEIPT_FORMS = (  # counts key, forms for 1 / 2-4 / 5 and more
    ("number", ("число", "числа", "чисел")),
    ("date", ("дата", "даты", "дат")),
    ("name", ("имя или название", "имени или названия", "имён или названий")),
    ("url", ("ссылка", "ссылки", "ссылок")),
    ("phone", ("телефон", "телефона", "телефонов")),
    ("quote", ("цитата", "цитаты", "цитат")),
    ("negation", ("отрицание", "отрицания", "отрицаний")),
)


def plural(n: int, forms: Tuple[str, str, str]) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def receipt(result: Dict) -> str:
    """Summarise the deduplicated report; only lost errors can be listed in a receipt."""
    errors = result["errors"]
    if any(e["kind"] != "lost" for e in errors):
        return ""
    checks = len(result.get("checks", []))
    c = result["counts"]
    counts = [(k, forms) for k, forms in RECEIPT_FORMS if c.get(k)]
    parts = []
    if counts:
        lead = "в исходнике "
        if not errors and not checks:
            first = counts[0][0]
            one = "распознан" if first == "phone" else "распознана" if first in ("date", "url", "quote") else "распознано"
            lead += plural(c[first], (one, "распознано", "распознано")) + " "
        parts.append(lead + ", ".join("%d %s" % (c[k], plural(c[k], forms)) for k, forms in counts))
    if errors:
        parts.append("в правке нет: " + ", ".join(e["detail"] for e in errors))
    if result.get("service"):
        parts.append("вместе со служебными строками чат-бота убрано: " + ", ".join(s["detail"] for s in result["service"]))
    line = "; ".join(parts)
    if checks or not errors:
        status = ("Проверить вручную — %d" % checks if checks else
                  "Ошибок и предупреждений нет. Смысл и авторство сверьте по тексту")
        line = line + ". " + status if line else status[0].lower() + status[1:]
    return "Сверка скриптом: " + line + "."


def receipt_hint(result: Dict) -> str:
    n = len(result.get("checks", []))
    if n:
        return "Строки для заметок нет: %sпроверь вручную %d %s." % (
            "исправь ошибки и " if result["errors"] else "", n, plural(n, ("место", "места", "мест")))
    line = receipt(result)
    if not result["errors"]:
        return "Строка для заметок: " + line
    if line:
        return ("Если пропавшее убрано намеренно (служебные слова чат-бота), строка для заметок: %s\n"
                "Иначе верни факты и запусти сверку снова." % line)
    return "Строки для заметок нет: исправь ошибки и запусти сверку снова."
# END_BLOCK_RECEIPT
