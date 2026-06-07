"""
Procare Gallery Photo Downloader
Downloads FULL-RESOLUTION photos month by month into ~/Desktop/procare_photos/YYYY-MM/.

For each month:
  1. Scrolls and repeatedly clicks "Load more photos" until all thumbnails are visible.
  2. Scrapes the full-resolution download URLs directly from the DOM (no modal clicking needed).
  3. Downloads each photo via the authenticated browser session.

Usage:
  python3 download_procare_gallery.py                          # 2025-08 → today
  python3 download_procare_gallery.py --start 2026-03          # Mar 2026 → today
  python3 download_procare_gallery.py --start 2026-05 --end 2026-06

A Chrome window opens; log in if prompted, then the script runs automatically.
"""

import asyncio, re, argparse
from datetime import date
from pathlib import Path
from playwright.async_api import async_playwright

# ── Config ────────────────────────────────────────────────────────────────────
GALLERY_URL = "https://schools.procareconnect.com/dashboard/gallery/e0dcdc45-5edf-4b15-82b6-9df4133f0b5e/photos"
OUTPUT_DIR  = Path.home() / "Desktop" / "procare_photos"
MONTH_NAMES = ["January","February","March","April","May","June",
               "July","August","September","October","November","December"]
MONTH_ABBRS = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]


def _parse_ym(s):
    try:
        y, m = s.split("-")
        return int(y), int(m)
    except (ValueError, AttributeError):
        raise argparse.ArgumentTypeError(f"Expected YYYY-MM, got: {s!r}")

def _build_args():
    today = date.today()
    p = argparse.ArgumentParser(description="Download Procare gallery photos by month range")
    p.add_argument("--start", metavar="YYYY-MM", type=_parse_ym, default=(2025, 8),
                   help="First month to download (default: 2025-08)")
    p.add_argument("--end",   metavar="YYYY-MM", type=_parse_ym,
                   default=(today.year, today.month),
                   help="Last month to download (default: current month)")
    return p.parse_args()

_args = _build_args()
START = _args.start
END   = _args.end

def months():
    y, m = START
    while (y, m) <= END:
        yield y, m
        m = m % 12 + 1
        if m == 1: y += 1

def dest_folder(y, m):
    p = OUTPUT_DIR / f"{y}-{m:02d}"
    p.mkdir(parents=True, exist_ok=True)
    return p


async def save_url(ctx, url, path):
    """Download a URL using Playwright's request API (carries browser cookies/headers)."""
    if path.exists():
        return False
    try:
        resp = await ctx.request.get(url)
        if not resp.ok:
            print(f"  ✗ HTTP {resp.status} — {path.name}")
            return False
        body = await resp.body()
        if len(body) < 2048:
            return False
        path.write_bytes(body)
        print(f"  ✓ {path.name} ({len(body)//1024}KB)")
        return True
    except Exception as e:
        print(f"  ✗ {path.name}: {e}")
        return False


# ── Load all thumbnails ───────────────────────────────────────────────────────

async def scroll_and_load_all(frame):
    """Scroll to bottom and click 'Load more photos' until every thumbnail is visible."""
    # Some months show "No recent photos" with a "LOAD OLDER PHOTOS" link first
    for text in ["LOAD OLDER PHOTOS", "Load older photos", "Load Older Photos"]:
        try:
            btn = frame.locator(f"text={text}").first
            if await btn.is_visible(timeout=2000):
                await btn.click()
                await asyncio.sleep(2.5)
                print(f"    Clicked '{text}'")
                break
        except Exception:
            pass

    load_more_texts = [
        "Load more photos", "Load more", "Load More", "Show more", "View more",
    ]
    for attempt in range(150):
        await frame.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await asyncio.sleep(1.5)

        clicked = False
        for text in load_more_texts:
            try:
                btn = frame.locator(f"button:has-text('{text}')").first
                if await btn.is_visible(timeout=600):
                    await btn.scroll_into_view_if_needed()
                    await btn.click()
                    await asyncio.sleep(2.5)
                    print(f"    Clicked '{text}' (pass {attempt + 1})")
                    clicked = True
                    break
            except Exception:
                pass

        if not clicked:
            for sel in ["[data-cy*='load-more']", "[class*='load-more']"]:
                try:
                    btn = frame.locator(sel).first
                    if await btn.is_visible(timeout=400):
                        await btn.click()
                        await asyncio.sleep(2.5)
                        clicked = True
                        break
                except Exception:
                    pass

        if not clicked:
            at_bottom = await frame.evaluate(
                "() => window.scrollY + window.innerHeight >= document.body.scrollHeight - 100"
            )
            if at_bottom:
                await asyncio.sleep(1.5)
                still_bottom = await frame.evaluate(
                    "() => window.scrollY + window.innerHeight >= document.body.scrollHeight - 100"
                )
                if still_bottom:
                    break

    await frame.evaluate("window.scrollTo(0, 0)")
    await asyncio.sleep(0.5)


async def get_fullres_urls(frame):
    """
    Scrape all full-resolution download URLs directly from the DOM.

    Download buttons live in hidden photo-card overlays, but their href attributes
    are always present in the HTML. We collect every <a href> that points to an
    image file and is NOT already used as an <img src> (those are thumbnails).
    """
    urls = await frame.evaluate("""
    () => {
        const SKIP = ['bing.com','google-analytics','facebook','doubleclick',
                      'twitter','gravatar','googletagmanager','amazon-adsystem'];

        // img[src] values are thumbnails — exclude them
        const thumbSrcs = new Set(
            [...document.querySelectorAll('img[src]')].map(i => i.src)
        );

        const result = new Set();

        // <a href> pointing to image files that are NOT thumbnail srcs
        for (const a of document.querySelectorAll('a[href]')) {
            const href = a.href;
            if (!href || !href.startsWith('http')) continue;
            if (SKIP.some(d => href.includes(d))) continue;
            const path = href.split('?')[0].toLowerCase();
            if (/\\.(jpg|jpeg|png|webp)$/.test(path) && !thumbSrcs.has(href)) {
                result.add(href);
            }
        }

        // data attributes sometimes hold the original URL
        for (const attr of ['data-download-url','data-original-url','data-full-url','data-original']) {
            for (const el of document.querySelectorAll(`[${attr}]`)) {
                const v = el.getAttribute(attr);
                if (!v || !v.startsWith('http') || thumbSrcs.has(v)) continue;
                const path = v.split('?')[0].toLowerCase();
                if (/\\.(jpg|jpeg|png|webp)$/.test(path)) result.add(v);
            }
        }

        return [...result];
    }
    """)
    return urls


async def download_month_photos(ctx, frame, folder):
    """Load all thumbnails, scrape full-res download URLs, then save each file."""
    print("  Loading all photos (scroll + Load more)…")
    await scroll_and_load_all(frame)

    urls = await get_fullres_urls(frame)
    if not urls:
        return 0

    print(f"  {len(urls)} full-res URL(s) found — downloading…")
    for url in urls:
        name = url.split("?")[0].split("/")[-1]
        if not re.search(r'\.(jpg|jpeg|png|webp)$', name, re.I):
            name += ".jpg"
        await save_url(ctx, url, folder / name)

    return len(urls)


# ── Gallery navigation (unchanged from original) ─────────────────────────────

async def get_current_month_year(page):
    try:
        text = await page.locator(".month-picker__label").first.inner_text(timeout=2000)
        parts = text.replace(",", "").split()
        return int(parts[1]), MONTH_ABBRS.index(parts[0][:3]) + 1
    except Exception:
        pass
    try:
        text = await page.evaluate("""
        () => {
            for (const el of document.querySelectorAll('*')) {
                if (el.children.length === 0) {
                    const t = el.textContent.trim();
                    if (/^[A-Za-z]{3,},?\\s*\\d{4}$/.test(t)) return t;
                }
            }
            return null;
        }
        """)
        if not text: return None, None
        parts = text.replace(",", "").split()
        return int(parts[1]), MONTH_ABBRS.index(parts[0][:3]) + 1
    except Exception:
        return None, None


async def switch_to_monthly_view(page):
    try:
        if await page.locator("select").count() > 0:
            await page.select_option("select", label="Monthly")
            await asyncio.sleep(1.5)
            print("  Switched to Monthly view")
            return
    except Exception:
        pass
    try:
        await page.locator("text=Daily").first.click(timeout=5000)
        await asyncio.sleep(0.5)
        await page.locator("text=Monthly").last.click(timeout=3000)
        await asyncio.sleep(1.5)
        print("  Switched to Monthly view")
    except Exception as e:
        print(f"  [warn] switch_to_monthly_view: {e}")


async def navigate_to_month(page, target_year, target_month):
    try:
        trigger = page.locator('[data-cy="date-filter-month-picker"]').first
        if not await trigger.is_visible(timeout=5000):
            return False
        await trigger.click()
        await asyncio.sleep(0.6)
    except Exception as e:
        print(f"  [nav] Cannot open month picker: {e}")
        return False

    for _ in range(8):
        try:
            year_text = await page.locator(".month-picker__year-value").first.inner_text(timeout=2000)
            current_year = int(year_text.strip())
        except Exception:
            return False
        if current_year == target_year:
            break
        elif current_year > target_year:
            await page.locator('[data-cy="date-filter-month-picker-prev"]').first.click()
        else:
            await page.locator('[data-cy="date-filter-month-picker-next"]').first.click()
        await asyncio.sleep(0.3)
    else:
        return False

    target_abbr = MONTH_ABBRS[target_month - 1]
    cells = page.locator(".month-picker__cell")
    count = await cells.count()
    for i in range(count):
        if (await cells.nth(i).inner_text()).strip() == target_abbr:
            await cells.nth(i).click()
            await asyncio.sleep(2)
            return True
    return False


# ── Main ─────────────────────────────────────────────────────────────────────

async def run():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    print("=" * 55)
    print("Procare Gallery Downloader (Full-Resolution)")
    print(f"Months: {MONTH_NAMES[START[1]-1]} {START[0]} → {MONTH_NAMES[END[1]-1]} {END[0]}")
    print(f"Saving to: {OUTPUT_DIR}")
    print("=" * 55)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=False,
            channel="chrome",
            args=["--start-maximized", "--disable-blink-features=AutomationControlled"]
        )
        ctx = await browser.new_context(no_viewport=True)
        page = await ctx.new_page()

        print("\nOpening gallery… (log in if prompted, then wait)")
        await page.goto(GALLERY_URL, wait_until="load", timeout=60_000)
        await asyncio.sleep(2)

        print("  Log in when the browser opens; the script continues automatically.")
        for _ in range(60):  # up to 5 min
            await asyncio.sleep(5)
            url = page.url
            if "schools.procareconnect.com" in url and not any(x in url for x in ["login", "signin", "/auth/"]):
                break
            print(f"  Waiting for login… ({url.split('?')[0][-60:]})")
        else:
            print("Timed out waiting for login. Exiting.")
            await browser.close()
            return
        await asyncio.sleep(2)

        print("✓ Logged in — navigating to gallery…")
        await page.goto(GALLERY_URL, wait_until="load", timeout=60_000)

        gallery_frame = page
        gallery_loaded = False
        for _ in range(25):
            await asyncio.sleep(2)
            for frame in page.frames:
                try:
                    if await frame.evaluate("() => document.body.innerText.includes('Daily')"):
                        gallery_frame = frame
                        gallery_loaded = True
                        break
                except Exception:
                    pass
            if gallery_loaded:
                break

        if not gallery_loaded:
            print("Gallery did not load (view selector never appeared). Check your connection.")
            await browser.close()
            return

        await switch_to_monthly_view(gallery_frame)

        found_gallery = False
        for _ in range(20):
            await asyncio.sleep(2)
            for frame in page.frames:
                try:
                    cy, cm = await get_current_month_year(frame)
                    if cy is not None:
                        gallery_frame = frame
                        found_gallery = True
                        break
                except Exception:
                    pass
            if found_gallery:
                break

        if not found_gallery:
            shot = OUTPUT_DIR / "debug_screenshot.png"
            await page.screenshot(path=str(shot), full_page=True)
            print(f"  [debug] screenshot → {shot}")
            print("Could not find month/year header after switching to Monthly view.")
            await browser.close()
            return

        print(f"✓ Gallery loaded ({MONTH_NAMES[cm-1]} {cy}) — starting downloads\n")

        for year, month in months():
            label  = f"{MONTH_NAMES[month-1]} {year}"
            folder = dest_folder(year, month)
            print(f"── {label} ──")

            found = await navigate_to_month(gallery_frame, year, month)
            if not found:
                print(f"  Could not navigate to {label}, skipping")
                continue
            await asyncio.sleep(3)

            count = await download_month_photos(ctx, gallery_frame, folder)
            if count == 0:
                shot = OUTPUT_DIR / f"debug_{year}-{month:02d}.png"
                await page.screenshot(path=str(shot))
                print(f"  No photos found  (screenshot → {shot.name})")

        await browser.close()

    print("\n" + "=" * 55)
    print(f"Done! Photos saved to:\n  {OUTPUT_DIR}")
    print("=" * 55)


asyncio.run(run())
