"""Humanizer RU, an MCP v1 server with a single stdio transport."""

import argparse
import asyncio
import json
import math
import subprocess
import sys
from contextlib import redirect_stdout
from importlib import metadata, resources

from humanizer_ru_tools.scripts import check_facts, clean_paste, lint_style
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.lowlevel.helper_types import ReadResourceContents
from mcp.server.stdio import stdio_server
from mcp.shared.exceptions import McpError

DIST = "humanizer-ru-tools-mcp"
CORE = "humanizer-ru-tools"
PACKAGE = "humanizer_ru_tools"
VERSION = metadata.version(DIST)
MAX_BYTES = 1024 * 1024
LIMIT_MESSAGE = "Лимит одного аргумента: 1 МиБ (1 048 576 байт UTF-8)."
server = Server(DIST, version=VERSION)


def _object(properties, required):
    return {
        "type": "object",
        "properties": properties,
        "required": required,
        "additionalProperties": False,
    }


def _string():
    # maxLength in JSON Schema counts code points, not UTF-8 bytes.
    return {"type": "string", "description": "Текст, до 1 МиБ в UTF-8."}


TOOL_DEFS = {
    "check_facts": types.Tool(
        name="check_facts",
        description=(
            "Сверяет исходный текст и правку: пропавшие, лишние и перепутанные числа, "
            "суммы, даты, имена, цитаты, ссылки, оговорки | Compares source and edited "
            "Russian text for lost, added or swapped facts"
        ),
        inputSchema=_object({
            "before": _string(),
            "after": _string(),
            "format": {"type": "string", "enum": ["text", "json"], "default": "json"},
        }, ["before", "after"]),
    ),
    "lint_style": types.Tool(
        name="lint_style",
        description="Ищет признаки машинного стиля, не определяет авторство | Reports style signals, not authorship",
        inputSchema=_object({
            "text": _string(),
            "max_score": {"type": ["number", "null"], "default": None},
        }, ["text"]),
    ),
    "clean_paste": types.Tool(
        name="clean_paste",
        description="Очищает вставленный текст без записи в файл | Cleans pasted text without writing a file",
        inputSchema=_object({"text": _string()}, ["text"]),
    ),
}


def _invalid(message):
    return McpError(types.ErrorData(code=types.INVALID_PARAMS, message=message))


def _text(value, key):
    if not isinstance(value, str):
        raise _invalid(f"Аргумент {key} должен быть строкой.")
    if len(value) > MAX_BYTES:
        raise _invalid(f"{key}: {LIMIT_MESSAGE}")
    try:
        length = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise _invalid(f"{key}: строка не кодируется в UTF-8.") from None
    if length > MAX_BYTES:
        raise _invalid(f"{key}: {LIMIT_MESSAGE}")
    return value


def _validate(name, arguments):
    if name not in TOOL_DEFS:
        raise _invalid("Нет такого инструмента.")
    spec = TOOL_DEFS[name].inputSchema
    if not isinstance(arguments, dict):
        raise _invalid("Нужен объект с именованными аргументами.")
    if not arguments.keys() <= spec["properties"].keys():
        raise _invalid("Передан неизвестный аргумент.")
    if not set(spec["required"]) <= arguments.keys():
        raise _invalid("Не передан обязательный аргумент.")
    for key in spec["required"]:
        _text(arguments[key], key)
    if name == "check_facts" and arguments.get("format", "json") not in ("text", "json"):
        raise _invalid("format: допустимы только text и json.")
    limit = arguments.get("max_score")
    if limit is not None:
        if type(limit) not in (int, float) or (isinstance(limit, float) and not math.isfinite(limit)):
            raise _invalid("max_score: нужно конечное число или null.")


class EngineError(RuntimeError):
    """An engine failed, as opposed to an invalid tools/call request."""


def _last_line(message):
    # Standard CLI errors may have a traceback on stderr. Return its conclusion only.
    lines = message.strip().splitlines()
    return lines[-1][:500] if lines else "Проверка не завершилась."


def _lint(text):
    # The package contract publishes the module CLI, not the private lint engine
    # signature. Feed a fixed argv and stdin; never interpolate text into a command.
    run = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-m", lint_style.__name__, "-", "--json"],
        input=text.encode("utf-8"), capture_output=True, check=False, timeout=120,
    )
    if run.returncode not in (0, 1):
        raise EngineError(_last_line(run.stderr.decode("utf-8", errors="replace")))
    try:
        report = json.loads(run.stdout.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        reason = _last_line(run.stderr.decode("utf-8", errors="replace")) if run.stderr else str(exc)
        raise EngineError(f"Не удалось прочитать JSON линтера: {reason}") from None
    if not isinstance(report, dict) or type(report.get("score")) not in (int, float):
        raise EngineError("Линтер не вернул числовое поле score.")
    return report


def _execute(name, args):
    if name == "check_facts":
        report = check_facts.compare(args["before"], args["after"])
        hint = check_facts.receipt_hint(report)
        if args.get("format") == "text":
            return check_facts.render(report) + "\n\n" + hint
        return dict(report, receipt=check_facts.receipt(report), receipt_hint=hint)
    if name == "clean_paste":
        text, counts = clean_paste.clean(args["text"])
        return {"text": text, "removed": counts}
    report = _lint(args["text"])
    maximum = args.get("max_score")
    if maximum is not None:
        report = {**report, "passed": report["score"] <= maximum}
    return report


@server.list_tools()
async def list_tools():
    return list(TOOL_DEFS.values())


async def _call(request):
    name = request.params.name
    args = request.params.arguments
    _validate(name, args)
    try:
        result = await asyncio.to_thread(_execute, name, args)
        if isinstance(result, str):
            block = types.TextContent(type="text", text=result)
            reply = types.CallToolResult(content=[block], isError=False)
        else:
            encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
            block = types.TextContent(type="text", text=encoded)
            reply = types.CallToolResult(content=[block], structuredContent=result, isError=False)
    except Exception as exc:
        block = types.TextContent(type="text", text=_last_line(str(exc)))
        reply = types.CallToolResult(content=[block], isError=True)
    return types.ServerResult(reply)


# The v1 convenience call_tool decorator converts handler exceptions to
# CallToolResult(isError=True). The contract instead requires JSON-RPC -32602
# for invalid arguments. Install this typed low-level handler in the SDK's
# dispatch table; framing, cancellation, streams and lifecycle stay in the SDK.
server.request_handlers[types.CallToolRequest] = _call


def _rules_text():
    # Read exactly one distribution-owned member. No cwd lookup, recursive search,
    # file URL or name from a request. Works whatever subdirectory the wheel uses.
    records = metadata.files(CORE) or ()
    matches = [p for p in records if p.parts[:1] == (PACKAGE,) and p.name == "rules.json"]
    if len(matches) != 1 or ".." in matches[0].parts:
        raise EngineError("В пакете humanizer-ru-tools не найден единственный rules.json.")
    node = resources.files(PACKAGE)
    for part in matches[0].parts[1:]:
        node = node.joinpath(part)
    return node.read_text(encoding="utf-8")


@server.list_resources()
async def list_resources():
    return [
        types.Resource(uri="humanizer-ru://rules", name="rules", mimeType="application/json"),
        types.Resource(uri="humanizer-ru://skill", name="skill", mimeType="text/markdown"),
    ]


@server.read_resource()
async def read_resource(uri):
    name = str(uri)
    if name in ("humanizer-ru://rules", "humanizer-ru://rules/"):
        return [ReadResourceContents(content=_rules_text(), mime_type="application/json")]
    if name in ("humanizer-ru://skill", "humanizer-ru://skill/"):
        skill = resources.files(PACKAGE).joinpath("skill", "SKILL.md").read_text(encoding="utf-8")
        return [ReadResourceContents(content=skill, mime_type="text/markdown")]
    raise _invalid("Нет такого ресурса.")


@server.list_prompts()
async def list_prompts():
    return [types.Prompt(
        name="humanize", description="Инструкция к переданному тексту | Prompt for the supplied text",
        arguments=[types.PromptArgument(name="text", required=True)],
    )]


@server.get_prompt()
async def get_prompt(name, arguments):
    if name != "humanize" or not isinstance(arguments, dict) or set(arguments) != {"text"}:
        raise _invalid("Промпт humanize принимает один аргумент text.")
    text = _text(arguments["text"], "text")
    source = resources.files(PACKAGE).joinpath("prompt", "chat.md").read_text(encoding="utf-8")
    guide, closing, _ = source.partition("<!-- prompt:start -->")[2].partition("<!-- prompt:end -->")
    guide = guide.strip()
    if not closing or not guide:
        raise EngineError("В пакете не найден текст промпта.")
    return types.GetPromptResult(
        messages=[types.PromptMessage(role="user", content=types.TextContent(type="text", text=part))
                  for part in (guide, text)]
    )


async def _serve():
    async with stdio_server() as (reader, writer):
        # SDK already owns the protocol writer. Stray print() from a dependency
        # must not become an unframed line on the client's stdout stream.
        with redirect_stdout(sys.stderr):
            await server.run(reader, writer, server.create_initialization_options())


def main(argv=None):
    parser = argparse.ArgumentParser(prog=DIST, description="Локальные инструменты Humanizer RU по stdio.")
    parser.add_argument("--version", action="version", version=VERSION)
    parser.parse_args(argv)
    asyncio.run(_serve())
    return 0
