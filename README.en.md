# humanizer-ru

An editing skill for Russian drafts, including text from a chatbot. The browser tools can check
one draft for stock phrases and hidden characters, or compare an edit with the original.

[Check style](https://vladimir-human.github.io/humanizer-ru/check/) · [Compare drafts](https://vladimir-human.github.io/humanizer-ru/sverka/) · [Get the chat prompt](https://vladimir-human.github.io/humanizer-ru/sverka/#step1) · [Install the skill](#install) · [Русский](README.md)

## Example

> Before: “Если бюджет согласуют, осуществят оптимизацию маршрутов.”
>
> After: “Если бюджет согласуют, маршруты оптимизируют.”

“If the budget is approved, the routes will be optimized.” One verb replaces a bureaucratic
phrase. Approval is still a condition. Neither version says who will do the work.

For Claude Code, Codex, Cursor, Gemini CLI and other clients supporting [Agent Skills](https://agentskills.io), run this in a terminal with Git and Node.js 22.20+ (including `npx`):

```sh
npx skills add Vladimir-Human/humanizer-ru
```

[Site](https://vladimir-human.github.io/humanizer-ru/) · [19 signs and editing examples (Russian)](docs/editor.md) · [Benchmarks](docs/benchmarks.en.md) · [AI detectors and Antiplagiat](docs/detectors.en.md)

## Without installing

- The [style check](https://vladimir-human.github.io/humanizer-ru/check/) highlights clichés,
  repetitive sentence patterns and noun chains. A separate button removes chat artifacts,
  hidden characters and lookalike letters. Save the original for comparison.
- For a rewrite, paste the [chat prompt](prompt/chat.md) (up to 4,000 characters) into a new
  conversation or project instructions in ChatGPT, Claude, DeepSeek, GigaChat or YandexGPT.
  The site never sends your draft to a chat for you.
- Paste the original and the full reply into the [fact check](https://vladimir-human.github.io/humanizer-ru/sverka/).
  Look for missing, swapped or added numbers, amounts, dates, names, quotes, links and qualifiers
  such as «около» (about) and «не менее» (at least). Check what was set aside as notes after `---`.
  You can send the edit back to the style check.
- [Humanizer Volna](font/) is an experimental proofreading font. Type «Это не просто кофе, это ритуал»
  and a wave appears under «Это не просто». It marks 80 Russian phrases without changing the text.
  The [site source](site/font/) includes a [TTF for editors](https://github.com/Vladimir-Human/humanizer-ru/raw/refs/heads/main/site/font/HumanizerVolna.ttf)
  with OpenType contextual alternates and a WOFF2 file for browsers. [Try the local demo](font/#проба-в-браузере).

Try the **After** sentence above as the new source and compare it with each of these edits:

| Second edit | What to look for |
|---|---|
| Маршруты оптимизируют, если бюджет согласуют. | Moving the condition is fine. No warning. |
| Маршруты оптимизируют. | Dropping the condition triggers a warning. |
| Если бюджет согласуют, мы оптимизируем маршруты. | The writer now says “we” will do it. The checker can miss this new commitment. |

The tool compares drafts, not claims against outside sources. [How to read the report (Russian)](docs/facts.md).

### Percentages and scores in 4.7.0

«Доля выросла **на** 10%» says the share rose **by** 10%. «Доля выросла **до** 10%» says it rose **to** 10%.
The checker flags this edit for manual review. If you replace «80 баллов» (80 points) with «80%»
or «2 процента» (2 percent) with «2 процентных пункта» (2 percentage points), the checker reports
a [change of unit (Russian)](docs/facts.md#что-делать-с-процентами) as an error.

For an optional exercise, open «Проверить себя: изменился ли вывод?» at [step 02](https://vladimir-human.github.io/humanizer-ru/sverka/#step2).
Did the store meet its target? Decide once using the original, then again using the edit.
Select «Показать разбор» (Show explanation) to compare your answers. Your drafts stay in place.

If the [site version](https://vladimir-human.github.io/humanizer-ru/llms.txt) is older than 4.7.0, you can [compare your drafts with the repository script](#directly-from-the-repository).

## Why Russian needs its own humanizer

In «оптимизацию маршрутов», «маршрутов» is genitive (“of routes”). After the edit «маршруты»
becomes the object of the verb. [Impersonal sentences and unnamed actors are natural in Russian](skills/humanizer-ru/SKILL.md#русская-специфика).
«Заявку одобрили» need not become “we approved it.”

«Если заявку одобрят, Анне выдадут пропуск» can become «Если заявку одобрят, Анна получит пропуск».
Anna still gets the pass if the application is approved: «Анне» is dative, «Анна» nominative. [The fact checker](skills/humanizer-ru/scripts/check_facts.py)
uses name-case heuristics such as `_same_name_case`. Keep «если» (if): «Анна получит пропуск» alone promises more.

In «Кэш — быстрая память» the [dash separates the subject from a noun predicate](skills/humanizer-ru/SKILL.md#русская-специфика).
A blanket ban on em dashes would break this definition. Keep nested quotes («ООО „Зерно“») and the author's «ё».
Two of the [28 phrase rules](skills/humanizer-ru/scripts/rules.json) cover канцелярит (bureaucratic prose): `kantselyarit`
and `yavlyaetsya`. Separate metrics track noun chains and `-ение`/`-ость` nouns per finite verb.

[Theses and papers](skills/humanizer-ru/references/genres.md) need intact citations such as `[14, с. 52]`.
Latin or Greek lookalikes (homoglyphs) inside Cyrillic words can trigger [Antiplagiat's suspicious-document flag](skills/humanizer-ru/references/detectors.md).
«Подозрительный документ» is a technical warning, not an authorship verdict.

## Use

With the [skill](skills/humanizer-ru/SKILL.md) loaded, paste Russian text and ask «очеловечь»
(“make it sound natural”). For narrower tasks:

- «Проверь, что выдаёт ИИ, но не правь» — explain findings without editing.
- «Убери только канцелярит» — tackle bureaucratic wording only. You can also target just bold or excess dashes.
- «Подготовь главу ВКР / статью к Антиплагиату и детектору ИИ» — revise syntax and remove paste artifacts while preserving academic register, terms, footnotes and citations.
- «Поправь README.md» — edit prose, leaving code, commands, links, front matter and data tables intact.
- Supply a writing sample to guide sentence length, punctuation and tone.

[Long-draft editing](skills/humanizer-ru/references/longform.md) requires an explicit request to rebuild
an argument, remove repetition across chapters or merge drafts from multiple authors or agents.
Neither length nor «очеловечь» alone activates it.

The skill leaves good writing, contracts and statutes almost untouched and explains why. If details
are missing, [ask the author](skills/humanizer-ru/references/interview.md). See the Russian
[genre guide](skills/humanizer-ru/references/genres.md) for posts, letters, product listings,
vacancies, theses and papers, or the [full bakery example](docs/editor.md#пост-пекарни-целиком).

## Install

To install the skill, run `npx skills add Vladimir-Human/humanizer-ru`.
If you installed the skill with `npx`, update just this skill with `npx skills update humanizer-ru`.

To check text without rewriting it, choose a tool:

| Where you work | What to install |
|---|---|
| Chrome, Edge or Firefox | [Browser extension](extension/README.md) to check selected text |
| Terminal | [Command-line tools](#scripts) to check files |
| Editor with MCP support | [Local server](mcp/README.md) to check style, clean pasted text and compare drafts |
| Documentation project | [GitHub Action or pre-commit hooks](docs/ci-usage.md) |

These tools are optional. [Download the latest release](https://github.com/Vladimir-Human/humanizer-ru/releases/latest).

### Version 3

`pip install humanizer-ru` installs the **legacy MCP server**, not the v4 skill or the new tools.
The former PyPI package is preserved on [legacy-v3](https://github.com/Vladimir-Human/humanizer-ru/tree/legacy-v3)
and tagged `v3.36.4`.

### Claude.ai and manual installation

In Claude.ai, open **Plugins → Add → Upload plugin** and upload [humanizer-ru-skill.zip](https://github.com/Vladimir-Human/humanizer-ru/releases/latest/download/humanizer-ru-skill.zip)
as is. Do not unpack it or upload the source-code ZIP.
If your sidebar shows **Customize**, use **Customize → Skills → + → Create skill → Upload a skill** instead.
[Claude Help Center](https://support.claude.com/en/articles/12512180-use-skills-in-claude#h_a4222fa77b).

To install manually, copy `skills/humanizer-ru` into `~/.claude/skills/` for Claude Code or
`~/.agents/skills/` for Codex. You should end up with `humanizer-ru/SKILL.md` inside the skills folder.
On Windows use `$HOME` in PowerShell or `%USERPROFILE%` in `cmd.exe` instead of `~`.

### Claude Code

Run the plugin command **inside Claude Code**, not in a system shell. Updates are available via `/plugin`.

```text
/plugin install humanizer-ru --marketplace Vladimir-Human/humanizer-ru
```

On older Claude Code versions, use two commands:

```text
/plugin marketplace add Vladimir-Human/humanizer-ru
/plugin install humanizer-ru@humanizer-ru
```

The package for Claude's plugin directory is built as `humanizer-russian`. The skill itself is always `humanizer-ru`.

### Cursor and Gemini CLI

For just the skill, pick the command for your client:

```sh
npx skills add Vladimir-Human/humanizer-ru -a cursor
npx skills add Vladimir-Human/humanizer-ru -a gemini-cli
```

For a local Cursor plugin via `.cursor-plugin/plugin.json`, clone the repository. `--depth 1` limits
history, not the files in the checkout:

```sh
git clone --depth 1 https://github.com/Vladimir-Human/humanizer-ru ~/.cursor/plugins/local/humanizer-ru
```

Windows destinations: `$HOME/.cursor/plugins/local/humanizer-ru` in PowerShell or
`%USERPROFILE%\.cursor\plugins\local\humanizer-ru` in `cmd.exe`.

Gemini CLI also supports installation as an extension:

```sh
gemini extensions install https://github.com/Vladimir-Human/humanizer-ru
```

To update the extension, run `gemini extensions update humanizer-ru`.

## Scripts

The three checks run locally using only the Python 3.8+ standard library. An agent with terminal
access runs the skill scripts itself. For manual checks, choose one of the two routes below.

### CLI from a local wheel

Download `humanizer_ru_tools-…-py3-none-any.whl` from the [latest release](https://github.com/Vladimir-Human/humanizer-ru/releases/latest).
If you also use MCP, [get both packages from the same release](mcp/README.md#установка-из-готовых-пакетов).

Open a terminal in the download folder. If you don't have a Python virtual environment yet, create and activate one:

- Windows (PowerShell): `py -m venv .venv`, then `.\.venv\Scripts\Activate.ps1`.
- macOS and Linux: `python3 -m venv .venv`, then `. .venv/bin/activate`.

Install without contacting PyPI. This example uses [4.7.0](https://github.com/Vladimir-Human/humanizer-ru/releases/download/v4.7.0/humanizer_ru_tools-4.7.0-py3-none-any.whl).
For another release, use the exact filename you downloaded:

```sh
python -m pip install --no-index --no-deps ./humanizer_ru_tools-4.7.0-py3-none-any.whl
humanizer-ru-tools --self-test
```

Check that `humanizer-ru-tools --version` matches the version in the filename. Once the self-test passes, switch to the folder containing your drafts and substitute your filenames:

```sh
humanizer-ru-tools lint text.txt --max-score 5.0
humanizer-ru-tools clean text.txt --check
humanizer-ru-tools check before.txt after.txt --json
```

### Directly from the repository

```sh
python skills/humanizer-ru/scripts/lint_style.py text.txt --max-score 5.0
python skills/humanizer-ru/scripts/clean_paste.py text.txt --check
python skills/humanizer-ru/scripts/check_facts.py before.txt after.txt --json
```

Both routes use the same rules for a given version. None of the examples above change your files.

- `lint` finds stock phrases outside quotes and code. It exits `1` only above an explicit `--max-score N` threshold.
- `clean --check` exits `1` if it finds paste artifacts. Use `--in-place` to write changes.
  Backups use `.bak`, then the next free name such as `.bak.1`, `.bak.2` and so on.
- `check` exits `1` for errors (`errors`), `0` for warnings alone (`checks`). Counts in the
  «Сверка скриптом: …» summary refer to the original, not the edit.

All three commands support `--json` and read UTF-8 from stdin when you use `-` instead of a path.
Only one `check` input may be `-`. Two `-` inputs or a read error cause exit `2`.
[Flags, backups and report fields](docs/cli.en.md).

## Data and privacy

Both browser tools work offline once loaded. «Сверить факты» and «Проверить стиль правки» pass
text between the tools through that tab's session storage. Neither submits it to a server.

The skill plugin itself has no MCP server, background hooks or data collection. The scripts read
only the specified inputs and their rules, make no network requests and spawn no subprocesses.
An agent with terminal access uses temporary files outside your project for the source and edit,
then deletes them. Text you send to an agent or web chat is handled by the service you chose,
just like any other message.

## Troubleshooting

- Skill not triggered? Start with «очеловечь» or name `humanizer-ru` explicitly.
- No `python` command? Try `py` on Windows. Without Python the skill checks facts manually and
  does not claim to have run a script.
- Claude.ai rejects the upload? Use the release file `humanizer-ru-skill.zip` as-is, without unpacking.
- False positive? Share a minimal before/after pair without personal data in
  [Issues](https://github.com/Vladimir-Human/humanizer-ru/issues).

## AI detectors and Antiplagiat

<a name="why-technical-bypassers-backfire"></a>
<a name="what-actually-lowers-trigger-probability"></a>

[Why technical shortcuts backfire](docs/detectors.en.md#why-technical-bypassers-backfire) · [What can reduce risk](docs/detectors.en.md#what-actually-lowers-trigger-probability) · [Skill reference (Russian)](skills/humanizer-ru/references/detectors.md)

### Honest boundary, no guarantees

The project benchmarks assessed style and fact preservation. They did not measure changes in detector flags. No detector pass is guaranteed. Hidden
characters and swapped letters can themselves trigger «Подозрительный документ» (suspicious document).

Results vary by detector version, length and genre. False positives occur even on human writing,
especially short passages, formal documents and textbook definitions.

The style score does not tell you who wrote the text. Editing may leave statistical watermarks
intact or make no difference to a classifier designed to withstand paraphrasing.

## Comparison with other skills

### 4.5.0 benchmark (December 2026)

Historical figures from the [release notes](CHANGELOG.md#450--2026-12-10), not a benchmark of a new release.

| What was checked in 4.5.0 | Result | Limit |
|---|---|---|
| 39 human texts and 6 traps, DeepSeek V4.1 Flash | 3 fact-check errors across 45 texts, the same as 4.4.0 | All 6 traps passed. Other texts still had errors. |
| Boundary probes, same executor | 40/42 vs 41/42 for 4.4.0 | No significant difference (`p = 0.50`). |
| Python vs JavaScript fact reports | 0 mismatches on 5,639 pairs | Both can miss the same error. |

<a name="440-benchmark-november-2026"></a>
<a name="430-benchmark-november-2026-3-labs"></a>
<a name="420-benchmark-november-2026"></a>
<a name="411-and-410-benchmarks"></a>

[All results and methods](docs/benchmarks.en.md) · [4.4.0](docs/benchmarks.en.md#440-benchmark-november-2026) · [4.3.0](docs/benchmarks.en.md#430-benchmark-november-2026-3-labs) · [4.2.0](docs/benchmarks.en.md#420-benchmark-november-2026) · [4.1](docs/benchmarks.en.md#411-and-410-benchmarks) · [Reproduction materials](eval/)

Language models, not people, judged the blind comparisons. Different text sets and judge panels
make it misleading to pool the rankings.

## License

[Code: MIT](LICENSE) · [Fonts: SIL OFL 1.1](site/font/OFL.txt) · [llms.txt](https://vladimir-human.github.io/humanizer-ru/llms.txt) · [Notes on X](https://x.com/Vladimir_Human)
