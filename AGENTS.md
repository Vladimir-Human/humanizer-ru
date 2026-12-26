# AGENTS.md — для агентов, которые правят этот репозиторий

humanizer-ru помогает редактировать русский текст, чистить следы вставки и сверять исходник с правкой.
Сам навык лежит в `skills/humanizer-ru/`. Сайт, локальный CLI, MCP и другие адаптеры поставляются отдельно.

## Карта

| Путь | Что это |
|---|---|
| `skills/humanizer-ru/SKILL.md` | инструкция для агента, главный файл продукта |
| `skills/humanizer-ru/references/` | `patterns.md` (примеры и границы), `examples.md` (тексты целиком), `genres.md` (жанры и ВКР/статьи), `longform.md` (длинные черновики и сборка глав), `interview.md` (вопросы автору), `detectors.md` (ИИ-детекторы и «Антиплагиат») |
| `skills/humanizer-ru/scripts/` | `check_facts.py`, `clean_paste.py`, `lint_style.py`, `rules.json`: только стандартная библиотека Python 3.8+, офлайн |
| `prompt/chat.md` | сжатый промпт для веб-чатов (до 4000 знаков между маркерами `prompt:start`/`prompt:end`, синхронизирован с `site/sverka/prompt.txt`) |
| `site/` | страницы без внешних ресурсов; `check/cards.js` строит карточки, `sverka/diff.js` показывает различия. Введённый текст не отправляется. `sw.js` снимает старую регистрацию, а не устанавливает новый офлайн-кэш |
| `eval/` | слепое сравнение с другими навыками, пробы правил, калибровка линтера и человеческие контроли |
| `scripts/` | `check_repo.py` (целостность репо, манифестов, `site/` и `.grace/`), `check_scripts.py` (свойства и `--against`), `check_site_facts.py` (полный паритет Python ↔ JS), `build_zip.py` (архив для Claude.ai в `dist/humanizer-ru-skill.zip`), `build_directory.py` (дерево для каталога Anthropic) |
| `tests/` | тесты скриптов, JS-паритета, браузерного UX, репозитория и `eval/` |
| `src/facts/`, `scripts/build_facts.py` | упорядоченные части одного автономного `check_facts.py`; редактируй части после разового разделения принятого движка, а не две копии независимо |
| `scripts/check_months.py`, `tests/test_acceptance.py` | независимые ожидания для публичных примеров. Согласие Python и JS не заменяет проверку верного уровня сигнала |
| `packaging/humanizer_ru_tools/`, `mcp/` | локальный CLI из wheel и отдельный адаптер stdio. Установка навыка не запускает сервер |
| `action.yml`, `.pre-commit-hooks.yaml`, `extension/` | проверка файлов в CI, индексированных изменений и выделенного в браузере текста |
| `scripts/release_bundle.py`, `scripts/check_integrations.py` | комплект фиксированного коммита и приёмка его установленных файлов; публикация в проверки не входит |
| `.claude-plugin/`, `.codex-plugin/`, `.cursor-plugin/`, `gemini-extension.json` | манифесты плагинов (Claude Code, Codex, Cursor, Gemini CLI); `icon.png` и ссылки в `.claude-plugin/plugin.json` читает каталог плагинов Anthropic |
| ветка `directory` | только плагин (15 файлов, без `eval/`, `scripts/`, `tests/` и этих заметок): её читает портал каталога Anthropic; собирает `scripts/build_directory.py`; имя плагина в ней `humanizer-russian` |
| `dist/humanizer-ru-skill.zip` | неотслеживаемый локальный артефакт релиза (в `.gitignore`), пересобирается `scripts/build_zip.py` при выпуске |
| `.grace/` | требования, граф модулей и карта проверок (GRACE) |

## Правила

1. Не меняй промпт или веса правил ради исправления сверки. В этом выпуске используются публичные
   контрольные пары и офлайн-проверки. Не запускай модельные оценки и не открывай закрытые архивы.
2. **Строгая изоляция отложенных наборов (`R-HOLDOUT`):** НИКОГДА не читай, не выводи в лог и не
   подбирай правила по текстам `holdout5` (`eval/corpus/texts/h5_*`, `eval/results/holdout5-*`) и
   `holdout4`. Публичные команды не обходят и не открывают архив. Только одобренный закрытый CI
   запускает обе проверки с `--isolated`; в журнале CI остаются только коды. Нельзя считать
   недоступный H5 проверенным или заменять сравнение качества паритетом Python и JS.
   Изменения в RAW или ARTICLE сохраняют строгий код сверки. Только независимая политика v2
   может принять полностью разобранную разницу; пропуск данных, свойств или рецензии блокирует выпуск.
3. `SKILL.md` держи коротким: новое правило заменяет старое, а не добавляется сверху. Примеры — в
   `references/`. Каждая пара «Было → Стало» в `references/` обязана сохранять факты (`R-REFERENCES-KEEP-FACTS`).
4. Скрипты навыка — только чистая стандартная библиотека Python без сети и сторонних процессов
   (`R-TEXT-ONLY`, проверяется AST-allowlist в `check_repo.py`). Новый случай — тест в `tests/`.
5. **Паритет Python ↔ JS:** после принятия правок движка один раз вызови `python scripts/build_facts.py --split`.
   В дальнейшем правь `src/facts/`, собирай `python scripts/build_facts.py`, проверяй `--check` без записи.
   Изменения сверки переноси в `site/check/facts.js`, изменения `lint_style.py` или `clean_paste.py` —
   в `site/check/engine.js`, изменение `rules.json` —
   в `site/check/rules.json` (побайтово), изменение `eval/evallib.py:split_notes` — в `site/sverka/notes.js`,
   изменение `prompt/chat.md` — в `site/sverka/prompt.txt`.
6. Версия меняется одновременно в `SKILL.md`, `.claude-plugin/*.json`, `.codex-plugin/plugin.json`,
   `.cursor-plugin/plugin.json`, `gemini-extension.json`, `CHANGELOG.md`, `.grace/context/requirements.xml`,
   `site/index.html` (`softwareVersion`) и `site/llms.txt`; `python scripts/check_repo.py` это проверяет.
7. Переводы строк LF, без BOM и невидимых символов в файлах навыка; в `skills/` не должно оставаться
   `.bak`/`.swp`/`.DS_Store`/`Thumbs.db`.
8. Не запускать локальные нейросетевые модели (`R-NO-LOCAL-NN`, решение владельца).
9. Меняешь поведение скрипта — обнови контракт в коде, `.grace/` и `REVIEW.md` (если промах прошёл
   мимо тестов — добавь триггер диффа в `REVIEW.md`).
10. В GitHub Release передают принятый ZIP без пересборки. Для ветки `directory` (ниже)
    отдельно получи разрешение владельца и проверь соответствие принятой поставке. Каталог Anthropic читает ветку `directory`, а не `main`: в `main` лежат
    `eval/` (читает `FAL_KEY`), заметки с путём к иконке и >1800 файлов, за что портал придерживает
    плагин. Ни один файл дерева, кроме `plugin.json`, не называет иконку. В дереве скрипт подставляет
    в `plugin.json` имя `humanizer-russian` (только `name` и `displayName`). В `main` и в установке
    через GitHub имя прежнее (`humanizer-ru`).
    **Статус ветки `directory`:** заявка подана 29.10.2026 (коммит `f63efc2`, v4.1.6; портал проверяет
    ветку раз в 6 часов, «Auto-publish: Doesn't apply for now» — каждую версию читает ревьюер
    Anthropic). Пока заявка на проверке, **в `directory` ничего не коммить и не пушить без слова
    владельца**; локально проверяй только сухой сборкой во временную папку (`$env:TEMP` / `mktemp -d`).

Перед приёмкой хост сначала запускает публичные проверки из корня репозитория:

```sh
python scripts/check_repo.py
python scripts/build_facts.py --check
python scripts/check_months.py
python -m unittest discover -s tests -t tests -p test_acceptance.py -v
```

Затем хост проверяет паритет и свойства на согласованных данных. Для сравнения `scripts/check_scripts.py --against` нужен закреплённый базовый коммит. Не подменяй пропущенную архивную проверку нулём расхождений. Для этого RC не запрашивай архивы и не запускай модельные оценки.

После сборки хост устанавливает комплект вне дерева исходников. В релизном прогоне он передаёт `--bundle`, внешний `--manifest-sha`, точный `--source-commit`, а в Linux также `--native-menu-python`. Сверяются точный коммит, состав и хеши; пропущенная платформа или интеграция не считается прошедшей. Подробности: `docs/releasing.md`. Подготовка кандидата ничего не публикует.

Ветка `directory` (только после выпуска и с согласия владельца, из чистого `main`; нужен git 2.42+).
Первый раз вместо `add` с веткой: `git worktree add --orphan -b directory "$WT"`.

```sh
TREE=$(mktemp -d)/tree; WT=$(mktemp -d)/wt
python scripts/build_directory.py "$TREE"
claude plugin validate "$TREE" --profile directory --strict
git fetch origin directory && git worktree add -B directory "$WT" origin/directory
git -C "$WT" rm -r -q --ignore-unmatch . && cp -r "$TREE"/. "$WT"/
git -C "$WT" add -A && git -C "$WT" commit -m "humanizer-ru X.Y.Z: plugin-only tree built from main $(git rev-parse --short HEAD)"
git -C "$WT" push origin directory && git worktree remove --force "$WT"
```

Дальше владелец нажимает Validate на портале (Repository `Vladimir-Human/humanizer-ru`, Branch or
tag `directory`) и отправляет плагин. Validate на `directory @ f63efc2` и подача записаны в
`.grace/verification/index.xml`. Результат скана после подачи и решение ревьюера владелец приносит
скринами: запиши их в `G-DIRECTORY-PORTAL`.

Старый пакет `humanizer-ru` и его сервер остаются в `legacy-v3`. Новые wheel и stdio-адаптер собираются отдельно; переносить код и метаданные старого пакета нельзя.
