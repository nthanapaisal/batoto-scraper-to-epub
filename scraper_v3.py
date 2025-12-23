import os
import time
import requests
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
from ebooklib import epub
import sys

# ==========================
# CONFIG
# ==========================
if len(sys.argv) != 3:
    print("Usage: python scraper.py SERIES_URL MANGA_NAME")
    print('Example: python scraper.py "https://xbato.com/series/99500/..." "elegant_sea"')
    sys.exit(1)

SERIES_URL = sys.argv[1]
MANGA_NAME = sys.argv[2]
print(f"Reading {SERIES_URL}")
CHAPTERS_PER_EPUB = 10
TEST_LIMIT = None  # set to None for full run

# ==========================
# JS FIX (required)
# ==========================
FIX_JS = """
(function() {
    'use strict';
    function rewriteImages() {
        document.querySelectorAll('img').forEach(img => {
            if (img.src && img.src.includes('//k') && img.src.includes('.mb')) {
                img.referrerPolicy = "no-referrer";
                img.src = img.src.replace('//k', '//n');
            }
        });
    }
    if (document.readyState === 'loading') {
        document.addEventListener("DOMContentLoaded", rewriteImages);
    } else {
        rewriteImages();
    }
    const observer = new MutationObserver(rewriteImages);
    observer.observe(document.documentElement, { childList: true, subtree: true });
})();
"""

# ==========================
# GET CHAPTER LINKS
# ==========================
def get_chapter_links(series_url):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(series_url, wait_until="domcontentloaded")
        time.sleep(3)

        links = page.eval_on_selector_all(
            "a[href*='/chapter/']",
            "els => els.map(e => e.href)"
        )

        browser.close()

    links = sorted(set(links), key=lambda x: int(x.split("/")[-1]))
    return links[:TEST_LIMIT] if TEST_LIMIT else links

# ==========================
# SCRAPE ONE CHAPTER
# returns list of image URLs or None on failure
# ==========================
def scrape_chapter(page, chapter_url):
    page.goto(chapter_url, wait_until="domcontentloaded")
    page.add_script_tag(content=FIX_JS)

    # same scrolling behavior as before
    for _ in range(6):
        page.mouse.wheel(0, 3000)
        page.wait_for_timeout(1000)

    html = page.content()
    soup = BeautifulSoup(html, "lxml")

    images = []
    for img in soup.find_all("img"):
        src = img.get("src")
        if src and src.startswith("http"):
            images.append(src)

    return images

# ==========================
# BUILD ONE EPUB (atomic)
# ==========================
def build_epub(volume, volume_index):
    epub_dir = os.path.join("epub", MANGA_NAME)
    os.makedirs(epub_dir, exist_ok=True)

    book = epub.EpubBook()
    book.set_identifier(f"{MANGA_NAME}-vol-{volume_index}")
    book.set_title(f"{MANGA_NAME} — Volume {volume_index}")
    book.set_language("en")
    book.add_author("Offline Reader")

    # AUTHOR ENABLES VERTICAL SCROLLING
    book.add_metadata(None, "meta", "reflowable", {"property": "rendition:layout"})
    book.add_metadata(None, "meta", "none", {"property": "rendition:spread"})
    book.add_metadata(None, "meta", "auto", {"property": "rendition:flow"})

    spine = ["nav"]
    toc = []

    for chapter_num, image_urls in volume:
        img_tags = []

        for i, url in enumerate(image_urls):
            ext = url.split(".")[-1].split("?")[0].lower()
            media = {
                "jpg": "image/jpeg",
                "jpeg": "image/jpeg",
                "png": "image/png",
                "webp": "image/webp"
            }.get(ext, "image/jpeg")

            img_name = f"ch{chapter_num}_{i}.{ext}"

            try:
                r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
                if r.status_code != 200:
                        continue
            except Exception:
                continue

            book.add_item(epub.EpubItem(
                uid=img_name,
                file_name=f"images/{img_name}",
                media_type=media,
                content=r.content
            ))

            img_tags.append(
                f'<img src="images/{img_name}" style="display:block;width:100%;height:auto;" />'
            )

        html = epub.EpubHtml(
            title=f"Chapter {chapter_num}",
            file_name=f"chapter_{chapter_num}.xhtml",
            content=f"""
            <html>
              <body style="margin:0;padding:0;background:black;">
                {''.join(img_tags)}
              </body>
            </html>
            """
        )

        book.add_item(html)
        toc.append(html)
        spine.append(html)

    book.toc = toc
    book.spine = spine
    book.add_item(epub.EpubNav())
    book.add_item(epub.EpubNcx())

    path = os.path.join(epub_dir, f"Volume_{volume_index:02d}.epub")
    epub.write_epub(path, book)
    print(f"✅ Created {path}")

# ==========================
# MAIN
# ==========================
def main():
    chapter_links = get_chapter_links(SERIES_URL)
    print(f"Found {len(chapter_links)} chapters")

    volume = []
    volume_index = 1

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        for idx, url in enumerate(chapter_links, start=1):
            print(f"Scraping chapter {idx}")
            images = scrape_chapter(page, url)

            if images is None:
                print("🚫 Volume aborted due to failed chapter")
                volume.clear()
                continue

            volume.append((idx, images))

            if len(volume) == CHAPTERS_PER_EPUB:
                build_epub(volume, volume_index)
                volume.clear()
                volume_index += 1

        if volume:
            build_epub(volume, volume_index)

        browser.close()

if __name__ == "__main__":
    main()
