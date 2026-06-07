# Procare Gallery Photo Downloader

Downloads full-resolution photos from a Procare gallery, organized by month
into `~/Desktop/procare_photos/YYYY-MM/` folders.

## How it works

The script drives a real Chrome browser with [Playwright](https://playwright.dev/python/):

1. Opens the gallery and waits for you to log in.
2. Switches the gallery to **Monthly** view.
3. For each month in the requested range:
   - Clicks "Load older photos" / "Load more" and scrolls until every
     thumbnail for that month is visible.
   - Scrapes the full-resolution download URLs directly from the page's
     download-button links (not the small thumbnail images).
   - Downloads each photo through the authenticated browser session.

Already-downloaded files are skipped on subsequent runs, so it's safe to
re-run the script to pick up new photos.

## Setup

Requires [uv](https://docs.astral.sh/uv/):

```bash
uv sync
uv run playwright install chrome
```

## Usage

```bash
# Default range: August 2025 → current month
uv run python download_procare_gallery.py

# From a specific month to today
uv run python download_procare_gallery.py --start 2026-03

# A specific month range
uv run python download_procare_gallery.py --start 2026-05 --end 2026-06
```

A Chrome window opens — log in when prompted, then the script continues
automatically. Photos are saved to:

```
~/Desktop/procare_photos/
├── 2025-08/
├── 2025-09/
└── ...
```

If a month has no photos, a `debug_YYYY-MM.png` screenshot is saved so you
can confirm what the gallery looked like.

## Configuration

The gallery URL is set near the top of `download_procare_gallery.py`:

```python
GALLERY_URL = "https://schools.procareconnect.com/dashboard/gallery/<gallery-id>/photos"
```

Update this to match your own Procare gallery if you fork this script.
