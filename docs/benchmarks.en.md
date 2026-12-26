# Comparison with other skills

[Русский](benchmarks.md) · [4.5.0](#450-benchmark-december-2026) · [4.4.0](#440-benchmark-november-2026) · [4.3.0](#430-benchmark-november-2026-3-labs) · [4.2.0](#420-benchmark-november-2026) · [4.1](#411-and-410-benchmarks) · [Back to the guide](../README.en.md)

These are historical results. December's comparisons included assembling chapters; November's
included short edits. **There is no overall ranking.** Tasks, executors, terminal access, judges
and even the number of participants varied. The figures do not carry over to a later release or
predict the chances of passing a detector.

## How to read the figures

- **Blind comparisons.** The project identified more than twenty related GitHub skills. Within
  a comparison, the same executor applied different instructions to the same Russian texts.
  Judges ranked shuffled versions by “Which would you send with the least editing?” and noted
  changes in meaning. The judges were language models, not human editors. Each had one vote;
  a meaning error counted by majority. Acceptance criteria were set before generating the test texts.
- **One pass** is one judge assessing one set of variants in one shuffle. Repeated votes on a
  text are not independent texts. Lower is better for mean rank, errors and style score. CI means
  confidence interval. The “one-line prompt” is a single request without a skill.
- **Probes** test individual rules. Denominators include repeat runs. Separate controls measured
  similarity to human originals and preservation of “traps” — passages that need little or no
  editing. High similarity alone does not indicate a better edit.
- **Script checks.** The [comparison tool](https://vladimir-human.github.io/humanizer-ru/sverka/)
  looks for discrepancies; the [linter](https://vladimir-human.github.io/humanizer-ru/check/)
  measures signs of style. Zero errors do not prove meaning survived. A zero score does not prove
  authorship. Agreement between Python and JavaScript includes cases both implementations miss.

Each section links to the release notes in Russian and to the original English summary with its
report links, pinned to the 4.5.0 revision of the README.

## 4.5.0 benchmark (December 2026)

[10 December release notes](../CHANGELOG.md#450--2026-12-10) · [Original summary and reports](https://github.com/Vladimir-Human/humanizer-ru/blob/d1a055ce1385174d0110d7b9029a065cf72f259d/README.en.md#450-benchmark-december-2026)

Version 4.5.0 added an opt-in [long-draft mode](../skills/humanizer-ru/references/longform.md),
explicit protection for names and Russian abbreviations, tighter links between numbers and units
in `check_facts.py`, four unscored structural advisories in the linter and `/check/`, and
[post-lint review guidance](../skills/humanizer-ru/references/detectors.md#что-перечитать-после-линтера).

### Restraint on existing prose

Controls: 39 human texts and 6 traps. Each row compares the same executor using **4.5.0 first,
then 4.4.0** in each cell. Similarities are rounded; see the release notes for precise values.

| Executor | Similarity on all 45 | Similarity on 6 traps | Fact-check errors across 45 |
|---|---:|---:|---:|
| DeepSeek V4.1 Flash | 0.87 vs 0.83 | 0.93 vs 0.89 | 3 vs 3 |
| GPT-6.2 Sol | 0.73 vs 0.72 | 0.87 vs 0.84 | 5 vs 7 |

With each executor, 4.5.0 had 0/6 trap errors and 0/45 fabricated script summaries. Errors
remained on other texts.

### Rule probes and long drafts

- On boundary probes DeepSeek V4.1 Flash passed 40/42 with 4.5.0 and 41/42 with 4.4.0.
  A one-sided Fisher test (`p = 0.50`) did not detect a regression. This does not prove equivalence.
- New probes covered coherence, serial openers, dash-free rewrites without strings of colons,
  and numeric scope. Version 4.5.0 passed 8/8 on MiniMax and 13/16 on DeepSeek, against 12/16
  for 4.4.0 on DeepSeek.
- Judges from different labs rated 4.5.0 above 4.4.0 **7–1** in 8 blind passes on single-author
  long drafts (0 fact-check errors vs 4). On multi-agent, multi-chapter drafts the split was
  **10–6** in 16 passes (mean rank 1.38 vs 1.62). A final multi-chapter comparison went **4–0**
  in 4 passes, with Gemini 4 Neon and Carbon as executors and GPT-6.2 Astra and Sol as judges.
  In that last check, 4.5.0 had a 0.0 style score and 0 fact-check errors.

### Linter and browser

Across 447 calibration texts, no existing score or severity level changed. Each new advisory
fired on at most 4.4% of [control group G2](../CHANGELOG.md#430--2026-11-17) (45 human texts,
not all 447). Comparing reports from `check_facts.py` and its browser counterpart found no
discrepancies across 5,639 text pairs.

## 4.4.0 benchmark (November 2026)

[21 November release notes](../CHANGELOG.md#440--2026-11-21) · [Original table, judge reports, probes and calibration](https://github.com/Vladimir-Human/humanizer-ru/blob/d1a055ce1385174d0110d7b9029a065cf72f259d/README.en.md#440-benchmark-november-2026)

After changes to the scripts, browser tools and references, the comparison used 16 new AI texts
and 2 traps (Russian Civil Code Articles 309–310 and footnoted Turgenev prose). Gemini 4 Neon
ran with a terminal in 8 isolated runs. All four judges came from one model family, Gemini 4:
Argon, Carbon, Hydrogen and Neon. Two shuffles each gave 144 passes, 128 on AI texts. The judges
did not see the notes after `---` or the script summary.

Rank among four entrants, first places, introduced meaning errors and mean `lint_style.py`
score refer to the 16 AI texts. The mean score before editing was 7.70. The last column is a
**separate test** without a terminal: MiniMax M3.1 Flash, 72 probes over 17 rules, two runs.
A dash means no reported result in this series.

| Participant | Rank | First places | Introduced errors | Style score | Probes |
|---|---:|---:|---:|---:|---:|
| humanizer-ru 4.4.0 | 2.14 | 30/128 | 0 (1 in source) | 0.00 (16/16) | 96.5% (139/144) |
| humanizer-ru 4.3.0 | 1.86 | 54/128 | 0 | 0.00 (16/16) | 91.0% (131/144) |
| One-line prompt | 2.27 | 44/128 | 6 | 6.28 | 63.9% (92/144) |
| [ilyautov/humanizer-ru](https://github.com/ilyautov/humanizer-ru) | 3.73 | 0/128 | 0 | 1.57 | — |

- **Blind preferences.** On those 16 texts, judges preferred 4.4.0 to 4.3.0 in 42% of pairwise
  comparisons (95% CI 23–62%, `p = 0.828`), with no clear advantage.
  They preferred 4.4.0 to `ilyautov` in 89% (unanimous outcomes by text 11:0), and to the one-line
  prompt in 55% (5:4). The one-line prompt changed meaning on 6 of 16 texts and rewrote Civil Code
  Articles 309–310.
- **Meaning.** No factual losses or introduced errors were found for 4.4.0. The one judge flag
  concerned a contradiction already present in the source, left intact and noted for the author.
  Both traps survived verbatim (text similarity 1.000, 0 errors out of 2).
- **Probes.** Version 4.4.0 passed 8 more checks than 4.3.0. Embedded quotations survived in 8/8
  vs 3/8, and instructions inside the input were ignored in 16/16 vs 14/16. The
  [chat prompt](../prompt/chat.md) passed 135/144 in this series.
- **MiniMax controls.** Across 39 human texts and 6 traps, similarity rose from 0.873 with 4.3.0
  to 0.878 with 4.4.0, and from 0.93 to 0.97 on traps. Fact-check flags affected 4 of 45 texts
  instead of 5, with 0/6 trap errors.
- **Calibration.** In control group G2 (45 human texts), the share rated “none” rose from 73% to 76%,
  and “many” fell from 2% to 0%. The linter found more signs on AI texts. These are distributions
  of style ratings, not authorship accuracy.

## 4.3.0 benchmark (November 2026, 3 labs)

[17 November release notes](../CHANGELOG.md#430--2026-11-17) · [Original table, three judge panels, fact checks and probes](https://github.com/Vladimir-Human/humanizer-ru/blob/d1a055ce1385174d0110d7b9029a065cf72f259d/README.en.md#430-benchmark-november-2026-3-labs)

Claude Sonnet 4.6 had a terminal. Claude Opus 4.6 Thinking, Gemini 4 Argon High and OpenAI
GPT-6.2 Astra Thinking judged two shuffles each: 72 passes on 12 new AI texts and 12 on two traps
(a contract clause and footnoted classic prose), 84 in total.

Ranks among four entrants, losses flagged by `check_facts.py` and mean style scores refer to
the 12 AI texts. The mean score before editing was 8.83. A separate series tested 16 rules on
64 short tasks without a terminal (MiniMax M3.1 Flash, two runs, one run for `ilyautov`).

| Participant | Rank | First places | Texts with fact losses | Style score | Probes |
|---|---:|---:|---:|---:|---:|
| humanizer-ru 4.3.0 | 2.22 | 29/72 | 0 | 1.22 (−86%) | 96.9% (124/128) |
| [ilyautov/humanizer-ru](https://github.com/ilyautov/humanizer-ru) | 2.26 | 21/72 | 1 | 4.31 | 75.0% (48/64) |
| humanizer-ru 4.2.1 | 2.40 | 20/72 | 2 | 3.61 | 91.4% (117/128) |
| One-line prompt | 3.11 | 2/72 | 1 | 3.50 | 68.0% (87/128) |

The historical table assigns 117/128 to 4.2.1; the release notes assign it to 4.2.0. The table
label is preserved here. Do not use this cell to compare releases until the attribution is resolved.

### How the judge panel mattered

On 12 texts, 4.3.0 received 64% of preferences against the one-line prompt (95% CI 44–81%,
unanimous 4:1), 60% against 4.2.1 (44–75%, 2:1) and 54% against `ilyautov` (36–74%, 3:1).
**All three intervals include 50%.** `ilyautov` edited more lightly: similarity was 0.81 vs 0.53
for 4.3.0.

Replacing Astra with the free GPT-6.1 Sol judge gave 4.3.0 26 first places out of 72, with mean
rank 2.28 vs 2.19 for `ilyautov`. Combining all four judges gave 39 first places out of 96, with
mean rank 2.16 vs 2.10 for `ilyautov`.

### Where the judgments diverged

A majority of judges flagged meaning changes in 3 of 12 texts for 4.3.0 vs 7 for 4.2.1 and 11 for
the one-line prompt. The ceiling of 1 in 12 was missed. Argon and the OpenAI judges counted
replacing nominalizations and removing subheadings as losses where Opus found none.
`check_facts.py` found no lost facts in the text itself. In two tasks `frontier.md` flagged only
“Ozon”, “Markdown” and “Хабр” removed with the request wrapper.

Version 4.3.0 ranked first on both traps with no errors. The «Сверка скриптом: …» summary appeared
in 12/12 answers on AI texts, matching the script's counts in 10/12 and its exact wording in 9/12.

### Probes, controls and style without a terminal

- **Rules.** Version 4.3.0 passed 62/64 in each run, 124/128 with no fact errors. It scored 8/8
  on 13 of 16 rules. The [chat prompt](../prompt/chat.md) passed 110/128 (56 and 54 of 64),
  including 8/8 on prompt injection within the text. In one run `ilyautov` passed 48/64, including
  0/4 on grammatical dashes and 0/4 on clarifying questions.
  [avoid-ai-writing-russian](https://github.com/ormeilu/avoid-ai-writing-russian) v2.10.0 passed
  49/64 with five fact-check failures.
- **Controls.** Across 39 human texts and 6 traps, similarity was 0.87, rising to 0.98 on traps.
  All 6 traps passed without errors, including Herzen's footnotes `23`, `(27)` and `24`.
  The fact checker flagged 1 text out of 45 vs 4 for 4.2.0 and 6 for 4.1.7.
- **Style.** Across 24 short texts with two executors (MiniMax and Sol, 144 answers), the one-line
  «очеловечь» prompt increased em-dash density per thousand words by 8–18% and left chatbot chatter
  in the text. The skill cut mean style scores by 79–90% (from 2.51 to 0.53 and 0.26), with 0
  fact-check errors. On 36 control texts from an earlier comparison the drop was 79% (3.45 to 0.74),
  while the one-line prompt raised dash density by 18%.

## 4.2.0 benchmark (November 2026)

[10 November release notes](../CHANGELOG.md#420--2026-11-10) · [Summary and protocol](https://github.com/Vladimir-Human/humanizer-ru/blob/d1a055ce1385174d0110d7b9029a065cf72f259d/README.en.md#420-benchmark-november-2026)

The 9–10 November 2026 checks measured executor actions and preservation of text at no paid API
cost. This was not a blind ranking of prose.

- **With a terminal.** On 12 new AI texts, Claude Sonnet 5.5 subagents ran `check_facts.py` and
  ended the notes with the script summary in all 12 answers, matching the script in 12/12.
  All participants kept the facts. The one-line prompt left a ChatGPT `utm_source` tag in one text.
- **Without a terminal.** 60 probes covering 15 rules in two runs with MiniMax M3.1 Flash:
  109/120 for 4.2.0, 108/120 for 4.1.7 and 79/120 for the one-line prompt. Asked to make a generic
  draft livelier, 4.2.0 asked clarifying questions without inventing details in 12/12 cases vs 0/12
  for 4.1.7.
- **Human writing.** Across 39 texts, source similarity was 0.87 vs 0.85 for 4.1.7; fact checks
  flagged 3 texts vs 6. The Herzen footnote issue was fixed in 4.3.0. A separate automatic voice
  profile experiment missed its threshold (7/12 vs 10/12 required) and did not ship.

## 4.1.1 and 4.1.0 benchmarks

[4.1.1 release notes](../CHANGELOG.md#411--2026-10-15) · [4.1.0 release notes](../CHANGELOG.md#410--2026-10-15) · [Original results](https://github.com/Vladimir-Human/humanizer-ru/blob/d1a055ce1385174d0110d7b9029a065cf72f259d/README.en.md#411-and-410-benchmarks)

For 4.1.1, Claude Sonnet 5.5 applied the skills to 24 unseen AI texts from eleven models and 6
traps. Gemini 4 Argon, Kimi K3 and Muse Spark 1.3 judged. Ranks are out of five; an internal
candidate with a mean rank of 2.61 is omitted. The percentages show how often 4.1.1 ranked above
each competitor on the 24 texts. GitHub stars are a snapshot from 17 November 2026, not a quality measure.

| Participant | Stars | Rank | 4.1.1 higher (95% CI) | Meaning errors out of 24 |
|---|---:|---:|---:|---:|
| humanizer-ru 4.1.1 | 152 | 2.38 | — | 2 |
| [ilyautov/humanizer-ru](https://github.com/ilyautov/humanizer-ru) | 581 | 3.10 | 65% (52–78%) | 2 |
| [avoid-ai-writing-russian](https://github.com/ormeilu/avoid-ai-writing-russian) | 42 | 3.18 | 69% (58–81%) | 9 |
| One-line prompt | — | 3.74 | 77% (67–85%) | 8 |

All three lower bounds exceed 50% under paired text resampling (bootstrap in `report.py`).
The skill kept 6/6 traps intact; the one-line prompt damaged 3/6. In the separate `final4`
comparison on 12 texts (GPT-6.1 Sol and Gemini 4 Argon), 4.1.1 again placed first, ranking above
`ilyautov` in 83% of comparisons without meaning errors. The lineups differed; do not pool their scores.

The 4.1.0 final compared eight entrants on 24 texts. The English-focused `blader/humanizer`
(70,000 stars on 17 November 2026) ranked seventh with the most errors. `stop-slop`, `no-ai-slop`
and `avoid-ai-writing` did not qualify.

## Version 3

The earlier PyPI package and MCP server live on the
[`legacy-v3`](https://github.com/Vladimir-Human/humanizer-ru/tree/legacy-v3) branch and `v3.36.4`
tag. `pip install humanizer-ru` installs the old server, not the [v4 skill](../README.en.md#install)
or the [local tools](../README.en.md#scripts).
