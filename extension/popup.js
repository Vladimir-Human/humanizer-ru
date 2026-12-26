(() => {
  "use strict";
  const U = globalThis.HumanizerUI, $ = id => document.getElementById(id);
  let opt = U.settings(), revision = 0, output = null;
  const t = (ru,en) => U.tr(opt,ru,en);
  function reset() {
    revision++; output = null; $("copy").hidden = true;
    $("result").textContent = ""; delete $("result").dataset.band; $("status").textContent = "";
  }
  $("source").addEventListener("input",reset); $("draft").addEventListener("input",reset);
  function show(text, message, band) {
    output = text; $("result").textContent = text;
    $("copy").hidden = !text.length; $("status").textContent = message;
    if (band) $("result").dataset.band = band;
  }
  async function action(kind) {
    reset();
    const rev = revision, source = $("source").value, draft = $("draft").value;
    if (!source.length || (kind === "compare" && !draft.length)) {
      $("status").textContent = t("Заполните нужные поля.", "Enter text in the required fields."); return;
    }
    try {
      if (kind === "style") {
        const rules = await U.rules();
        if (revision !== rev) return;
        const report = U.style(source,rules,opt);
        show(report.text,t("Проверка стиля завершена.", "Style check complete."),report.band);
      } else if (kind === "clean") {
        const r = U.clean(source);
        show(r.text, source === r.text ? t("Изменений нет.", "No changes.") :
          t("Очищенная копия. Изменения: ", "Cleaned copy. Changes: ") + U.counts(r));
      } else {
        const engine = U.facts(globalThis);
        const result = engine.compare(source,draft);
        if (![result.errors,result.checks].every(Array.isArray)) throw new Error("compare");
        // The detail alone can be identical for a lost and an added amount.
        const kinds = {
          lost:t("Потеря","Missing"), added:t("Добавление","Added"), changed:t("Изменение","Changed"),
          unit:t("Смена единицы","Unit changed"), swap:t("Перестановка","Swapped"),
          inverted:t("Инверсия","Reversed"), fewer:t("Меньше упоминаний","Fewer mentions"),
          hedge:t("Потеря оговорки","Qualifier lost"), negation:t("Отрицание","Negation")
        };
        const rows = [];
        for (const [title, entries] of [
          [t("Ошибки","Errors"), result.errors],
          [t("Проверить вручную","Review manually"), result.checks],
          [t("Служебные строки","Service lines"), result.service || []]
        ]) {
          rows.push(title + ": " + entries.length);
          for (const v of entries) {
            const kind = entries === result.errors ? kinds[v.kind] || v.kind :
              entries === result.checks && v.kind === "lost" ? t("Возможная потеря","Possibly missing") :
              entries === result.checks && v.kind === "added" ? t("Возможное добавление","Possibly added") : "";
            const item = typeof v === "string" ? v : [kind, v.what, v.detail].filter(Boolean).join(": ");
            rows.push("• " + (item || JSON.stringify(v)));
          }
        }
        show(rows.join("\n"), t("Сверка завершена. Это не проверка по источникам.",
          "Comparison complete. This does not verify the sources."));
      }
    } catch (_) {
      if (rev === revision) $("status").textContent = t("Не удалось выполнить локальную проверку. Закройте и снова откройте окно.",
        "Local check failed. Close and reopen the popup.");
    }
  }
  for (const id of ["style","clean","compare"]) $(id).addEventListener("click", () => void action(id));
  $("options").addEventListener("click", () => void U.api.runtime.openOptionsPage());
  $("copy").addEventListener("click", async () => {
    if (output === null) return;
    const rev = revision;
    try { await navigator.clipboard.writeText(output);
      if (rev === revision) $("status").textContent = t("Скопировано.", "Copied.");
    } catch (_) { if (rev === revision) $("status").textContent = t("Не удалось скопировать.", "Copy failed."); }
  });
  U.read().then(o => {
    opt = o; document.documentElement.lang = o.lang;
    if (o.lang === "en") {
      const words = {sourceLabel:"Source text",style:"Check style",clean:"Preview cleanup",
        factsTitle:"Compare two texts",draftLabel:"Edited text",compare:"Compare facts",copy:"Copy result",options:"Settings"};
      for (const [id,word] of Object.entries(words)) $(id).textContent = word;
    }
  }, () => { $("status").textContent = "Настройки недоступны. Используются стандартные."; });
  U.api.tabs.query({active:true,currentWindow:true}).then(([tab]) => tab &&
    U.api.action.setBadgeText({tabId:tab.id,text:""})).catch(() => {});
})();
