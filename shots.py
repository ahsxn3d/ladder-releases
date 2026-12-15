#!/usr/bin/env python3
"""Screenshot the local Lite download page and check that it fits one screen."""

import asyncio
import json
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent
PAGE = ROOT / "lite" / "index.html"
SHOTS = ROOT / "shots"
URL = PAGE.as_uri()

VIEWPORTS = {
    "desktop-1280x800": dict(width=1280, height=800),
    "phone-390x844": dict(width=390, height=844),
}

SCROLL_JS = """() => {
  const vw = window.innerWidth, vh = window.innerHeight;
  const doc = document.documentElement;
  const body = document.body;
  const scrollH = Math.max(doc.scrollHeight, body.scrollHeight);
  const scrollW = Math.max(doc.scrollWidth, body.scrollWidth);
  const inner = [];
  for (const el of document.querySelectorAll('*')) {
    const s = getComputedStyle(el);
    const oy = s.overflowY, ox = s.overflowX;
    const canY = (oy === 'auto' || oy === 'scroll') && el.scrollHeight > el.clientHeight + 1;
    const canX = (ox === 'auto' || ox === 'scroll') && el.scrollWidth > el.clientWidth + 1;
    if (canY || canX) {
      inner.push({
        tag: el.tagName.toLowerCase(),
        id: el.id || '',
        className: String(el.className || '').slice(0, 80),
        scrollHeight: el.scrollHeight,
        clientHeight: el.clientHeight,
        scrollWidth: el.scrollWidth,
        clientWidth: el.clientWidth,
        overflowY: oy,
        overflowX: ox,
      });
    }
  }
  return {
    innerWidth: vw,
    innerHeight: vh,
    scrollHeight: scrollH,
    scrollWidth: scrollW,
    documentElementScrollHeight: doc.scrollHeight,
    bodyScrollHeight: body.scrollHeight,
    clientHeight: doc.clientHeight,
    fits: scrollH <= vh && scrollW <= vw,
    overflowY: scrollH - vh,
    overflowX: scrollW - vw,
    innerScrollbars: inner,
  };
}"""


async def measure(page):
    return await page.evaluate(SCROLL_JS)


async def main():
    SHOTS.mkdir(exist_ok=True)
    results = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path="/usr/bin/google-chrome",
            args=["--no-sandbox"],
        )
        for name, vp in VIEWPORTS.items():
            dpr = 2 if vp["width"] <= 500 else 1
            for state in ("closed", "open"):
                ctx = await browser.new_context(viewport=vp, device_scale_factor=dpr)
                pg = await ctx.new_page()
                url = URL + ("?sums=open" if state == "open" else "")
                await pg.goto(url)
                await pg.evaluate('document.fonts.ready')
                await pg.wait_for_timeout(150)
                if state == "open":
                    await pg.evaluate("document.getElementById('checksums').open = true")
                    await pg.wait_for_timeout(80)
                else:
                    await pg.evaluate("document.getElementById('checksums').open = false")
                key = f"{name}-{state}"
                results[key] = await measure(pg)
                path = SHOTS / f"{key}.png"
                await pg.screenshot(path=str(path), full_page=False)
                results[key]["shot"] = str(path)
                print(
                    f"{key}: scrollHeight={results[key]['scrollHeight']} "
                    f"viewport={results[key]['innerHeight']} "
                    f"fits={results[key]['fits']} "
                    f"inner={len(results[key]['innerScrollbars'])} "
                    f"-> {path}"
                )
                await ctx.close()
        await browser.close()

    out = SHOTS / "scroll-check.json"
    out.write_text(json.dumps(results, indent=2))
    failed = [k for k, v in results.items() if not v["fits"] or v["innerScrollbars"]]
    if failed:
        print("FAILED:", ", ".join(failed))
        return 1
    print("All viewports fit with no inner scrollbars.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
