"""
scrape_reels.py
Scrape reels captions from @littlesunandme using Playwright (real browser).

策略：攔截 Instagram 的 API 回應取得 reel 資料，同時滾動頁面觸發更多載入。

Usage:
    python scraper/scrape_reels.py
    python scraper/scrape_reels.py --max 30
    python scraper/scrape_reels.py --headless   # 不顯示瀏覽器視窗（可能較容易被擋）

Output: data/reels_raw.json
"""

import argparse
import io
import json
import re
import sys
import time
from pathlib import Path

# Windows CP950 相容：強制 stdout 使用 UTF-8
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

try:
    from playwright.sync_api import sync_playwright, Response
except ImportError:
    raise SystemExit("請先安裝: pip install playwright && playwright install chromium")

TARGET_URL = "https://www.instagram.com/littlesunandme/reels/"
OUTPUT_FILE = Path(__file__).parent.parent / "data" / "reels_raw.json"


def extract_reels_from_response(response_json: dict) -> list[dict]:
    """從 Instagram API 回應中遞迴找出 reel 資料。"""
    results = []

    def walk(obj):
        if isinstance(obj, dict):
            # reel / video post
            if obj.get("__typename") in ("XDTMediaDict", "GraphVideo") or (
                obj.get("is_video") and obj.get("shortcode")
            ):
                shortcode = obj.get("shortcode", "")
                caption_edges = (
                    obj.get("edge_media_to_caption", {}).get("edges", [])
                    or obj.get("caption", {}) and []
                )
                # caption 有兩種格式
                caption = ""
                if caption_edges:
                    caption = caption_edges[0].get("node", {}).get("text", "")
                elif isinstance(obj.get("caption"), dict):
                    caption = obj["caption"].get("text", "")
                elif isinstance(obj.get("caption"), str):
                    caption = obj["caption"]

                taken_at = obj.get("taken_at_timestamp") or obj.get("taken_at")
                if shortcode and caption:
                    results.append({
                        "shortcode": shortcode,
                        "url": f"https://www.instagram.com/reel/{shortcode}/",
                        "date": _ts_to_date(taken_at),
                        "caption": caption.strip(),
                        "hashtags": re.findall(r"#(\w+)", caption),
                        "likes": (
                            obj.get("edge_liked_by", {}).get("count")
                            or obj.get("like_count")
                            or 0
                        ),
                    })
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)

    walk(response_json)
    return results


def _ts_to_date(ts) -> str:
    if not ts:
        return ""
    try:
        from datetime import datetime, timezone
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return str(ts)


def scrape(max_posts: int = 50, headless: bool = False) -> list[dict]:
    collected: dict[str, dict] = {}  # shortcode → reel

    def handle_response(response: Response):
        if len(collected) >= max_posts:
            return
        url = response.url
        if "graphql" not in url and "api/v1" not in url and "query" not in url:
            return
        try:
            body = response.json()
            reels = extract_reels_from_response(body)
            for r in reels:
                if r["shortcode"] not in collected:
                    collected[r["shortcode"]] = r
                    print(f"  [{len(collected)}] {r['date']} — {r['caption'][:60]}...")
        except Exception:
            pass

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context(
            viewport={"width": 1280, "height": 900},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            locale="zh-TW",
        )
        page = context.new_page()
        page.on("response", handle_response)

        print(f"開啟瀏覽器，前往 {TARGET_URL}")
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=30000)

        # 關掉 cookie / 登入彈窗
        for selector in [
            "button:has-text('Allow all cookies')",
            "button:has-text('接受所有 Cookie')",
            "button:has-text('只接受必要')",
            "[aria-label='Close']",
            "button:has-text('Not Now')",
            "button:has-text('現在不要')",
        ]:
            try:
                page.locator(selector).first.click(timeout=2000)
            except Exception:
                pass

        print("開始滾動以載入更多 reels...")
        last_count = 0
        no_new_count = 0

        while len(collected) < max_posts and no_new_count < 5:
            page.evaluate("window.scrollBy(0, window.innerHeight * 3)")
            time.sleep(2)

            if len(collected) == last_count:
                no_new_count += 1
            else:
                no_new_count = 0
                last_count = len(collected)

        browser.close()

    reels = list(collected.values())
    print(f"\n✓ 共抓到 {len(reels)} 則 reels")
    return reels


def main():
    parser = argparse.ArgumentParser(description="用 Playwright 爬取 @littlesunandme reels")
    parser.add_argument("--max", type=int, default=50)
    parser.add_argument("--headless", action="store_true", help="不顯示瀏覽器視窗")
    args = parser.parse_args()

    reels = scrape(max_posts=args.max, headless=args.headless)

    if not reels:
        print("⚠ 沒有抓到任何資料，Instagram 可能要求登入。請手動在開啟的瀏覽器中登入後重試。")
        return

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(reels, f, ensure_ascii=False, indent=2)
    print(f"✓ 已儲存到 {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
