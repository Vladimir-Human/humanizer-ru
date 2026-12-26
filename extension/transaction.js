(() => {
  "use strict";
  if (globalThis.HumanizerTransaction) return;
  // A transaction belongs to one surface. The guard is asynchronous; the final local
  // validation and write must happen in the same turn, without yielding to another task.
  function create(surface, source, next, guard) {
    let phase = "preview", epoch = 0, busy = false;
    function cancel() { epoch++; phase = "closed"; }
    async function change(undo) {
      const expected = undo ? "applied" : "preview";
      if (busy || phase !== expected) return "unavailable";
      if (!source.length || source === next) return "unchanged";
      busy = true;
      const ticket = epoch;
      try {
        if (!await guard() || ticket !== epoch || phase !== expected ||
            !surface.valid(undo)) { cancel(); return "stale"; }
        // beforeinput may synchronously cancel the edit, change the field or close the panel.
        if (!surface.before(undo) || ticket !== epoch || phase !== expected ||
            !surface.valid(undo)) { cancel(); return "stale"; }
        if (!surface.write(undo)) { cancel(); return "stale"; }
        phase = undo ? "closed" : "applied";
        return undo ? "undone" : "applied";
      } catch (_) { cancel(); return "stale"; } finally { busy = false; }
    }
    return Object.freeze({apply: () => change(false), undo: () => change(true), cancel});
  }
  globalThis.HumanizerTransaction = Object.freeze({create});
})();
