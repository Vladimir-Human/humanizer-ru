(() => {
  "use strict";
  const U = globalThis.HumanizerUI, $ = id => document.getElementById(id);
  function labels() {
    const en = $("lang").value === "en";
    document.documentElement.lang = en ? "en" : "ru";
    for (const [id,ru,eng] of [["title","Настройки humanizer-ru","humanizer-ru settings"],
      ["langLabel","Язык подписей","UI language"],["lowLabel","Средний уровень с балла","Medium starts at"],
      ["highLabel","Высокий уровень с балла","High starts at"],["save","Сохранить","Save"]]) {
      $(id).textContent = en ? eng : ru;
    }
  }
  $("save").disabled = true;
  $("lang").addEventListener("change",labels);
  U.read().then(o => {
    $("lang").value = o.lang; $("low").value = o.low; $("high").value = o.high;
    labels(); $("save").disabled = false;
  }, () => { $("status").textContent = "Не удалось загрузить настройки."; });
  $("form").addEventListener("submit", async e => {
    e.preventDefault(); const lang = $("lang").value, low = $("low").valueAsNumber, high = $("high").valueAsNumber;
    const en = lang === "en";
    if (!(Number.isFinite(low) && Number.isFinite(high) && low >= 0 && low < high)) {
      $("status").textContent = en ? "High must exceed medium." : "Верхний порог должен быть больше нижнего."; return;
    }
    try {
      await U.api.storage.local.set({lang,low,high});
      $("status").textContent = en ? "Saved." : "Сохранено.";
    } catch (_) { $("status").textContent = en ? "Save failed." : "Сохранить не удалось."; }
  });
})();
