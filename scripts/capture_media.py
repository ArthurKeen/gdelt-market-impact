#!/usr/bin/env python3
"""Screenshots and a walkthrough recording of the app, captured from a URL.

The service sits behind the platform login, so a reader of anything written about
this project cannot open it. These files are what they see instead, and they are
captured by script for the same reason the figures are registered: a refresh
changes what is on screen, and a hand-made screenshot goes stale silently.

Needs Playwright, which is not a dependency of the app; run it through uv:

    python app/main.py --port 8811 &
    uv run --with playwright python scripts/capture_media.py --base http://127.0.0.1:8811/

Writes to docs/img/article/:
  class-tariff.png     a class question: no detectable effect, portfolio range faded
  event-abqaiq.png     one shock, measured: detectable, portfolio beside the S&P
  supply-paths.png     the same day's supply paths, cropped: Hormuz -> helium -> TSMC
  map-abqaiq.png       the same day's evidence as a map: places, chokepoints, paths, ships
  event-tankers-2026.png  the newest supply scare: equities rotate, oil does not
  plain-english.png    a question typed in English, read into the form, then asked
  about.png            the explainer page, figures read live
  walkthrough.mp4      ~70 s: the four demo questions, then the 2026 day (needs ffmpeg)

With --medium, writes to docs/img/article/medium/ instead: the same five stories
cropped for an article column, plus medium-ships.png (the Abqaiq day's ship counts
through Hormuz and Bab el-Mandeb, from IMF PortWatch) and medium-map.png (that day's
evidence as a map). A full-page capture is up to 2.3x taller than wide,
and a blog column shrinks it to ~700 px across, where the text is unreadable. Each
of these is a full-width crop from the top of the page to the panel that carries
the story, with unrelated panels hidden, so it stays legible at column width.
"""
from __future__ import annotations

import argparse
import asyncio
import pathlib
import shutil
import subprocess
import tempfile

REPO = pathlib.Path(__file__).resolve().parent.parent
ONLY: set[str] = set()     # --only: write just these files (others are left as they are)
TANKERS = "2026-10-22"


async def settle(page, pause_ms: int = 1500) -> None:
    """Wait for the answer, not for a fixed time: class questions take seconds."""
    await page.wait_for_selector("#pfPanel", state="visible", timeout=180_000)
    await page.wait_for_load_state("networkidle", timeout=180_000)
    await page.wait_for_timeout(pause_ms)


def want(name: str) -> bool:
    return not ONLY or name in ONLY


async def show_map(page) -> None:
    """Switch the evidence panel to the map and wait until it is drawn."""
    await page.click('#views button[data-view="map"]')
    await page.wait_for_selector("#map svg .land", timeout=120_000)
    await page.wait_for_timeout(800)


async def pick_day(page, day: str) -> None:
    await page.evaluate("document.getElementById('pfPanel').style.display='none'")
    await page.select_option("#episode", day)
    await page.click("#goEvent")


async def stills(browser, base: str, out: pathlib.Path) -> None:
    page = await browser.new_page(viewport={"width": 1480, "height": 1100},
                                  device_scale_factor=2)
    for name, preset in (("class-tariff", "tariff"), ("event-abqaiq", "abqaiq")):
        await page.goto(f"{base}?preset={preset}")
        await settle(page)
        if want(f"{name}.png"):
            await page.screenshot(path=str(out / f"{name}.png"), full_page=True)
            print(f"  {name}.png")
        if preset == "abqaiq":
            if want("supply-paths.png"):
                await page.locator("#pathPanel").screenshot(path=str(out / "supply-paths.png"))
                print("  supply-paths.png")
            if want("map-abqaiq.png"):
                await show_map(page)
                await page.locator(".graph-panel").screenshot(path=str(out / "map-abqaiq.png"))
                print("  map-abqaiq.png")
                await page.click('#views button[data-view="graph"]')
    if want("event-tankers-2026.png"):
        await pick_day(page, TANKERS)
        await settle(page)
        await page.screenshot(path=str(out / "event-tankers-2026.png"), full_page=True)
        print("  event-tankers-2026.png")
    if not (want("plain-english.png") or want("about.png")):
        await page.close()
        return
    await page.goto(base)
    await settle(page)
    await page.evaluate("document.getElementById('pfPanel').style.display='none'")
    await page.fill("#nlText", "What if the Houthis attack Saudi Aramco?")
    await page.click("#nlGo")
    await page.wait_for_selector("#nlConfirm", timeout=60_000)
    await page.click("#nlConfirm")
    await settle(page)
    if want("plain-english.png"):
        await page.screenshot(path=str(out / "plain-english.png"), full_page=True)
        print("  plain-english.png")
    await page.goto(f"{base}about")
    await page.wait_for_load_state("networkidle", timeout=60_000)
    await page.wait_for_timeout(1000)
    if want("about.png"):
        await page.screenshot(path=str(out / "about.png"), full_page=True)
        print("  about.png")
    await page.close()


HIDE_JS = """(ids) => ids.forEach(id => { const e = document.getElementById(id);
                                          if (e) e.style.display = 'none'; })"""


async def bottom_of(page, selector: str, text: str | None = None) -> float:
    """Page-coordinate bottom of an element (or of the panel whose heading has `text`)."""
    return await page.evaluate("""([sel, text]) => {
        let el = null;
        if (text) {
          for (const h of document.querySelectorAll(sel))
            if (h.textContent.trim().startsWith(text)) { el = h.closest('.panel') || h; break; }
        } else el = document.querySelector(sel);
        const r = el.getBoundingClientRect();
        return r.bottom + window.scrollY;
    }""", [selector, text])


HIDE_PANELS_JS = """(titles) => document.querySelectorAll('.panel h2').forEach(h => {
    if (titles.some(t => h.textContent.trim().startsWith(t)))
      h.closest('.panel').style.display = 'none'; })"""


async def class_view_bottom(page) -> float:
    """Bottom of the evidence panel, with the right-hand panels below the verdict
    hidden so nothing is cut through at the crop line."""
    await page.evaluate(HIDE_PANELS_JS, ["The estimate", "For contrast"])
    return max(await bottom_of(page, ".panel h2", "The evidence"),
               await bottom_of(page, "#verdictPanel"))


async def crop(page, out: pathlib.Path, name: str, bottom: float, top: float = 0,
               x: float = 0, width: float | None = None, pad: float = 16) -> None:
    if ONLY and name not in ONLY:
        return
    width = width or await page.evaluate("document.documentElement.clientWidth")
    await page.screenshot(path=str(out / name), full_page=True,
                          clip={"x": x, "y": top, "width": width, "height": bottom - top + pad})
    print(f"  {name}")


async def medium(browser, base: str, out: pathlib.Path) -> None:
    page = await browser.new_page(viewport={"width": 1400, "height": 900},
                                  device_scale_factor=2)
    # The class question: the evidence graph beside "not detectable".
    await page.goto(f"{base}?preset=tariff")
    await settle(page)
    await page.evaluate(HIDE_JS, ["pfPanel"])
    await crop(page, out, "medium-class-tariff.png", await class_view_bottom(page))
    # One shock: verdict, then how far each series moved.
    for name, go in (("medium-abqaiq.png", "abqaiq"), ("medium-tankers-2026.png", None)):
        if go:
            await page.goto(f"{base}?preset={go}")
        else:
            await pick_day(page, TANKERS)
        await settle(page)
        await page.evaluate(HIDE_JS, ["pfPanel", "evDetail", "finderPanel"])
        await crop(page, out, name, await bottom_of(page, ".panel h2", "How far each series moved"))
    # The supply paths, down to the helium -> TSMC -> Apple, NVIDIA line.
    await page.goto(f"{base}?preset=abqaiq")
    await settle(page)
    box = await page.locator("#pathPanel").bounding_box()
    scroll = await page.evaluate("window.scrollY")
    stop = await page.evaluate("""() => {
        for (const li of document.querySelectorAll('#pathBody li'))
          if (li.textContent.includes('TSMC uses it'))
            return li.getBoundingClientRect().bottom + window.scrollY;
        return null; }""")
    await crop(page, out, "medium-supply-paths.png", stop or (box["y"] + scroll + box["height"]),
               top=box["y"] + scroll, x=box["x"], width=box["width"], pad=10)
    # Ships through those chokepoints that day: tanker traffic barely moved.
    ships = await page.locator("#trafficBlock").bounding_box()
    if ships:
        await crop(page, out, "medium-ships.png", ships["y"] + scroll + ships["height"],
                   top=ships["y"] + scroll - 8, x=box["x"], width=box["width"], pad=0)
    # The same day as a map: where the news was, and the routes it sat on.
    if want("medium-map.png"):
        await show_map(page)
        panel = await page.locator(".graph-panel").bounding_box()
        await crop(page, out, "medium-map.png", panel["y"] + scroll + panel["height"],
                   top=panel["y"] + scroll, x=panel["x"], width=panel["width"], pad=0)
        await page.click('#views button[data-view="graph"]')
    # Plain English: the question, how it was read, and the verdict.
    await page.goto(base)
    await settle(page)
    await page.evaluate(HIDE_JS, ["pfPanel"])
    await page.fill("#nlText", "What if the Houthis attack Saudi Aramco?")
    await page.click("#nlGo")
    await page.wait_for_selector("#nlConfirm", timeout=60_000)
    await page.click("#nlConfirm")
    await settle(page)
    await page.evaluate(HIDE_JS, ["pfPanel"])
    await crop(page, out, "medium-plain-english.png", await class_view_bottom(page))
    await page.close()


async def walkthrough(browser, base: str, out: pathlib.Path) -> None:
    if not shutil.which("ffmpeg"):
        print("  walkthrough skipped — ffmpeg not found")
        return
    with tempfile.TemporaryDirectory() as tmp:
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900},
                                        record_video_dir=tmp,
                                        record_video_size={"width": 1440, "height": 900})
        page = await ctx.new_page()
        await page.goto(base)
        await settle(page, 2500)
        for preset in ("tariff", "houthi", "abqaiq", "pricewar"):
            await page.evaluate("document.getElementById('pfPanel').style.display='none'")
            await page.click(f'.presets button[data-preset="{preset}"]')
            await settle(page, 6000)
            await page.mouse.wheel(0, 500)          # show the portfolio panel
            await page.wait_for_timeout(3500)
            await page.mouse.wheel(0, -500)
        await pick_day(page, TANKERS)
        await settle(page, 6000)
        await page.mouse.wheel(0, 500)
        await page.wait_for_timeout(5000)
        video = await page.video.path()
        await ctx.close()
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video,
                        "-vf", "scale=1280:-2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", str(out / "walkthrough.mp4")], check=True)
        print("  walkthrough.mp4")


async def main_async(args) -> None:
    from playwright.async_api import async_playwright
    out = REPO / args.out
    out.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as p:
        # The installed Chrome, so no separate browser download is needed.
        browser = await p.chromium.launch(channel=args.channel)
        if args.medium:
            out = out / "medium"
            out.mkdir(exist_ok=True)
            await medium(browser, args.base, out)
            await browser.close()
            return
        await stills(browser, args.base, out)
        if not args.no_video:
            await walkthrough(browser, args.base, out)
        await browser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="http://127.0.0.1:8811/")
    ap.add_argument("--out", default="docs/img/article")
    ap.add_argument("--channel", default="chrome")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--medium", action="store_true",
                    help="article-column crops into <out>/medium/ instead")
    ap.add_argument("--only", default="",
                    help="comma-separated file names to write (e.g. medium-ships.png)")
    args = ap.parse_args()
    ONLY.update(n.strip() for n in args.only.split(",") if n.strip())
    asyncio.run(main_async(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
