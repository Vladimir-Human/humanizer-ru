(() => {
  "use strict";
  if (globalThis.__humanizerPanelInstalled) return;
  globalThis.__humanizerPanelInstalled = true;
  const U = globalThis.HumanizerUI, api = U.api;
  let active = null;
  const sheet = `:host { all: initial; color-scheme: light; }
  section { box-sizing:border-box; position:fixed; z-index:2147483647; right:8px; bottom:8px;
    max-inline-size:min(36rem,calc(100vw - 16px)); max-block-size:75vh; overflow:auto;
    background:#fff; color:#14232c; padding:14px; border:2px solid #294660; border-radius:8px;
    font:16px/1.4 system-ui,sans-serif; box-shadow:0 4px 24px #0004; }
  h2 {margin:0; font:600 1.05rem system-ui} pre {white-space:pre-wrap; overflow-wrap:anywhere; font:inherit;}
  button {font:inherit; margin:3px; padding:4px 8px} button:focus-visible {outline:3px solid #234ca3}
  pre[data-band=high]{border-inline-start:4px solid #973515;padding-inline-start:8px}
  pre[data-band=mid]{border-inline-start:4px solid #875812;padding-inline-start:8px}
  pre[data-band=low]{border-inline-start:4px solid #267044;padding-inline-start:8px}`;
  function send(s, kind) { return api.runtime.sendMessage({kind, token: s.token}); }
  function stop(s, drop = true) {
    if (active !== s) return;
    s.tx?.cancel(); s.abort.abort(); s.observer?.disconnect(); s.host.remove(); active = null;
    if (drop) void send(s, "drop").catch(() => {});
  }
  function button(s, title, f, key = null) {
    const b = document.createElement("button"); b.type = "button"; b.textContent = title;
    // Mouse focus on an ordinary button can collapse a live DOM range.
    b.addEventListener("mousedown", e => e.preventDefault());
    b.addEventListener("click", e => {
      if (e.isTrusted && active === s) Promise.resolve(f()).catch(() => stale(s));
    });
    if (key) {
      b.title = "Ctrl + Alt + " + key;
      b.setAttribute("aria-keyshortcuts", "Control+Alt+" + key);
      document.addEventListener("keydown", e => {
        if (active === s && e.isTrusted && !e.repeat && !e.defaultPrevented &&
            e.ctrlKey && e.altKey && !e.shiftKey && !e.metaKey && e.key === key && !b.disabled) {
          e.preventDefault(); Promise.resolve(f()).catch(() => stale(s));
        }
      }, {signal:s.abort.signal});
    }
    s.buttons.append(b); return b;
  }
  function stale(s) {
    if (active !== s) return;
    s.invalid = true; s.tx?.cancel();
    for (const b of s.buttons.children) if (b !== s.close) b.disabled = true;
    s.status.textContent = U.tr(s.opt, "Результат устарел. Выделите текст и начните заново.",
      "The selection is stale. Select the text and start again.");
  }
  function field(el) {
    return el instanceof HTMLTextAreaElement ||
      el instanceof HTMLInputElement && ["text", "search", "tel", "url"].includes(el.type);
  }
  function deepFocus() {
    let el = document.activeElement;
    while (el?.shadowRoot?.activeElement) el = el.shadowRoot.activeElement;
    return el;
  }
  function snapshot(selected, editing) {
    if (!selected) return null;
    const el = deepFocus();
    if (field(el)) {
      const a = el.selectionStart, b = el.selectionEnd;
      if (!Number.isInteger(a) || a === b || el.value.slice(a,b) !== selected) return null;
      return {el, node: null, value: el.value, a, b, direction: el.selectionDirection,
        writable: !el.readOnly && !el.disabled};
    }
    if (el instanceof HTMLInputElement) return null; // includes passwords
    const sel = window.getSelection();
    if (!sel || sel.rangeCount !== 1 || sel.isCollapsed || sel.toString() !== selected) return null;
    const r = sel.getRangeAt(0), node = r.startContainer;
    if (editing && node === r.endContainer && node.nodeType === Node.TEXT_NODE &&
        node.parentElement?.isContentEditable) {
      let host = node.parentElement;
      while (host.parentElement?.isContentEditable) host = host.parentElement;
      const backward = sel.anchorOffset > sel.focusOffset;
      // Selection.toString() can collapse spaces. Only offer replaceData and
      // undo when the preview represents the exact characters at these offsets.
      const writable = node.data.slice(r.startOffset, r.endOffset) === selected;
      return {el: host, node, value: node.data, a: r.startOffset, b: r.endOffset, backward, writable};
    }
    return {el: null, range: r.cloneRange(), aNode: r.startContainer, bNode: r.endContainer,
      a: r.startOffset, b: r.endOffset, writable: false};
  }
  function rangeAt(aNode, bNode, a, b) {
    const sel = window.getSelection();
    if (!sel || sel.rangeCount !== 1) return false;
    const r = sel.getRangeAt(0);
    return r.startContainer === aNode && r.endContainer === bNode && r.startOffset === a && r.endOffset === b;
  }
  function exact(s, snap, after, next) {
    if (active !== s || s.invalid || document.hidden || !document.hasFocus() || !s.host.isConnected) return false;
    if (s.observer?.takeRecords().length) { stale(s); return false; }
    if (!snap.el) return snap.aNode.isConnected && snap.bNode.isConnected &&
      rangeAt(snap.aNode, snap.bNode, snap.a, snap.b) && snap.range.toString() === s.source;
    const {el, node, value, a, b} = snap;
    if (!el.isConnected || (node && (!el.contains(node) || !node.parentElement?.isContentEditable))) return false;
    const focus = deepFocus();
    if (focus !== s.host && focus !== el && !el.contains(focus)) return false;
    const expected = after ? value.slice(0, a) + next + value.slice(b) : value;
    const end = after ? a + next.length : b;
    if (node) return !el.closest("[inert]") && node.data === expected && rangeAt(node, node, a, end);
    return field(el) && (!snap.writable || (!el.readOnly && !el.disabled && !el.closest("[inert]"))) &&
      el.value === expected && el.selectionStart === a && el.selectionEnd === end;
  }
  function monitor(s, snap) {
    const {signal} = s.abort;
    if (snap.el) {
      document.addEventListener("input", e => {
        if (!s.own.has(e) && e.composedPath().includes(snap.el)) stale(s);
      }, {capture:true, signal});
    }
    const observed = snap.node ? snap.el : !snap.el ? snap.range.commonAncestorContainer : snap.el;
    s.observer = new MutationObserver(() => stale(s));
    s.observer.observe(observed, {subtree:true, childList:true, attributes:true, characterData:true});
    document.addEventListener("visibilitychange", () => { if (document.hidden) stale(s); }, {signal});
    window.addEventListener("pagehide", () => stop(s), {signal});
    window.addEventListener("popstate", () => stale(s), {signal});
    window.addEventListener("hashchange", () => stale(s), {signal});
  }
  function surface(s, snap, next) {
    const {el, node, a, b} = snap;
    return {
      valid: undo => exact(s, snap, undo, next),
      before: undo => el.dispatchEvent(new InputEvent("beforeinput", {bubbles:true, composed:true,
        cancelable:true, inputType:undo ? "historyUndo" : "insertReplacementText",
        data:undo ? null : next})),
      write: undo => {
        const text = undo ? s.source : next, end = undo ? a + next.length : b;
        if (!node) {
          el.setRangeText(text, a, end, "select");
          if (undo) el.setSelectionRange(a, a + text.length, snap.direction || "none");
        } else {
          node.replaceData(a, end - a, text);
          s.observer.takeRecords(); // only our synchronous CharacterData mutation
          const sel = window.getSelection(), edge = a + text.length;
          sel.setBaseAndExtent(node, snap.backward ? edge : a, node, snap.backward ? a : edge);
        }
        const e = new InputEvent("input", {bubbles:true, composed:true,
          inputType:undo ? "historyUndo" : "insertReplacementText", data:undo ? null : text});
        s.own.add(e); el.dispatchEvent(e);
        // A controlled field may have synchronously rejected or transformed the value.
        return exact(s, snap, !undo, next);
      }
    };
  }
  async function begin(msg) {
    if (active) stop(active);
    const snap = snapshot(msg.selected, msg.action === "clean");
    const host = document.createElement("div"), root = host.attachShadow({mode:"closed"});
    const css = new CSSStyleSheet(); css.replaceSync(sheet); root.adoptedStyleSheets = [css];
    const box = document.createElement("section"), h = document.createElement("h2");
    h.textContent = "humanizer-ru"; box.setAttribute("role", "region"); box.setAttribute("aria-label", "humanizer-ru");
    const status = document.createElement("p"); status.setAttribute("role", "status");
    const pre = document.createElement("pre"), buttons = document.createElement("div");
    box.append(h, status, pre, buttons); root.append(box);
    (document.body || document.documentElement).append(host);
    const s = {token:msg.token, host, pre, status, buttons, source:msg.selected,
      opt:U.settings(), abort:new AbortController(), invalid:false, own:new WeakSet()};
    active = s;
    s.close = button(s, "Закрыть", () => stop(s));
    document.addEventListener("keydown", e => {
      if (e.isTrusted && active === s && e.key === "Escape") { e.preventDefault(); stop(s); }
    }, {signal:s.abort.signal});
    if (snap) monitor(s, snap);
    const opt = await U.read(); if (active !== s || s.invalid) return;
    s.opt = opt; const t = (ru,en) => U.tr(opt,ru,en);
    box.lang = opt.lang; s.close.textContent = t("Закрыть","Close");
    if (!snap) { status.textContent = t("Нужно непустое выделение. Текст не изменён.", "Select nonempty text. Nothing changed."); return; }
    if (!exact(s, snap, false, "")) { stale(s); return; }
    if (msg.action === "style") {
      const reply = await send(s, "rules");
      if (!reply?.ok || !exact(s, snap, false, "")) { stale(s); return; }
      const report = U.style(s.source, reply.data, opt);
      pre.textContent = report.text; pre.dataset.band = report.band;
      status.textContent = t("Проверка выделения", "Selection check");
      button(s, t("Скопировать выделение", "Copy selection"), async () => {
        if (!exact(s,snap,false,"")) { stale(s); return; }
        await navigator.clipboard.writeText(s.source);
        status.textContent = t("Скопировано. Вставьте текст на сайте вручную.", "Copied. Paste on the site yourself.");
      });
      button(s, t("Открыть сайт без текста", "Open site without text"), async () => {
        if (!exact(s,snap,false,"") || !(await send(s,"site"))?.ok) stale(s);
      });
      return;
    }
    const result = U.clean(s.source), next = result.text;
    pre.textContent = t("Было:\n","Before:\n") + s.source + t("\n\nСтанет:\n","\n\nAfter:\n") + next;
    if (!snap.writable) {
      status.textContent = t("Только просмотр: сложная разметка или поле недоступно для записи.",
        "Preview only: complex markup or read-only control."); return;
    }
    if (next === s.source) { status.textContent = t("Изменений нет.", "No changes."); return; }
    status.textContent = t("Предпросмотр. Изменения: ", "Preview. Changes: ") + U.counts(result);
    s.tx = globalThis.HumanizerTransaction.create(surface(s,snap,next), s.source, next,
      async () => (await send(s,"guard"))?.ok === true);
    const apply = button(s, t("Применить к выделению", "Apply to selection"), async () => {
      const outcome = await s.tx.apply();
      if (outcome === "unavailable") return;
      if (outcome !== "applied") { stale(s); return; }
      apply.disabled = true; undo.disabled = false;
      status.textContent = t("Применено. Можно вернуть исходный текст.", "Applied. You can undo this edit.");
    }, "Enter");
    const undo = button(s, t("Отменить правку","Undo edit"), async () => {
      const outcome = await s.tx.undo();
      if (outcome === "unavailable") return;
      if (outcome !== "undone") { stale(s); return; }
      undo.disabled = true; status.textContent = t("Исходное выделение восстановлено.", "Original selection restored.");
    }, "Backspace"); undo.disabled = true;
    const hint = document.createElement("small");
    hint.textContent = t("Применить: Ctrl+Alt+Enter. Вернуть: Ctrl+Alt+Backspace. Закрыть: Esc.",
      "Apply: Ctrl+Alt+Enter. Undo: Ctrl+Alt+Backspace. Close: Esc.");
    box.append(hint);
  }
  api.runtime.onMessage.addListener((msg, sender, respond) => {
    if (sender.id !== api.runtime.id || sender.tab || msg?.kind !== "begin" ||
        !["style","clean"].includes(msg.action) || typeof msg.selected !== "string") return false;
    begin(msg).then(() => respond(true), () => {
      if (active?.token === msg.token) {
        stale(active);
        active.status.textContent = "Не удалось завершить операцию. Проверьте выделение и повторите.";
      }
      respond(false);
    });
    return true;
  });
})();
