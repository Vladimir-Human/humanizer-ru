# AI detectors and Antiplagiat

[Русский](detectors.md) · [Check style and characters](https://vladimir-human.github.io/humanizer-ru/check/) · [Compare two drafts](https://vladimir-human.github.io/humanizer-ru/sverka/)

Start with **what the report flagged**. Restore missing quotation marks, track down an unattributed
source, but think twice before rewording the title of a statute. The humanizer-ru style score is
neither an originality percentage nor an estimate of who wrote the text.

## How to read the report

Russian academic and enterprise systems such as «Антиплагиат.ВУЗ» run four distinct checks:

1. **Exact matches.** The system compares sequences of adjacent words (shingles) against sources.
   Check where the quotation starts and ends, its punctuation and its citation, e.g. `[14, с. 52]`.
2. **Paraphrases.** A passage can still match a source after rewording. Check the paraphrase
   against the original and credit the author. Editing does not replace attribution.
3. **«Сгенерированный текст» (generated text).** A probabilistic flag on passages. The
   [skill reference](../skills/humanizer-ru/references/detectors.md#механизмы-в-антиплагиате-и-других-проверках)
   describes checks on DOCX and text-based PDF documents of at least two pages, without scan OCR.
   Since 25 September 2026, reports have listed the [detector model version](https://antiplagiat.ru/blog/kakaja-model-ii-detektora-proverjala-tekst-teper-eto-vidno-v-otchete/).
4. **«Подозрительный документ» (suspicious document).** A technical flag. Look for paste artifacts,
   encoding problems, hidden text and letters from other alphabets. Check the exported file itself.

## Why technical "bypassers" backfire

Cyrillic «с» and Latin `c` look alike but have different character codes. Such lookalikes
are called homoglyphs. Greek letters in Russian words, invisible characters, Braille blanks
(`U+2800`) in place of spaces and hidden text can trigger a suspicious-document flag.
Dictionary-based synonym replacement can also corrupt a term: «база данных» (database) becomes
«основание сведений» (a basis for information).

Character swaps leave the sentence structure intact. Neural models and classifiers can use
context ([GigaCheck](https://arxiv.org/abs/2410.23728), [LLMTrace](https://arxiv.org/abs/2509.21269)).
There is a separate risk to the facts. A [November 2026 audit](https://arxiv.org/abs/2611.00359)
found changes to numbers, dates, names or quotations in all 11 automated rewriting services
tested, affecting 35–65% of the documents sampled per service. These figures describe that
study's sample, not humanizer-ru.

Use the [browser cleaner](https://vladimir-human.github.io/humanizer-ru/check/) or
[clean_paste.py](../skills/humanizer-ru/scripts/clean_paste.py) on pasted text. Reread the words
around removed markers. A plain-text tool cannot inspect font color in a DOCX or a PDF's
`ToUnicode` table. Paste without unnecessary formatting and check how the final document copies
back to plain text.

## What actually lowers trigger probability

Edit for the reader. For example, «Если бюджет согласуют, осуществят оптимизацию маршрутов» can
become «Если бюджет согласуют, маршруты оптимизируют». Using a verb keeps the budget condition
without inventing an actor. [When to reject a similar edit (Russian)](editor.md#канцелярит).

- Research describes recurring phrases associated with training on human feedback (RLHF) and
  symmetrical formatting ([study](https://arxiv.org/abs/2605.19516)). Robustness studies show
  that restructuring clauses can affect detector results ([RAID](https://arxiv.org/abs/2405.07940),
  [Adversarial Paraphrasing](https://arxiv.org/abs/2506.07001)). They do not predict the outcome
  for your document.
- The [syntax guide](../skills/humanizer-ru/references/detectors.md#синтаксис-и-ритм) notes that
  the Russian machine drafts studied had nearly twice as many nouns ending in `-ение`, `-ание`
  or `-ость` per finite verb as the human texts. This is a group observation, not a quota for a
  paragraph. Unpack noun chains where the meaning survives. Keep established terms, the passive
  voice in methods sections and meaningful qualifications.
- Cut filler in introductions and conclusions. Vary sentence length where the thought changes.
  Leave good paragraphs alone: uniform rewrites can give the whole work the same automated rhythm
  ([DAMAGE](https://arxiv.org/abs/2501.03437), [NeurIPS 2026](https://arxiv.org/abs/2606.25152)).

Before submitting, [compare the drafts](https://vladimir-human.github.io/humanizer-ru/sverka/)
or run [check_facts.py](../skills/humanizer-ru/scripts/check_facts.py). Keep quotations verbatim,
along with footnotes, citations and any AI-use disclosure. Follow the disclosure rules of your
university, journal or platform. The [Russian reference](../skills/humanizer-ru/references/detectors.md#живые-абзацы-и-фактура-автора)
discusses ANRI guidance, GOST R 70949-2023 and GOST R 71657-2024.

## Honest boundary, no guarantees

Editing and technical cleanup may reduce the risk of a flag. There is no guaranteed pass on
Antiplagiat, GigaCheck, Text.ru or GPTZero. Results depend on model version, length and genre.

Short excerpts, formal clauses and textbook definitions can produce false positives even in
human writing. See [Text.ru](https://text.ru/neuro/detector) and Russian Wikipedia's
[ВП:ПРГЕН](https://ru.wikipedia.org/wiki/Википедия:Признаки_сгенерированности_текста).

Some classifiers resist paraphrasing ([PIFE](https://arxiv.org/abs/2510.02319)). Statistical
watermarks are not invisible characters either, and editing may leave them intact. A zero style
score means only that none of the scoring rules fired. The tool does not determine authorship.

[Back to the guide](../README.en.md) · [How style was measured](benchmarks.en.md) · [Skill reference (Russian)](../skills/humanizer-ru/references/detectors.md)
