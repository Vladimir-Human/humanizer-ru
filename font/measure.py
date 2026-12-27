#!/usr/bin/env python3
# START_MODULE_CONTRACT
# PURPOSE: Time a long draft with the same font, viewport and content, varying only calt.
# SCOPE: Local, synthetic sample. No deployment, profile reuse, network service or disk output.
# DEPENDS: Playwright with Chromium; site/font/. LINKS: M-VOLNA; R-VOLNA.
# END_MODULE_CONTRACT
# START_MODULE_MAP
# run: serve in-memory files to a fresh browser context; measure full reflow and next frame.
# END_MODULE_MAP
from pathlib import Path
from statistics import median

from playwright.sync_api import sync_playwright

SITE = Path(__file__).resolve().parents[1] / "site" / "font"
URL = "https://example.invalid/font/"
SAMPLE = ("Важно отметить, что паром снова ходит к маяку. Первый рейс в 8:30. "
          "Мы вышли из дома в семь, по дороге купили хлеб и успели на причал.\n")

# Instrument the native textarea from the test driver only. The page contains no JS.
TRIAL = """async ({text, active}) => {
    const field = document.getElementById('draft');
    const frame = () => new Promise(resolve => requestAnimationFrame(resolve));
    field.value = '';
    document.getElementById('waves').checked = active;
    await frame();
    const start = performance.now();
    field.value = text;
    const height = field.scrollHeight;
    const layout = performance.now() - start;
    await frame();
    return [layout, performance.now() - start, height, field.value === text];
}"""


def run(browser):
    assets = {URL + name: (SITE / (name or "index.html")).read_bytes()
              for name in ("", "volna.css", "HumanizerVolna.woff2")}
    page = browser.new_page(viewport={"width": 1440, "height": 900}, service_workers="block")
    types = ("text/html; charset=utf-8", "text/css", "font/woff2")
    mime = dict(zip(assets, types))
    page.route("**/*", lambda r: r.fulfill(body=assets[r.request.url], content_type=mime[r.request.url])
               if r.request.url in assets else r.abort())
    page.goto(URL)
    page.evaluate("document.fonts.ready")
    if not page.evaluate("document.fonts.size === 1 && [...document.fonts][0].status === 'loaded'"):
        raise RuntimeError("Specimen font did not load")
    print(f"Chromium {browser.version}, in-memory page through font readiness: "
          f"{page.evaluate('performance.now()'):.1f} ms")
    text = (SAMPLE * (50000 // len(SAMPLE) + 1))[:50000]
    heights, samples = set(), {False: [], True: []}
    for block in range(7):
        for active in (False, True, True, False):
            layout, frame, height, same = page.evaluate(TRIAL, dict(text=text, active=active))
            if not same or height <= 0:
                raise RuntimeError("Draft missing or changed")
            heights.add(height)
            if block:  # First block warms both paths.
                samples[active].append((layout, frame))
    if len(heights) != 1:
        raise RuntimeError("Different layout heights with calt on/off")
    for active, rows in samples.items():
        layout, frame = map(median, zip(*rows))
        print(f"calt={int(active)}, {len(text)} characters, {len(rows)} trials: "
              f"median layout {layout:.1f} ms, next frame {frame:.1f} ms")
    page.close()


if __name__ == "__main__":
    with sync_playwright() as pw:
        with pw.chromium.launch() as browser:
            run(browser)
