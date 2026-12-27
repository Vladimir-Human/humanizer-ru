"""Required Chromium E2E. Run from a checkout; never attach to a running browser."""
import argparse
import contextlib
import hashlib
import json
import mimetypes
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
NEED = {
    "background.js", "common.js", "transaction.js", "content.js", "manifest.json",
    "popup.html", "popup.js", "options.html", "options.js", "ui.css", "engine.js",
    "facts.js", "rules.json", *("icons/%d.png" % n for n in (16, 32, 48, 128)),
}
ALLOWED = NEED | {"facts_data.json"}
PERMS = {"contextMenus", "activeTab", "scripting", "storage", "clipboardWrite"}
ASSETS = {
    "/check/": "check/index.html", "/sverka/": "sverka/index.html",
    **{"/check/" + n: "check/" + n for n in ("rules.json", "engine.js", "facts.js", "cards.js", "facts_data.json")},
    **{"/sverka/" + n: "sverka/" + n for n in ("notes.js", "diff.js", "prompt.txt")},
}
FIXTURE = """<!doctype html><html lang=ru><meta charset=utf-8>
<title>Локальная проверка</title><label>Текст<textarea id=edit></textarea></label>
<p id=rich contenteditable=true>до мо&#8203;ре после</p></html>""".encode()
DIRTY = "мо\u200bре"
CLEAN = "море"
SITE_MARK = "private-" + uuid.uuid4().hex
SUMMARY = []


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def accepted_zip(zpath, dest):
    require(zpath.is_file(), "Missing extension ZIP: " + str(zpath))
    dest.mkdir()
    with zipfile.ZipFile(zpath) as z:
        names = z.namelist()
        require(NEED <= set(names) <= ALLOWED and len(names) == len(set(names)),
                "Unexpected, missing or duplicate Chromium ZIP paths")
        require(sum(i.file_size for i in z.infolist()) <= 32 << 20, "Oversize ZIP")
        for item in z.infolist():
            require(not item.flag_bits & 1 and (item.external_attr >> 28) in (0, 8),
                    "Not an ordinary unencrypted packaged file")
            target = dest.joinpath(*item.filename.split("/"))
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(z.read(item))
    m = json.loads((dest / "manifest.json").read_text("utf-8"))
    require(m["manifest_version"] == 3 and m["version"] != "0.0.0"
            and m["background"] == {"service_worker": "background.js"}
            and m["action"]["default_popup"] == "popup.html" and set(m["permissions"]) == PERMS,
            "Unexpected MV3 product")
    require(not any(k in m for k in ("host_permissions", "optional_host_permissions",
                "content_scripts", "externally_connectable", "web_accessible_resources")),
            "Accepted extension has wider access than the tested scope")
    SUMMARY.append({"chromium_zip": sha(zpath.read_bytes()), "version": m["version"]})
    return m


class Server(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, status, body, typ):
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (OSError, ConnectionError):
                pass

    def forbidden(self):
        if self.server.deny and self.command == "POST" and self.path in self.server.probes:
            self.server.probes[self.path].add("nonforwarding proxy")
        else:
            u = urlsplit(self.path)
            dest = self.path if self.command == "CONNECT" else u.netloc
            self.server.rejected.append((self.command, dest if self.server.deny else "fixture"))
        self.close_connection = True
        self.answer(403, b"", "text/plain")

    do_POST = do_PUT = do_DELETE = do_PATCH = do_CONNECT = do_OPTIONS = forbidden

    def do_GET(self):
        if self.server.deny:
            self.forbidden()
            return
        if self.headers.get("Host") != self.server.address or self.path not in (
                set(ASSETS) | {"/fixture", "/favicon.ico"}) or self.headers.get("Content-Length", "0") != "0":
            self.forbidden()
            return
        if self.path == "/fixture":
            self.answer(200, FIXTURE, "text/html;charset=UTF-8")
            return
        if self.path == "/favicon.ico":
            self.answer(204, b"", "image/x-icon")
            return
        rel = ASSETS[self.path]
        path = self.server.root / rel
        if not path.is_file() or path.resolve() != path:
            self.answer(404, b"", "text/plain")
            return
        self.answer(200, path.read_bytes(),
                    (mimetypes.guess_type(rel)[0] or "application/octet-stream") + ";charset=UTF-8")

    do_HEAD = do_GET


@contextlib.contextmanager
def server(root, deny=False):
    class CountedHTTP(ThreadingHTTPServer):
        connections = 0

        def get_request(self):
            client = super().get_request()
            self.connections += 1
            return client

    with CountedHTTP(("127.0.0.1", 0), Server) as http:
        http.root = root
        http.deny = deny
        http.rejected = []
        http.probes = {}
        http.address = "127.0.0.1:%d" % http.server_port
        thread = threading.Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield http
        finally:
            http.shutdown()
            thread.join(5)


# The replacement URL uses the reserved .invalid TLD. It is NOT a permitted
# destination: if Chromium attempts it, even through our deny proxy, the gate fails.
AUTOFILL_OFF_URL = "https://autofill-disabled.invalid/"
AUTOFILL_OFF_HOSTS = frozenset(("autofill-disabled.invalid", "autofill.googleapis.com",
                                "content-autofill.googleapis.com"))
AUTOFILL_OFF_FEATURE = "AutofillServerCommunication"
# Never calibrate a dictionary fetch in a blank profile. Chromium's
# spellcheck_hunspell_dictionary annotation follows the job across host changes.
HUNSPELL_DOWNLOAD_TAG = "117649486"
HUNSPELL_DOWNLOAD_HOST = "redirector.gvt1.com"


def disabled_features(argv):
    # Preserve the host Playwright build's feature switches, including field-trial
    # suffixes. Do not silently replace its long default list with a single name.
    items = [f for arg in argv if arg.startswith("--disable-features=")
             for f in arg.partition("=")[2].split(",") if f]
    return ",".join(dict.fromkeys([*items, AUTOFILL_OFF_FEATURE]))


def new_profile(profile):
    # All callers pass a different path under TemporaryDirectory. Never merge with
    # an existing browser profile, even if the caller accidentally supplies one.
    profile.mkdir(mode=0o700, exist_ok=False)
    d = profile / "Default"
    d.mkdir(mode=0o700)
    # Hunspell can fetch a dictionary on first edit or native context menu.
    # Clear both dictionary prefs: Chromium migrates the legacy language into
    # an empty modern list. The switch is profile-local, never an egress waiver.
    prefs = {"browser": {"enable_spellchecking": False},
             "spellcheck": {"dictionary": "", "dictionaries": [], "use_spelling_service": False},
             "autofill": {"profile_enabled": False, "credit_card_enabled": False},
             "credentials_enable_service": False, "profile": {"password_manager_enabled": False}}
    with (d / "Preferences").open("x", encoding="utf-8") as out:
        json.dump(prefs, out)


def launch(pw, profile, extension, site, proxy, netlog, *, features):
    opts = {}
    override = os.environ.get("HUMANIZER_CHROMIUM")
    if override is None:
        opts["channel"] = "chromium"
    else:
        path = Path(override)
        require(path.is_absolute() and path.is_file(), "HUMANIZER_CHROMIUM must name a local absolute executable")
        opts["executable_path"] = str(path)
    new_profile(profile)
    extra = ["--enable-automation", "--autofill-server-url=" + AUTOFILL_OFF_URL]
    if features is not None:
        extra.append("--disable-features=" + features)
    ctx = pw.chromium.launch_persistent_context(
        str(profile), headless=os.environ.get("HUMANIZER_HEADED") != "1", **opts,
        args=[*extra, "--disable-extensions-except=" + str(extension), "--load-extension=" + str(extension),
              "--log-net-log=" + str(netlog), "--net-log-capture-mode=Default",
              "--disable-background-networking", "--disable-component-update", "--no-first-run",
              "--disable-sync", "--disable-quic", "--disable-domain-reliability", "--force-renderer-accessibility",
              "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
              "--proxy-server=http://" + proxy.address,
              "--proxy-bypass-list=<-loopback>;" + site.address,
              "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
    ctx.set_default_timeout(8000)
    ctx.set_default_navigation_timeout(12000)
    return ctx


def feature_probe(pw, folder, fixture_extension, site, root):
    # No product or form is opened. A separate refusal-only proxy ensures this
    # configuration probe cannot enroll anything in the product background baseline.
    with server(root, deny=True) as isolated_proxy:
        with launch(pw, folder / "feature-profile", fixture_extension, site, isolated_proxy,
                    folder / "feature-net.json", features=None) as ctx:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            session = ctx.new_cdp_session(page)
            try:
                argv = session.send("Browser.getBrowserCommandLine")["arguments"]
                require("--autofill-server-url=" + AUTOFILL_OFF_URL in argv,
                        "Cannot verify the disposable configuration probe")
                return disabled_features(argv)
            finally:
                session.detach()


def check_autofill_flags(ctx, page, features):
    session = ctx.new_cdp_session(page)
    try:
        argv = session.send("Browser.getBrowserCommandLine")["arguments"]
    finally:
        session.detach()
    switches = [a for a in argv if a.startswith("--disable-features=")]
    effective = set(switches[-1].partition("=")[2].split(",")) if switches else set()
    require(set(features.split(",")).issubset(effective) and AUTOFILL_OFF_FEATURE in effective
            and "--autofill-server-url=" + AUTOFILL_OFF_URL in argv,
            "Autofill isolation switches missing or superseded")


def autofill_form_control(page):
    # Synthetic form in the loopback fixture, not patched product UI. Never submit.
    page.evaluate("""() => {
      const form = document.createElement('form');
      form.id = 'offline-address-control';
      form.onsubmit = e => e.preventDefault();
      for (const name of ['name', 'street-address', 'postal-code']) {
        const el = document.createElement('input');
        el.id = 'offline-' + name; el.name = name; el.autocomplete = name;
        form.append(el);
      }
      document.body.append(form);
    }""")
    for name, value in (("name", "Fixture " + SITE_MARK), ("street-address", "Not a real street"),
                        ("postal-code", "00000")):
        el = page.locator("#offline-" + name)
        el.focus()
        page.keyboard.type(value)
        page.keyboard.press("Tab")
        require(el.input_value() == value, "Synthetic form keyboard input failed")
    # Leave the form mounted through the actual popup/selection exercises so
    # deferred form classification can run. Navigation disposes of the fixture.


def app_worker(ctx):
    workers = [w for w in ctx.service_workers if w.url.startswith("chrome-extension://")]
    w = workers[0] if workers else ctx.wait_for_event("serviceworker", timeout=15000,
        predicate=lambda x: x.url.startswith("chrome-extension://"))
    origin = w.evaluate("() => chrome.runtime.getURL('')").rstrip("/")
    require(re.fullmatch(r"chrome-extension://[a-p]{32}", origin) and
            w.url == origin + "/background.js", "Wrong extension worker URL")
    return w, origin


def instrument(ctx, origin, ext, errors, probes=None):
    probes = {} if probes is None else probes
    def allowed(url):
        p = urlsplit(url)
        return (url.startswith(ext + "/") or p.scheme in ("data", "about")
                or (p.scheme + "://" + p.netloc == origin and p.path in set(ASSETS) | {"/fixture", "/favicon.ico"}
                    and not p.query and not p.fragment))

    def route(r):
        req = r.request
        if allowed(req.url) and req.method in ("GET", "HEAD") and not req.post_data:
            r.continue_()
        else:
            if req.url in probes and req.method == "POST":
                probes[req.url].add("route aborted")
            else:
                errors.append("blocked request: " + req.method + " " + urlsplit(req.url).scheme)
            r.abort()

    def deny_socket(ws):
        errors.append("blocked application websocket")
        ws.close(code=1008, reason="local fixture only")
    ctx.route_web_socket("**/*", deny_socket)
    ctx.route("**/*", route)
    def observe(req):
        if req.url in probes and req.method == "POST":
            probes[req.url].add("application request")
        elif not allowed(req.url) or req.method not in ("GET", "HEAD") or req.post_data:
            errors.append("unexpected observed request")
    ctx.on("request", observe)
    ctx.on("page", lambda p: p.on("pageerror", lambda e: errors.append("pageerror: " + str(e))))
    ctx.add_init_script("""window.__csp = []; document.addEventListener('securitypolicyviolation',
        e => window.__csp.push(e.effectiveDirective));""")
    # BrowserContext.route cannot intercept a worker's own fetch on every Chromium version.
    # The browser proxy denies upstream requests independently; the fixture rejects POST/query.
    # This is not an OS packet capture and does not claim to audit all Chromium internals.


def _events(netlog):
    """Read this disposable Chromium's URL-request lifetimes, including startup workers."""
    require(netlog.is_file() and netlog.stat().st_size <= 96 << 20,
            "Chromium NetLog absent or too large; attribution unavailable")
    data = json.loads(netlog.read_bytes())
    types = data["constants"]["logEventTypes"]
    alive, start = types["REQUEST_ALIVE"], types["URL_REQUEST_START_JOB"]
    source_type = data["constants"]["logSourceType"]["URL_REQUEST"]
    requests, tags = [], {}
    for e in data["events"]:
        s, p = e["source"], e.get("params") or {}
        if s["type"] != source_type:
            continue
        if e["type"] == alive and "traffic_annotation" in p:
            tags[s["id"]] = str(p["traffic_annotation"])
            require(tags[s["id"]] != HUNSPELL_DOWNLOAD_TAG,
                    "Hunspell dictionary download attempted in isolated Chromium")
        if e["type"] == start and "url" in p:
            requests.append((s["id"], p))
    require(requests, "No URL requests in NetLog; cannot attest startup coverage")
    rows = [(tags.get(i) or str(p.get("traffic_annotation") or ""), p) for i, p in requests]
    for tag, p in rows:
        # Never learn this from the blank control. Match the observed traffic
        # annotation even if a future build redirects the same job to another host.
        host = (urlsplit(p["url"]).hostname or "").lower().rstrip(".")
        require(host != HUNSPELL_DOWNLOAD_HOST and tag != HUNSPELL_DOWNLOAD_TAG,
                "Hunspell dictionary tag or external download host reached in isolated Chromium")
        require(host not in AUTOFILL_OFF_HOSTS and tag != "88863520",
                "Autofill server request attempted in isolated Chromium")
    return rows


def _net_signature(tag, p):
    u = urlsplit(p["url"])
    return (tag, p.get("method", ""), u.scheme, u.netloc.lower(), u.path)


def _application_origin(p, origin):
    # Browser-initiated navigations may lack initiator; partition information also counts.
    fields = (p.get(k, "") for k in ("initiator", "network_anonymization_key",
                                      "isolation_info", "site_for_cookies"))
    return any(origin in str(v) or "chrome-extension://" in str(v) for v in fields)


def _external(p, origin):
    u = urlsplit(p["url"])
    return u.scheme in ("http", "https", "ws", "wss") and (
        u.scheme + "://" + u.netloc != origin)


def background_control(pw, folder, fixture_extension, site, deny, origin, features):
    # Match this binary and network flags, but do not load the inspected product. The
    # fixed /fixture has no code, embedded URLs or user data. No external DNS/remote endpoints
    # are contacted. The same *nonforwarding* proxy is used in all three profiles.
    netlog = folder / "control-net.json"
    with launch(pw, folder / "control-profile", fixture_extension, site, deny, netlog, features=features) as ctx:
        p = ctx.new_page()
        check_autofill_flags(ctx, p, features)
        p.goto(origin + "/fixture")
        p.wait_for_timeout(3500)
    records = _events(netlog)
    require(any(p["url"] == origin + "/fixture" for _, p in records),
            "NetLog failed local HTTP observation control")
    # A hostname ALONE is never evidence of background traffic. Require the same
    # nonempty browser traffic annotation, method, destination AND path; explicitly
    # page/extension-initiated traffic always fails even if a signature matches.
    return {_net_signature(tag, p) for tag, p in records if tag and _external(p, origin)
            and not _application_origin(p, origin)}, set(deny.rejected)


def verify_netlog(netlog, origin, baseline, probes):
    checked = 0
    fixture_observed = False
    for tag, p in _events(netlog):
        url = p["url"]
        if url == origin + "/fixture":
            fixture_observed = True
        u = urlsplit(url)
        if (u.scheme + "://" + u.netloc) == origin:
            require(p.get("method") in ("GET", "HEAD") and not u.query and
                    u.path in set(ASSETS) | {"/fixture", "/favicon.ico"},
                    "Unexpected fixture job (including startup or worker)")
        if not _external(p, origin):
            continue
        known = bool(tag) and not _application_origin(p, origin) and _net_signature(tag, p) in baseline
        if url in probes and p.get("method") == "POST":
            require(not known, "Detector mistook a deliberate app POST for browser background")
            probes[url].add("netlog")
            continue
        require(known,
                "Unattributed or application-origin external request: "
                + str((p.get("method", "?"), urlsplit(url).hostname, tag or "no annotation")))
        checked += 1
    require(fixture_observed, "Product NetLog missed local fixture; attribution unavailable")
    return checked


def active_controls(ctx, worker, ext, origin, sink, probes):
    # Distinct, unpredictable endpoints on a real loopback listener. This listener is
    # deliberately NOT in the proxy bypass list. None of these strings are user data.
    page = ctx.new_page()
    tab = ctx.new_page()
    seen = []
    try:
        page.goto(origin + "/fixture")
        tab.goto(ext + "/options.html")
        for label, target in (("site", page), ("extension-page", tab), ("extension-worker", worker)):
            url = "http://" + sink.address + "/offline-control-" + label + "-" + uuid.uuid4().hex
            probes[url] = set()
            # No preflight; a refused JS promise alone is not evidence (e.g. CORS).
            target.evaluate("""async url => {try {
                await fetch(url, {method:'POST',mode:'no-cors',credentials:'omit',
                    body:'synthetic-egress-control',signal:AbortSignal.timeout(4000)});
            } catch (_) {} }""", url)
            seen.append(url)
    finally:
        page.close()
        tab.close()
    return seen


def detector_extension(folder, sink):
    # Test fixture only. The installed product's CSP is NEVER relaxed. This allows the
    # detector self-test to reach its interception layer instead of merely failing CSP.
    folder.mkdir()
    url = "http://" + sink.address
    manifest = {"manifest_version": 3, "name": "Offline detector control", "version": "1.0",
                "background": {"service_worker": "background.js"},
                "host_permissions": ["http://127.0.0.1/*"],
                "content_security_policy": {"extension_pages":
                    "script-src 'self'; object-src 'self'; connect-src 'self' " + url}}
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (folder / "background.js").write_text("chrome.runtime.onInstalled.addListener(() => {});",
                                          encoding="utf-8")
    (folder / "options.html").write_text("<!doctype html><title>Local control</title>",
                                         encoding="utf-8")


def popup_checks(ctx, w, ext, page):
    # An extension tab provides read access to the actual toolbar popup's Window (same origin).
    # No copying popup scripts into a fixture, and no assumption that a tab IS a toolbar popup.
    observer = ctx.new_page()
    observer.goto(ext + "/options.html")
    page.bring_to_front()
    w.evaluate("async () => { await chrome.action.openPopup(); }")
    # Hold the actual toolbar Window, not a tab and not "the first" view on later reads.
    # complete is after the deferred scripts that register the real click/input handlers.
    popup = observer.wait_for_function("""() => chrome.extension.getViews({type:'popup'})
        .find(p => p.location.href === chrome.runtime.getURL('popup.html') &&
                   p.document.readyState === 'complete' && p.document.getElementById('compare'))""")

    def interact(kind, source, draft="", *, terminal):
        job = popup.evaluate_handle("""(p,[kind,source,draft,terminal]) => {
            if (p.closed) throw Error('Toolbar popup closed before action');
            const d=p.document, el=id=>d.getElementById(id);
            if (kind === 'compare') d.querySelector('details').open=true;
            for (const [id,value] of [['source',source],['draft',draft]]) {
                el(id).value=value;
                el(id).dispatchEvent(new p.Event('input',{bubbles:true}));
            }
            const status=el('status'), result=el('result'), copy=el('copy');
            if (status.textContent || result.textContent || !copy.hidden)
                throw Error('Previous popup receipt survived input invalidation');
            const job={receipt:null};
            function capture() {
                const s=status.textContent;
                // A startup notice, a different action or an old generic status is not a receipt.
                if (s!==terminal && !s.startsWith('Не удалось выполнить локальную проверку.')) return;
                job.receipt=[s,result.textContent,copy.hidden,result.dataset.band || '',
                             el('source').value===source && el('draft').value===draft];
                changes.disconnect();
            }
            const changes=new p.MutationObserver(capture);
            job.stop=()=>changes.disconnect();
            changes.observe(status,{childList:true,characterData:true,subtree:true});
            el(kind).click();  // exactly one click; observe before it, including synchronous results
            capture();
            return job;
        }""", [kind, source, draft, terminal])
        try:
            receipt = observer.wait_for_function("job => job.receipt", arg=job, timeout=10000)
            try:
                message, text, copy_hidden, band, inputs_unchanged = receipt.json_value()
            finally:
                receipt.dispose()
        finally:
            job.evaluate("job => job.stop()")
            job.dispose()
        require(message == terminal, "Popup action reported failure: " + kind)
        require(inputs_unchanged, "Popup preview changed the submitted inputs: " + kind)
        require(copy_hidden == (not text), "Popup copy visibility differs from output: " + kind)
        return text, band

    # A bare UUID ending in e.g. 0a can create a Latin/Cyrillic word: the real
    # cleaner correctly folds that Latin a. Keep the privacy marker a separate token.
    for marker in ("private-0a", SITE_MARK):
        prefix = marker + " "
        r, _ = interact("clean", prefix + DIRTY,
                        terminal="Очищенная копия. Изменения: invisible: 1")
        require(r == prefix + CLEAN, "Popup failed to clean the actual input")
    r, _ = interact("clean", CLEAN, terminal="Изменений нет.")
    require(r == CLEAN, "Unchanged popup preview reused a previous result")

    style_done = "Проверка стиля завершена."
    r, band = interact("style", "Важно отметить, что поездка началась.", terminal=style_done)
    require("Пустая подводка" in r and "авторстве" in r and band in {"low", "mid", "high"},
            "Popup did not report the fixture's style finding")
    r, band = interact("style", "Редактор согласовал текст.", terminal=style_done)
    require("Пустая подводка" not in r and "авторстве" in r and band in {"low", "mid", "high"},
            "Popup retained the previous style finding")

    popup.evaluate("""p => {
        p.unrelatedHelpers={compare(){},render(){},receipt(){},receipt_hint(){}}; }""")
    facts_done = "Сверка завершена. Это не проверка по источникам."
    price = "Цена 120 рублей."
    r, _ = interact("compare", price, "Цена 850 рублей.", terminal=facts_done)
    require(re.search(r"(?m)^Ошибки: [1-9][0-9]*$", r) and "120" in r and "850" in r,
            "Popup failed to report the changed amounts")
    r, _ = interact("compare", price, price, terminal=facts_done)
    require(re.search(r"(?m)^Ошибки: 0$", r) and "850" not in r,
            "Popup retained errors from the previous comparison")
    r, band = interact("clean", "", terminal="Заполните нужные поля.")
    require(not r and not band, "Popup retained stale output on empty input")
    popup.evaluate("p => p.close()")
    popup.dispose()
    observer.close()
    page.bring_to_front()
    SUMMARY.append({"popup": "action.openPopup; verified popup view, cleanup, style, facts, empty"})


def try_begin(w, page, action, selected):
    # This is the sole simulated input boundary for selection: mimic onClicked's two
    # arguments. Do not inject content.js through the debugger; let production run()
    # execute its real chrome.scripting/tabs.sendMessage/token/guard/drop chain.
    page.bring_to_front()
    page.wait_for_function("document.hasFocus()")
    return w.evaluate("""async ([action,selected]) => {
      const [tab] = await chrome.tabs.query({active:true,lastFocusedWindow:true});
      if (!tab) throw Error('No active disposable tab');
      await run({menuItemId: action, selectionText: selected, frameId:0}, tab);
      return await chrome.action.getBadgeText({tabId:tab.id});
    }""", [action, selected])


def panel_text(session):
    # Read closed-shadow UI without reopening it or weakening the trusted click checks.
    root = session.send("DOM.getDocument", {"depth": -1, "pierce": True})["root"]
    def walk(n):
        yield n
        for k in ("children", "shadowRoots"):
            for c in n.get(k, ()):
                yield from walk(c)
    for n in walk(root):
        attrs = n.get("attributes", [])
        d = dict(zip(attrs[::2], attrs[1::2]))
        if n.get("nodeName") == "SECTION" and d.get("aria-label") == "humanizer-ru":
            return " ".join(t["nodeValue"] for t in walk(n) if t.get("nodeType") == 3)
    return ""


def until(page, call, label):
    limit = time.monotonic() + 8
    while time.monotonic() < limit:
        if call():
            return
        page.wait_for_timeout(35)
    raise RuntimeError("Timed out: " + label)


def enable_native_accessibility():
    # Starting org.a11y.Bus is not the same as opting into accessibility.
    # In a fresh XDG session the status properties are false. Activate the
    # assistive session before Chromium starts and before opening any menu.
    require(os.environ.get("GSETTINGS_BACKEND") == "memory",
            "Accessibility changes must stay in the disposable session")
    prefix = ["gdbus", "call", "--session", "--dest", "org.a11y.Bus",
              "--object-path", "/org/a11y/bus", "--method"]
    for name in ("IsEnabled", "ScreenReaderEnabled"):
        args = ["org.a11y.Status", name]
        subprocess.run(prefix + ["org.freedesktop.DBus.Properties.Set", *args, "<true>"],
                       check=True, timeout=5, stdout=subprocess.PIPE)
        result = subprocess.check_output(prefix + ["org.freedesktop.DBus.Properties.Get", *args],
                                         timeout=5)
        require(result.strip() == b"(<true>,)", "Cannot enable isolated AT-SPI " + name)


def focus_native_fixture(page, selected):
    # CDP activation chooses the tab, but is not proof of native X focus.
    # This runs on the private Xvfb server only (no EWMH/window manager needed).
    page.bring_to_front()
    title = page.title()
    require(title, "Native fixture window has no title")
    deadline = time.monotonic() + 5
    windows = []
    while time.monotonic() < deadline:
        result = subprocess.run(["xdotool", "search", "--onlyvisible", "--name",
                                 "^" + re.escape(title)], stdout=subprocess.PIPE, timeout=4)
        require(result.returncode in (0, 1), "Native fixture window search failed")
        windows = result.stdout.split()
        if len(windows) == 1:
            break
        page.wait_for_timeout(70)
    require(len(windows) == 1 and windows[0].isdigit(),
            "Expected one visible native fixture window")
    wid = windows[0].decode("ascii")
    subprocess.run(["xdotool", "windowfocus", "--sync", wid], check=True, timeout=4)
    name = subprocess.check_output(["xdotool", "getwindowfocus", "getwindowname"], timeout=4)
    require(name.decode("utf-8").startswith(title), "Native fixture did not take X focus")
    page.wait_for_function("""word => {
      if (!document.hasFocus()) return false;
      const e = document.activeElement;
      if (e instanceof HTMLTextAreaElement || e instanceof HTMLInputElement)
        return e.value.slice(e.selectionStart, e.selectionEnd) === word;
      return e.isContentEditable && getSelection().toString() === word;
    }""", arg=selected)


def native_begin(worker, page, action, selected):
    # Only used inside a new Linux Xvfb AND D-Bus session. AT-SPI activates a
    # browser menu item; no grants, JS injection or simulated onClicked arguments.
    import pyatspi
    require(action == "clean", "Unexpected native gesture")
    focus_native_fixture(page, selected)
    # XTest reaches the browser UI, unlike a renderer-targeted CDP key event.
    subprocess.run(["xdotool", "key", "--clearmodifiers", "Shift+F10"],
                   check=True, timeout=4)
    child_labels = {"Очистить выделенный текст (humanizer-ru)", "Clean selection (humanizer-ru)"}
    visible_menus, known_labels = set(), set()
    def find(labels):
        stack = [pyatspi.Registry.getDesktop(0)]
        while stack:
            obj = stack.pop()
            try:
                role = obj.getRoleName().lower()
                if "document" in role:
                    continue
                st = obj.getState()
                if "menu" in role:
                    name = (obj.name or "").strip()
                    showing = st.contains(pyatspi.STATE_SHOWING)
                    enabled = st.contains(pyatspi.STATE_ENABLED)
                    if showing:
                        visible_menus.add(role)
                    if name in child_labels | {"humanizer-ru"}:
                        known_labels.add((name, showing, enabled))
                    if name in labels and showing and enabled:
                        return obj
                stack.extend(obj[i] for i in range(obj.childCount))
            except (RuntimeError, AttributeError, IndexError):
                continue
        return None
    def activate(obj, group):
        # A successful AT-SPI doAction is not proof a Views submenu actually
        # opened. Use the visible, exact accessibility object's desktop bounds
        # to drive the real XTest pointer on the isolated display.
        state = obj.getState()
        require(state.contains(pyatspi.STATE_SHOWING) and state.contains(pyatspi.STATE_ENABLED),
                "Native menu item vanished before activation")
        bounds = obj.queryComponent().getExtents(pyatspi.DESKTOP_COORDS)
        width, height = map(int, subprocess.check_output(
            ["xdotool", "getdisplaygeometry"], timeout=4).split())
        x, y = bounds.x + bounds.width // 2, bounds.y + bounds.height // 2
        require(bounds.width > 0 and bounds.height > 0 and 0 <= x < width and 0 <= y < height,
                "Native menu item has no valid desktop bounds")
        command = ["xdotool", "mousemove", str(x), str(y)]
        if not group:
            command += ["click", "1"]
        subprocess.run(command, check=True, timeout=4)
    deadline = time.monotonic() + 8
    expanded = False
    while time.monotonic() < deadline:
        child = find(child_labels)
        if child is not None:
            activate(child, False)
            return
        if not expanded:
            parent = find({"humanizer-ru"})
            if parent is not None:
                activate(parent, True)
                expanded = True
        page.wait_for_timeout(70)
    raise RuntimeError("Chromium's real context-menu item not exposed by the isolated AT-SPI bus"
                       + "; applications=%d, visible_menu_roles=%r, expected_labels=%r"
                       % (pyatspi.Registry.getDesktop(0).childCount,
                          sorted(visible_menus), sorted(known_labels)))


def capture_checks(ctx, page, w, selector, begin=try_begin):
    session = ctx.new_cdp_session(page)
    original = SITE_MARK + " до " + DIRTY + " после"
    cleaned = original.replace(DIRTY, CLEAN)
    box = page.locator(selector)
    # Suppress the textarea's OS-dependent default for an *unhandled* shortcut (e.g.
    # after dismissal). Bubble at window, after the production document-level handler.
    page.evaluate("""() => window.addEventListener('keydown', e => {
      if(e.ctrlKey && e.altKey && ['Enter','Backspace'].includes(e.key)) e.preventDefault();
    })""")

    def start(nonempty=True):
        box.fill(original)
        box.evaluate("""(el,word) => { el.focus(); const i=el.value.indexOf(word);
            el.setSelectionRange(i,i+word.length); }""", DIRTY if nonempty else "")
        begin(w, page, "clean", DIRTY if nonempty else "")
        label = "Предпросмотр" if nonempty else "Нужно непустое выделение"
        until(page, lambda: label in panel_text(session), label)
        require(box.input_value() == original, "Preview wrote without confirmation")

    def close():
        page.keyboard.press("Escape")
        until(page, lambda: not panel_text(session), "Escape closes preview")

    def apply():
        page.keyboard.press("Control+Alt+Enter")

    def undo():
        page.keyboard.press("Control+Alt+Backspace")

    try:
        start()
        apply()
        until(page, lambda: box.input_value() == cleaned and "Применено" in panel_text(session), "apply")
        undo()
        until(page, lambda: box.input_value() == original and "восстановлено" in panel_text(session), "undo")
        require(box.evaluate("e=>e.value.slice(e.selectionStart,e.selectionEnd)") == DIRTY,
                "Undo did not restore the exact selection")
        close()
        start()
        box.fill(original + " новая версия")
        until(page, lambda: "устарел" in panel_text(session), "same-tab invalidation")
        apply()
        require(box.input_value() == original + " новая версия", "Stale apply overwrote revised text")
        close()
        start()
        apply()
        until(page, lambda: box.input_value() == cleaned and "Применено" in panel_text(session), "second apply")
        box.fill(cleaned + "!")
        until(page, lambda: "устарел" in panel_text(session), "stale undo invalidation")
        undo()
        require(box.input_value() == cleaned + "!", "Undo overwrote a later edit")
        close()
        start()
        close()
        apply()
        require(box.input_value() == original, "Cancelled preview left an active handler")
        start(False)
        apply()
        require(box.input_value() == original, "Empty selection wrote the field")
        close()
        start()
        box.evaluate("""el => el.addEventListener("beforeinput", e => {
            if(e.inputType==='insertReplacementText') e.preventDefault();
        }, {once:true})""")
        apply()
        until(page, lambda: "устарел" in panel_text(session), "beforeinput cancellation")
        require(box.input_value() == original, "Cancelled beforeinput was ignored")
        close()
        rich = page.locator("#rich")
        rich.evaluate("""(e,word) => {
            const t=e.firstChild, i=t.data.indexOf(word);
            if(i<0) throw Error('Bad rich text fixture');
            e.focus(); getSelection().setBaseAndExtent(t,i+word.length,t,i);
        }""", DIRTY)
        begin(w, page, "clean", DIRTY)
        until(page, lambda: "Предпросмотр" in panel_text(session), "backward rich selection")
        apply()
        until(page, lambda: "Применено" in panel_text(session), "rich apply")
        require(rich.text_content() == "до море после", "Rich write lost surrounding text")
        undo()
        until(page, lambda: "восстановлено" in panel_text(session), "rich undo")
        require(rich.text_content() == "до " + DIRTY + " после" and page.evaluate(
            """() => { const s=getSelection(); return s.anchorNode === s.focusNode &&
               s.anchorOffset > s.focusOffset && s.toString() === 'мо\\u200bре'; }"""),
            "Undo lost backward anchor/focus or exact selected text")
        close()
    finally:
        session.detach()


def viewport_ok(page):
    require(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"),
            "Expanded UI overflows the viewport")
    require(page.evaluate("document.documentElement.lang") == "ru", "Missing Russian document language")
    require(page.evaluate("window.__csp") == [], "Runtime CSP violation")
    controls = page.locator("textarea:visible")
    for i in range(controls.count()):
        expect(controls.nth(i)).to_have_accessible_name(re.compile(r"\S"))


def csp(path):
    from html.parser import HTMLParser
    import base64
    class Scan(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=False)
            self.policy = []
            self.active = None
            self.blocks = {"style": [], "script": []}
        def handle_starttag(self, tag, attrs):
            a = dict(attrs)
            if tag == "meta" and a.get("http-equiv", "").lower() == "content-security-policy":
                self.policy.append(a.get("content", ""))
            if tag in self.blocks and "src" not in a and a.get("type") != "application/ld+json":
                self.active = tag
                self.blocks[tag].append("")
        def handle_endtag(self, tag):
            if tag == self.active:
                self.active = None
        def handle_data(self, data):
            if self.active:
                self.blocks[self.active][-1] += data
    raw = path.read_bytes()
    require(b"\r" not in raw and not raw.startswith(b"\xef\xbb\xbf"), "CSP files must be UTF-8 LF")
    q = Scan()
    q.feed(raw.decode("utf-8")); q.close()
    require(len(q.policy) == 1, "Expected exactly one document CSP")
    directives = {}
    for directive in q.policy[0].split(";"):
        fields = directive.split()
        if fields:
            require(fields[0] not in directives, "Duplicate CSP directive")
            directives[fields[0]] = fields[1:]
    require(directives.get("default-src") == ["'none'"] and directives.get("connect-src") == ["'self'"]
            and directives.get("form-action") == ["'none'"] and directives.get("base-uri") == ["'none'"],
            "CSP network or form policy widened")
    for kind, blocks in q.blocks.items():
        require(len(blocks) == 1, "Unexpected inline block count")
        permitted = {"'sha256-" + base64.b64encode(hashlib.sha256(
            b.encode("utf-8")).digest()).decode("ascii") + "'" for b in blocks}
        if kind == "script":
            permitted.add("'self'")
        require(set(directives.get(kind + "-src", [])) == permitted, "CSP hash/source mismatch: " + kind)


def website(ctx, page, origin, site):
    for part in ("check", "sverka"):
        csp(site / part / "index.html")
    for width in (320, 1440):
        page.set_viewport_size({"width": width, "height": 850})
        for part in ("check", "sverka"):
            ctx.set_offline(False)
            page.goto(origin + "/" + part + "/", wait_until="networkidle")
            expect(page.locator("#check-button")).to_be_enabled()
            ctx.set_offline(True)
            if part == "check":
                for rule, sample, good in (
                    ("unique","Уникальная экскурсия начинается в 10:00.","Экскурсия начинается в 10:00."),
                    ("empty_opener","Важно отметить, что автобус приходит в 8:00.","Автобус приходит в 8:00."),
                    ("kantselyarit","Если бюджет согласуют, осуществят оптимизацию маршрутов.","маршруты оптимизируют"),
                ):
                    inp = page.locator("#text-input")
                    inp.fill(sample + " " + SITE_MARK)
                    page.locator("#check-button").press("Enter")
                    mark = page.locator('mark.hl[data-rule-id="%s"]' % rule).first
                    mark.focus()
                    page.keyboard.press("Enter")
                    opener = page.locator("#hl-open-card")
                    expect(opener).to_be_visible()
                    opener.press("Enter")
                    panel = page.locator("#editorial-card-panel")
                    for s in (good, "Почему отклонить другой вариант", "Когда сохранить исходник"):
                        expect(panel).to_contain_text(s)
                    expect(page.locator("#editorial-card-close")).to_be_focused()
                    viewport_ok(page)
                    page.keyboard.press("Escape")
                    expect(panel).to_be_hidden()
                    expect(mark).to_be_focused()
                    require(inp.input_value() == sample + " " + SITE_MARK, "Card changed user text")
                    page.keyboard.press("Escape")
            else:
                page.locator("#before").fill("Можно вернуть билет, нужно вернуть пропуск.")
                page.locator("#after").fill("Нужно вернуть билет, можно вернуть пропуск.")
                page.locator("#check-button").press("Enter")
                page.locator("#diff-summary").press("Enter")
                expect(page.locator("#diff-body .diff-change")).to_have_count(2)
                next_change = page.locator("#diff-next")
                for i in (1, 2):
                    next_change.press("Enter")
                    expect(page.locator("#diff-pos")).to_contain_text("Изменение %d из 2" % i)
                    require(page.evaluate("document.activeElement.dataset.changeIndex") == str(i - 1),
                            "Diff navigation failed to move focus")
                viewport_ok(page)
                page.locator("#after").fill("Исправлено " + SITE_MARK)
                expect(page.locator("#result")).to_have_class(re.compile(r"\bis-stale\b"))
                expect(page.locator("#diff-body .is-current")).to_have_count(0)
                page.locator("#before").fill("Цена 120 рублей.")
                page.locator("#after").fill("Цена 850 рублей.")
                page.locator("#check-button").press("Enter")
                expect(page.locator("#result-body .verdict.bad")).to_be_visible()
            require(page.evaluate("""key => [localStorage,sessionStorage].every(s=>
                Object.keys(s).every(k=>!(k+s.getItem(k)).includes(key)))""", SITE_MARK),
                    "Input survived in web storage")
            require(not ctx.cookies([origin]), "Unexpected cookie in the fixture origin")
            require(page.evaluate("window.__csp") == [], "Unexpected runtime CSP violation")
            SUMMARY.append({"site": part, "viewport": width, "offline_after_load": True})
    ctx.set_offline(False)


def ext_storage(ctx, ext):
    tab = ctx.new_page()
    try:
        tab.goto(ext + "/options.html")
        storage = tab.evaluate("async () => await chrome.storage.local.get(null)")
    finally:
        tab.close()
    require(set(storage) <= {"lang","low","high"} and SITE_MARK not in json.dumps(storage, ensure_ascii=False),
            "Unexpected persisted extension data")


def main(native=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extension-zip", type=Path)
    parser.add_argument("--site-dir", type=Path, default=ROOT / "site")
    parser.add_argument("--native-menu", action="store_true",
                        help="Linux release proof with a real Chromium context menu in a new Xvfb/D-Bus session")
    args = parser.parse_args()
    if args.native_menu and not native:
        require(sys.platform.startswith("linux"), "--native-menu needs the isolated Linux display fixture")
        with tempfile.TemporaryDirectory(prefix="humanizer-xdg-") as tmp:
            env = os.environ.copy()
            for key in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "AT_SPI_BUS_ADDRESS",
                        "DBUS_SESSION_BUS_ADDRESS", "DBUS_STARTER_ADDRESS", "DBUS_STARTER_BUS_TYPE",
                        "NO_AT_BRIDGE"):
                env.pop(key, None)
            # NO_AT_BRIDGE is a disable switch; some bridges test its presence.
            env.update(HUMANIZER_HEADED="1", GDK_BACKEND="x11",
                       GTK_MODULES="gail:atk-bridge", XDG_SESSION_TYPE="x11",
                       GSETTINGS_BACKEND="memory", ACCESSIBILITY_ENABLED="1")
            for key in ("XDG_RUNTIME_DIR","XDG_CONFIG_HOME","XDG_CACHE_HOME","XDG_DATA_HOME"):
                d = Path(tmp) / key
                d.mkdir(mode=0o700)
                env[key] = str(d)
            if "HUMANIZER_CHROMIUM" not in env:
                with sync_playwright() as probe:
                    env["HUMANIZER_CHROMIUM"] = probe.chromium.executable_path
            bootstrap = "import runpy,sys;sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0])['main'](native=True)"
            subprocess.run(["dbus-run-session", "--", "xvfb-run", "-a", "-s",
                            "-screen 0 1440x900x24 -nolisten tcp", sys.executable, "-B",
                            "-c", bootstrap, str(Path(__file__).resolve()), *sys.argv[1:]],
                           env=env, check=True, timeout=240)
        return
    if native:
        enable_native_accessibility()
        import pyatspi
        # Register the AT client before launching browsers, not after opening a menu.
        require(pyatspi.Registry.getDesktop(0) is not None, "Isolated AT-SPI registry unavailable")
    root = args.site_dir.resolve(strict=True)
    for rel in ("check/index.html", "sverka/index.html"):
        require((root / rel).is_file() and (root / rel).resolve() == root / rel,
                "--site-dir must be the actual Pages content root")
    with tempfile.TemporaryDirectory(prefix="humanizer-browser-") as tmp:
        t = Path(tmp).resolve()
        zpath = args.extension_zip
        if zpath is None:
            subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "build_extension.py"),
                           "--out", str(t / "built" / "extension")], check=True, timeout=90)
            zpath = t / "built" / "humanizer-ru-extension-chrome.zip"
        ext = t / "accepted"
        manifest = accepted_zip(zpath.resolve(strict=True), ext)
        for name in ("engine.js", "facts.js", "rules.json", "facts_data.json"):
            packaged, served = ext / name, root / "check" / name
            require(packaged.is_file() == served.is_file() and
                    (not packaged.is_file() or (served.resolve() == served and packaged.read_bytes() == served.read_bytes())),
                    "Extension and served Pages bytes disagree: " + name)
        hashes = {}
        for k in sorted(set(ASSETS.values())):
            f = root / k
            require(f.resolve() == f, "Refusing redirected site asset")
            if f.is_file():
                require(f.stat().st_size <= 32 << 20, "Oversize site asset")
                hashes[k] = sha(f.read_bytes())
        SUMMARY.append({"pages_sha256":hashes})
        with server(root) as site, server(root, deny=True) as deny,                 server(root, deny=True) as sink, sync_playwright() as pw:
            origin = "http://" + site.address
            errors = []
            # Calibrate the terminal listener over real loopback before the browsers run.
            hc = HTTPConnection("127.0.0.1", sink.server_port, timeout=3)
            try:
                hc.request("GET", "/positive-listener-control")
                res = hc.getresponse()
                require(res.status == 403 and res.read() == b"", "Listener positive control failed")
            finally:
                hc.close()
            require(sink.connections == 1 and len(sink.rejected) == 1, "Listener not observable")
            probe_ext = t / "detector-extension"
            detector_extension(probe_ext, sink)
            features = feature_probe(pw, t, probe_ext, site, root)
            bg, proxy_bg = background_control(pw, t, probe_ext, site, deny, origin, features)
            probes = deny.probes
            stock_net, twin_net, probe_net = (t / (k + "-net.json") for k in ("stock","twin","probe"))
            # Stage 1 uses only the pristine, accepted bytes and a fresh profile.
            with launch(pw, t / "profile-stock", ext, site, deny, stock_net, features=features) as ctx:
                w, eid = app_worker(ctx)
                require(w.evaluate("chrome.runtime.getManifest().version") == manifest["version"],
                        "Loaded worker does not match selected MV3 version")
                instrument(ctx, origin, eid, errors)
                SUMMARY.append({"worker": w.url, "user_agent": w.evaluate("navigator.userAgent")})
                page = ctx.new_page()
                page.goto(origin + "/fixture")
                check_autofill_flags(ctx, page, features)
                autofill_form_control(page)
                field = page.locator("#edit")
                field.fill(DIRTY)
                field.evaluate("e => { e.focus(); e.select(); }")
                badge = try_begin(w, page, "clean", DIRTY)
                require(badge == "!" and field.input_value() == DIRTY,
                        "Without a browser gesture, stock content injection should fail closed")
                popup_checks(ctx, w, eid, page)
                if native:
                    capture_checks(ctx, page, w, "#edit", begin=native_begin)
                    SUMMARY.append({"pristine_native": "real AT-SPI menu activation and activeTab capture"})
                website(ctx, page, origin, root)
                ext_storage(ctx, eid)
                SUMMARY.append({"stock": "unmodified accepted MV3, negative grant control"})
            # Stage 2 uses a *different* profile/extension ID. Grant only the disposable HTTP
            # fixture host because Playwright cannot choose a native browser context-menu item.
            # Permission match patterns do not accept ports; the deny proxy, URL router and
            # dedicated fixture admission still restrict traffic to the one exact origin.
            twin = t / "loopback-instrumented"
            accepted_zip(zpath.resolve(strict=True), twin)
            mpath = twin / "manifest.json"
            patched = dict(manifest, host_permissions=["http://127.0.0.1/*"])
            mpath.write_bytes((json.dumps(patched, ensure_ascii=False) + "\n").encode())
            for name in ALLOWED - {"manifest.json"}:
                a, b = ext / name, twin / name
                require(a.exists() == b.exists() and (not a.exists() or a.read_bytes() == b.read_bytes()),
                        "Runtime source differs in gesture-adapter arm: " + name)
            with launch(pw, t / "profile-selection", twin, site, deny, twin_net, features=features) as ctx:
                w, eid = app_worker(ctx)
                instrument(ctx, origin, eid, errors)
                page = ctx.new_page()
                page.goto(origin + "/fixture")
                capture_checks(ctx, page, w, "#edit")
                ext_storage(ctx, eid)
                SUMMARY.append({"selection": "real worker/content/tabs/guard/keyboard; simulated menu grant only",
                                "different_manifest_sha256": sha(mpath.read_bytes())})
            # Read logs after closing each browser so startup AND shutdown are covered.
            bg_jobs = sum(verify_netlog(log, origin, bg, {}) for log in (stock_net, twin_net))
            with launch(pw, t / "profile-probes", probe_ext, site, deny, probe_net, features=features) as ctx:
                w, eid = app_worker(ctx)
                instrument(ctx, origin, eid, errors, probes)
                expected = active_controls(ctx, w, eid, origin, sink, probes)
            bg_jobs += verify_netlog(probe_net, origin, bg, probes)
            require(all(probes[url] & {"route aborted", "nonforwarding proxy"} for url in expected),
                    "A page/extension/worker egress control did not exercise a real blocking layer")
            require(sink.connections == 1 and len(sink.rejected) == 1,
                    "A browser connected to the controlled upstream sink")
            # The proxy never forwards. Also reject known autofill destinations
            # at CONNECT/HTTP level even if a Chromium build omits their URL job.
            for _, dest in deny.rejected:
                host = (urlsplit("//" + dest).hostname or "").lower().rstrip(".")
                require(host != HUNSPELL_DOWNLOAD_HOST, "External dictionary host reached the refusal proxy")
                require(host not in AUTOFILL_OFF_HOSTS,
                        "Autofill endpoint reached the refusal proxy")
            unexpected = set(deny.rejected) - proxy_bg
            require(not errors and not site.rejected and not unexpected,
                    "Unexpected application/network activity: %r; fixture rejects=%d; "
                    "uncalibrated deny-proxy targets=%r" % (errors, len(site.rejected), sorted(unexpected)))
            SUMMARY.append({"autofill_form_keyboard_control": True, "autofill_netlog_jobs": 0,
                            "hunspell_dictionary_netlog_jobs": 0,
                            "netlog_profiles": 3, "baseline_matched_external_jobs": bg_jobs,
                            "nonforwarding_proxy_refusals_including_control": len(deny.rejected),
                            "egress_controls": {name: sorted(probes[url]) for name, url in zip(
                                ("site","extension_page","extension_worker"), expected)},
                            "upstream_browser_connections": sink.connections - 1})
    print(json.dumps({"browser_gate":"pass","evidence":SUMMARY,
                      "native_context_menu_grant":"observed" if native else "not exercised",
                      "firefox_runtime":"not exercised"},
                     ensure_ascii=True, sort_keys=True))


if __name__ == "__main__":
    main()
