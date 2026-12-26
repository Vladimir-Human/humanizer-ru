/* global browser, chrome */
"use strict";
const api = globalThis.browser || globalThis.chrome;
const tickets = new Map();
const site = "https://vladimir-human.github.io/humanizer-ru/check/";
function discardWindow(id) {
  for (const [tab, item] of tickets) if (item.window === id) tickets.delete(tab);
}
api.tabs.onActivated.addListener(({windowId}) => discardWindow(windowId));
api.windows.onFocusChanged.addListener(() => tickets.clear());
api.tabs.onRemoved.addListener(id => tickets.delete(id));
api.tabs.onUpdated.addListener((id, changes) => {
  if (changes.status === "loading" || changes.url) tickets.delete(id);
});
async function current(id, item) {
  if (!item || tickets.get(id) !== item) return false;
  const win = await api.windows.get(item.window);
  const [tab] = await api.tabs.query({active: true, windowId: item.window});
  return win.focused && tab?.id === id && tickets.get(id) === item;
}
function menuLabels(lang) {
  return lang === "en" ? ["Check style (humanizer-ru)", "Clean selection (humanizer-ru)"] :
    ["Проверить стиль (humanizer-ru)", "Очистить выделенный текст (humanizer-ru)"];
}
api.storage.onChanged.addListener((delta, area) => {
  if (area !== "local" || !delta.lang) return;
  const names = menuLabels(delta.lang.newValue);
  for (const [i,id] of ["style","clean"].entries()) {
    globalThis.chrome.contextMenus.update(id,{title:names[i]}, () => { void globalThis.chrome.runtime.lastError; });
  }
});
api.runtime.onInstalled.addListener(() => {
  // removeAll callback works on both APIs via chrome.* (Firefox also exposes it).
  const menu = globalThis.chrome.contextMenus;
  menu.removeAll(() => {
    if (globalThis.chrome.runtime.lastError) return;
    const create = lang => {
      const names = menuLabels(lang);
      menu.create({id:"style", title:names[0], contexts:["selection"]});
      menu.create({id:"clean", title:names[1], contexts:["editable"]});
    };
    api.storage.local.get("lang").then(o => create(o.lang), () => create("ru"));
  });
});
async function run(info, tab) {
  if (!Number.isInteger(tab?.id) || !["clean", "style"].includes(info.menuItemId)) return;
  const id = tab.id;
  const frame = info.frameId ?? 0;
  const item = {frame, window: tab.windowId, token: crypto.randomUUID()};
  tickets.set(id, item);
  try {
    if (!await current(id, item)) return;
    await api.scripting.executeScript({target: {tabId: id, frameIds: [frame]},
      files: ["engine.js", "common.js", "transaction.js", "content.js"]});
    if (!await current(id, item)) return;
    await api.tabs.sendMessage(id, {kind: "begin", token: item.token, action: info.menuItemId,
      selected: typeof info.selectionText === "string" ? info.selectionText : ""},
      {frameId: frame});
  } catch (_) {
    if (tickets.get(id) === item) {
      tickets.delete(id);
      // Protected browser pages reject injection. The action popup remains usable.
      try { await api.action.setBadgeText({tabId: id, text: "!"}); } catch (_) {}
    }
  }
}
api.contextMenus.onClicked.addListener((info, tab) => { void run(info, tab); });
api.runtime.onMessage.addListener((msg, sender, respond) => {
  if (sender.id !== api.runtime.id || !sender.tab || !msg ||
      !["guard", "rules", "site", "drop"].includes(msg.kind)) return false;
  const id = sender.tab.id, item = tickets.get(id);
  if (!item || item.token !== msg.token || item.frame !== sender.frameId ||
      item.window !== sender.tab.windowId) { respond({ok: false}); return false; }
  if (msg.kind === "drop") { tickets.delete(id); respond({ok: true}); return false; }
  (async () => {
    if (!await current(id, item)) return {ok: false};
    if (msg.kind === "rules") {
      const r = await fetch(api.runtime.getURL("rules.json"), {credentials: "omit", redirect: "error"});
      if (!r.ok) return {ok: false};
      const data = await r.json();
      return await current(id, item) ? {ok: true, data} : {ok: false};
    }
    if (msg.kind === "site") await api.tabs.create({url: site});
    return {ok: true};
  })().then(respond, () => respond({ok: false}));
  return true;
});
