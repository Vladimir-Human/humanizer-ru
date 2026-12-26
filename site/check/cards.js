/* START_MODULE_CONTRACT
 * PURPOSE: Local editorial guidance cards for three style signals (kantselyarit, empty_opener,
 *          unique) on site/check/: each card shows a safe edit, a counterexample explaining
 *          why another edit should be rejected, and when to keep the original wording.
 * SCOPE: Browser (window.HumanizerCards) and Node (module.exports); read-only static data,
 *        zero dependencies, never mutates text or linter scores.
 * DEPENDS: None; rule IDs match site/check/rules.json (kantselyarit, empty_opener, unique).
 * LINKS: M-SITE-CHECK; R-LINT-STYLE.
 * END_MODULE_CONTRACT
 * START_MODULE_MAP
 * CARDS: frozen map of ruleId -> editorial card data (before, goodAfter, badAfter, keepExample).
 * REQUEST_INTENT_TIP: concise editorial note on checking request intent ("можно ли" vs "что можно").
 * getCard(ruleId): lookup card by linter phrase ID.
 * listCards(): ordered list of the three cards by sign number.
 * END_MODULE_MAP
 */
(function (root, factory) {
    "use strict";
    if (typeof module === "object" && module.exports) {
        module.exports = factory();
    } else {
        root.HumanizerCards = factory();
    }
}(typeof window !== "undefined" ? window : globalThis, function () {
    "use strict";

    // START_BLOCK_CARDS
    const CARDS = Object.freeze({
        empty_opener: Object.freeze({
            id: "empty_opener",
            sign: 1,
            title: "Пустая подводка",
            before: "Важно отметить, что автобус приходит в 8:00.",
            goodAfter: "Автобус приходит в 8:00.",
            goodNote: "Убираем пустую вводную и сразу начинаем с сути: действие и время 8:00 сохранены.",
            badAfter: "Автобус уходит в 8:00.",
            badNote: "Меняет действие («приходит» на «уходит»), хотя время 8:00 осталось прежним.",
            keepExample: "В инструкции сказано дословно: «Важно отметить, что автобус приходит в 8:00».",
            keepNote: "Сохраните вводную, если она входит в приведённую дословно инструкцию или цитату."
        }),
        unique: Object.freeze({
            id: "unique",
            sign: 3,
            title: "«Уникальный»",
            before: "Уникальная экскурсия начинается в 10:00.",
            goodAfter: "Экскурсия начинается в 10:00.",
            goodNote: "В рекламном тексте без основания для оценки убираем пустой эпитет и сохраняем время 10:00.",
            badAfter: "Лучшая экскурсия начинается в 10:00.",
            badNote: "Добавляет сравнение («лучшая») без подтверждённого основания.",
            keepExample: "Название «Уникальная экскурсия» или термин «уникальный идентификатор».",
            keepNote: "В собственном названии «Уникальная экскурсия» или в термине «уникальный идентификатор» слово может быть существенным."
        }),
        kantselyarit: Object.freeze({
            id: "kantselyarit",
            sign: 4,
            title: "Канцелярит",
            before: "Если бюджет согласуют, осуществят оптимизацию маршрутов.",
            goodAfter: "Если бюджет согласуют, маршруты оптимизируют.",
            goodAlt: "Маршруты оптимизируют, если бюджет согласуют.",
            goodNote: "Канцелярский оборот заменён прямым глаголом: условие сохранено, новый исполнитель не придуман. Перестановка частей фразы тоже сохраняет смысл.",
            badAfter: "Если бюджет согласуют, мы оптимизируем маршруты.",
            badNote: "«Мы оптимизируем» приписывает работу говорящему, хотя в исходнике исполнитель не назван. Автоматическая сверка фактов такой вариант пропустит — это граница проверки. Также нельзя терять условие «если бюджет согласуют».",
            keepExample: "В протоколе указано: «Осуществят оптимизацию маршрутов после согласования бюджета».",
            keepNote: "В дословной цитате оставьте исходное выражение без сокращения."
        })
    });

    const CARD_ORDER = Object.freeze(["empty_opener", "unique", "kantselyarit"]);

    const REQUEST_INTENT_TIP = Object.freeze({
        title: "Проверка смысла просьбы",
        before: "Напишите, можно ли отложить выпуск.",
        badAfter: "Напишите, что выпуск можно отложить.",
        note: "Подберите возможный ответ на исходную фразу («Нет, нельзя»). Если после правки такой ответ противоречит просьбе, верните исходную конструкцию."
    });

    function getCard(ruleId) {
        if (typeof ruleId !== "string") return null;
        return Object.prototype.hasOwnProperty.call(CARDS, ruleId) ? CARDS[ruleId] : null;
    }

    function listCards() {
        return CARD_ORDER.map(id => CARDS[id]);
    }
    // END_BLOCK_CARDS

    return {
        CARDS,
        CARD_IDS: CARD_ORDER,
        REQUEST_INTENT_TIP,
        getCard,
        listCards
    };
}));
