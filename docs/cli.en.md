# Checking files in a terminal

[Русский](cli.md) · [Install from a local wheel](../README.en.md#cli-from-a-local-wheel) · [Run without installing](#scripts-in-the-skill-folder)

Keep two separate UTF-8 text files, `before.txt` and `after.txt`. `humanizer-ru-tools` runs
locally without a model or network access. These commands do not write to either file:

```sh
humanizer-ru-tools clean before.txt --check
humanizer-ru-tools lint after.txt
humanizer-ru-tools check before.txt after.txt --json
```

Quote paths with spaces: `humanizer-ru-tools lint "Глава 2.txt"`. Use `-` for standard input
(`stdin`), for example `humanizer-ru-tools check before.txt -` with the edit on stdin in UTF-8.
The other input to `check` must be a file. Both texts cannot share one input stream.

## When an editorial note follows the article on the same line

If you have an **independently supplied article**, pass it as a separate file:

```sh
humanizer-ru-tools article before.txt after.txt --answer-body-file article.txt
```

The `raw` report always compares the full texts. The `article` report compares the source against the confirmed article. Use `--source-body-file` on the source side; you can provide one file per side. The file must match the whole text or its prefix immediately before ` --- ` or ` *** ` on the same line. A separator alone never authorizes removal. Do not create a reference by guessing where the answer ends.

If you do not have an independent copy, keep the full text. Use `--answer-note N:M` or `--source-note N:M` for confirmed notes that occupy whole lines. Do not combine note ranges and a body file on the same side. Exit `2` means the comparison did not run. Exit `1` means the checker found errors in the article. Exit `0` means it found no errors, but there may still be warnings.

## Exit codes

| Command | `0` | `1` |
|---|---|---|
| `lint` | No threshold, or the score is at or below it | Score strictly above `--max-score N` |
| `clean` | No artifacts, or `--exit-zero` specified | Artifacts found or removed, including a dry run with `--check` |
| `check` | No errors; there may still be warnings | At least one error in `errors` |

Exit `2` means a command problem, such as bad encoding, an inaccessible file or two `-` inputs
to `check`. Do not treat it as a finding. Add `--json` for machine-readable output on `stdout`.
Diagnostics go to `stderr`.

`humanizer-ru-tools --self-test` checks the installation without using your files. It loads the
rules, checks a clean pair and tests detection of a changed amount and an invisible character.
A nonzero exit means you should check the installation in your active environment.

## What cleanup changes

With no flags `clean` prints the cleaned text and leaves the file alone. `--check` reports without
printing the text or writing a file. `--json` gives a summary with `file`, `changed` and `counts`.
Unless you use `--check` or `--in-place`, that JSON also includes the cleaned `text`.

- It removes chat markers (`contentReference`, `citeturn…`, `[cite: N]`, `[citation:N]`, `[span_N]`,
  `[^N^]`, `【N†source】`), assistant `utm_source` parameters, invisible characters and variation
  selectors outside emoji.
- It turns Braille Blank `U+2800` and Korean fillers into spaces and repairs Latin and Greek
  lookalikes in Russian words. Check word boundaries and punctuation around removed markers.
- Letter repair skips code, URLs and email addresses. The cleaner preserves the author's
  `utm_campaign` tags, `U+0301` stress marks and pre-1918 Cyrillic `ѣ` and `і`.

### Writing changes to a file

Preview the result with `humanizer-ru-tools clean after.txt`. To write it back, run
`humanizer-ru-tools clean after.txt --in-place`. This flag cannot be combined with `--check` or stdin.

Since 4.6.0 the cleaner saves `after.txt.bak` before atomic replacement. If the name is taken it
chooses the next free suffix: `.bak.1`, `.bak.2`, and so on. It reports the backup path on `stderr`.
If the backup fails, it leaves the original in place. No change means no new backup.
`--no-backup` explicitly disables backups. In 4.5.0 another cleanup after changing the file could
overwrite `.bak`.

Exit `1` from `clean` can mean a successful write. When chaining commands with `&&`, add
`--exit-zero` if the next step should run unless the tool fails. Keep the default exit behavior
if you need to know whether artifacts were found.

## Reading the reports

**Style.** `lint` looks for stock phrases outside quotes and code. `hits` includes IDs and examples
with line numbers. For `metrics`, `over` indicates a threshold violation and `scored` tells you
whether it affects the score. The [rules](../skills/humanizer-ru/scripts/rules.json) are shared
with the [browser linter](https://vladimir-human.github.io/humanizer-ru/check/).

- `dash_per_1000`, `bold_per_line`, `heading_share`, `emoji_per_1000`: dash, bold, heading and emoji density.
- `sentence_cv`, `paragraph_cv`, `same_opener_share`: variation in sentence and paragraph length,
  and the share of sentences beginning with the same word.
- `nom_to_verb`, `nominal_chain`: verbal nouns per finite verb, and noun-chain density.
- `serial_openers`, `section_bridge`, `colon_per_paragraph`, `packed_sentence`: repeated paragraph
  openers, stock transitions at section boundaries, frequent colons and overloaded sentences.
  These advisories do not affect the score.
- `invisible`, `mixed_script`: hidden characters and words mixing alphabets.

**Facts.** `check` compares all text supplied, including notes. It looks at numbers, amounts,
currencies, dates, names, quotations, URLs, citations such as `[14, с. 52]`, negations, hedges
and HTML tags. Amounts assigned to people, products or plans may be swapped even when the numbers
are unchanged. Read both `errors` and `checks`. `service` lists items removed with chatbot wrapper
lines. When the script supplies a «Сверка скриптом: …» summary, the skill instructs the agent
to copy it verbatim to the end of its notes unless asked for «только текст» (text only).
[Examples of what still needs review (Russian)](facts.md).

**Percentages and scores (since 4.7.0).** Each row is a separate `check` example. Even with exit `0`,
read `checks`: [a change and a final value (Russian)](facts.md#что-делать-с-процентами) can look alike.

| Before | After | Report |
|---|---|---|
| Доля выросла на 10%. | Доля выросла до 10%. | `checks`, exit `0`: «изменение или итог». Check the source: did the share rise **by** 10% or **to** 10%? |
| Оценка: 80 баллов. | Оценка: 80%. | `errors`, exit `1`: a score in points became a percentage. |
| Ставка выросла на 2 процента. | Ставка выросла на 2 процентных пункта. | `errors`, exit `1`: percent became percentage points. |
| Ставка выросла на 2 п. п. | Ставка выросла на 2 процентных пункта. | No findings, exit `0`: the edit spells out the abbreviation. |

## Scripts in the skill folder

You can run the same checks from the repository root with Python 3.8+ and no package installation.
If you have only the `humanizer-ru` folder, point the commands to its `scripts/` subfolder and keep
`rules.json` alongside the linter.

```sh
python skills/humanizer-ru/scripts/clean_paste.py before.txt --check
python skills/humanizer-ru/scripts/lint_style.py after.txt --max-score 5.0
python skills/humanizer-ru/scripts/check_facts.py before.txt after.txt --json
```

To write after previewing: `python skills/humanizer-ru/scripts/clean_paste.py text.txt --in-place --exit-zero`.
For standard input: `python skills/humanizer-ru/scripts/lint_style.py - --json`.

Source: [clean_paste.py](../skills/humanizer-ru/scripts/clean_paste.py) · [lint_style.py](../skills/humanizer-ru/scripts/lint_style.py) · [check_facts.py](../skills/humanizer-ru/scripts/check_facts.py)
