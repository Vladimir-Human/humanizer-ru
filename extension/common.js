(() => {
  "use strict";
  if (globalThis.HumanizerUI) return;
  const api = globalThis.browser || globalThis.chrome;
  function settings(o = {}) {
    const valid = Number.isFinite(o.low) && Number.isFinite(o.high) &&
      o.low >= 0 && o.low < o.high;
    return {lang: o.lang === "en" ? "en" : "ru", low: valid ? o.low : 3, high: valid ? o.high : 6};
  }
  async function read() { return settings(await api.storage.local.get(["lang", "low", "high"])); }
  function tr(o, ru, en) { return o.lang === "en" ? en : ru; }
  function style(text, rawRules, o) {
    const engine = globalThis.RuSlop;
    const rules = engine.loadRules(rawRules);
    const result = engine.lint(text, rules);
    const marks = engine.annotate(text, rules);
    const spans = Array.isArray(marks) ? marks : marks.spans;
    if (!Array.isArray(spans)) throw new Error("annotate: unsupported result");
    const band = result.score < o.low ? tr(o, "низкий", "low") :
      result.score < o.high ? tr(o, "средний", "medium") : tr(o, "высокий", "high");
    const rows = [engine.LEVEL_TEXT[result.level] + " · " + result.score + " · " + band,
      tr(o, "Это признаки стиля, не вывод об авторстве.", "Style signals, not a claim of authorship.")];
    for (const s of spans) rows.push(String(s.line) + ": " + s.name + (s.hint ? " · " + s.hint : ""));
    return {text: rows.join("\n"), band: result.score < o.low ? "low" : result.score < o.high ? "mid" : "high"};
  }
  function clean(source) {
    const result = globalThis.RuSlop.cleanPaste(source);
    if (!result || typeof result.text !== "string" || !result.counts) throw new Error("cleanPaste");
    return result;
  }
  function counts(result) {
    return Object.entries(result.counts).map(([name, n]) => name + ": " + n).join(", ");
  }
  async function rules() {
    // Always called in an extension page, never in the page's network context.
    const r = await fetch(api.runtime.getURL("rules.json"), {credentials: "omit", redirect: "error"});
    if (!r.ok) throw new Error("rules.json");
    return r.json();
  }
  function facts(win) {
    // The studio and packaged popup load the same facts.js asset. Read its own export
    // without enumerating unrelated globals or executing getters on the page.
    const engine = Object.getOwnPropertyDescriptor(win, "HumanizerFacts")?.value;
    if (typeof Object.getOwnPropertyDescriptor(engine || {}, "compare")?.value !== "function")
      throw new Error("facts.js: missing HumanizerFacts.compare");
    return engine;
  }
  globalThis.HumanizerUI = Object.freeze({api, settings, read, tr, style, clean, counts, rules, facts});
})();
