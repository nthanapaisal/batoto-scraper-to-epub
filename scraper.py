import os
import time
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
import requests
from ebooklib import epub
from playwright.sync_api import sync_playwright
import time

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

def get_chapter_links(series_url):
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        page.goto(series_url, wait_until="domcontentloaded")

        # give JS time to render chapter list
        time.sleep(3)

        # grab all chapter links
        links = page.eval_on_selector_all(
            "a[href*='/chapter/']",
            "elements => elements.map(e => e.href)"
        )

        browser.close()

    # remove duplicates & sort
    links = sorted(set(links), key=lambda x: int(x.split("/")[-1]))
    return links

from ebooklib import epub
import os

def make_epub_reader(chapter_dir, manga_name, chapter_title="Chapter"):
    base_dir = os.path.dirname(chapter_dir)

    safe_name = manga_name.replace(" ", "_")
    epub_dir = os.path.join(base_dir, "epub", safe_name)
    os.makedirs(epub_dir, exist_ok=True)

    epub_path = os.path.join(epub_dir, f"Ch_{chapter_dir}.epub")

    book = epub.EpubBook()
    book.set_identifier(f"{safe_name}-{chapter_dir}")
    book.set_title(f"{manga_name} — {chapter_title}")
    book.set_language("en")
    book.add_author("Offline Reader")
    # Force reflowable (so Apple Books can offer Scrolling View)
    book.add_metadata(None, "meta", "reflowable", {"property": "rendition:layout"})
    book.add_metadata(None, "meta", "none", {"property": "rendition:spread"})
    book.add_metadata(None, "meta", "auto", {"property": "rendition:flow"})

    spine = ["nav"]
    chapters = []

    images = sorted([
        f for f in os.listdir(chapter_dir)
        if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
    ])

    for idx, img_name in enumerate(images, start=1):
        img_path = os.path.join(chapter_dir, img_name)

        with open(img_path, "rb") as f:
            img_data = f.read()

        img_item = epub.EpubItem(
            uid=img_name,
            file_name=f"images/{img_name}",
            media_type="image/jpeg",
            content=img_data
        )
        book.add_item(img_item)

        html = epub.EpubHtml(
            title=f"Page {idx}",
            file_name=f"page_{idx}.xhtml",
            content=f"""
            <html>
              <body style="margin:0; padding:0;">
                <img src="images/{img_name}" style="width:100%; height:auto;" />
              </body>
            </html>
            """
        )

        book.add_item(html)
        chapters.append(html)
        spine.append(html)

    book.toc = chapters
    book.spine = spine
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())

    epub.write_epub(epub_path, book)

    print(f"EPUB created: {epub_path}")

def cleanup_images(chapter_dir):
    if not os.path.exists(chapter_dir):
        return

    for root, dirs, files in os.walk(chapter_dir, topdown=False):
        for name in files:
            os.remove(os.path.join(root, name))
        for name in dirs:
            os.rmdir(os.path.join(root, name))

    os.rmdir(chapter_dir)

def scrape_chapter(chapter_url, chapter_num, manga_name):
    os.makedirs(chapter_num, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        page.goto(chapter_url, wait_until="domcontentloaded")

        # inject your Safari fix
        page.add_script_tag(content=FIX_JS)

        # scroll to force lazy loading
        for _ in range(6):
            page.mouse.wheel(0, 3000)
            time.sleep(1)

        html = page.content()
        browser.close()

    soup = BeautifulSoup(html, "lxml")

    images = []
    for img in soup.find_all("img"):
        src = img.get("src")
        if src and src.startswith("http"):
            images.append(src)

    print(f"Found {len(images)} images")

    # download images
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": "https://xbato.com/"
    }

    for i, url in enumerate(images, start=1):
        ext = url.split(".")[-1].split("?")[0]
        filename = f"{chapter_num}/{i:03d}.{ext}"

        r = requests.get(url, headers=headers, timeout=15)
        if r.status_code == 200:
            with open(filename, "wb") as f:
                f.write(r.content)
        else:
            print(f"Failed: {url}")

    make_epub_reader(chapter_num, manga_name, chapter_title=f"Chapter {chapter_num}")
    cleanup_images(chapter_num)

    print("Chapter completed.")

if __name__ == "__main__":
    SERIES_URL = "https://xbato.com/series/99500/the-elegant-sea-of-savagery-official"

    chapter_links = get_chapter_links(SERIES_URL)

    print(f"Found {len(chapter_links)} chapters")

    chapter_links = get_chapter_links(SERIES_URL)

    for idx, url in enumerate(chapter_links, start=1):
        print(f"Scraping chapter {idx}")
        scrape_chapter(url, str(idx), "the-elegant-sea-of-savagery-official")


