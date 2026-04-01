"""
scrape_reels.py
Scrape reels captions from @littlesunandme using Playwright (real browser).

策略：
  1. 攔截 API 回應取得 reel 資料
  2. 從頁面 DOM 找出所有 reel 連結
  3. 逐一訪問每個 reel 頁面提取 caption

Usage:
    python scraper/scrape_reels.py
    python scraper/scrape_reels.py --max 100
    python scraper/scrape_reels.py --login      # 首次需要登入
    python scraper/scrape_reels.py --headless   # 不顯示瀏覽器視窗

Output: data/reels_raw.json
"""

import argparse
import io
import json
import re
import sys
import time
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

try:
    from playwright.sync_api import sync_playwright, Response
except ImportError:
    raise SystemExit("請先安裝: pip install playwright && playwright install chromium")

TARGET_URL = "https://www.instagram.com/littlesunandme/reels/"
OUTPUT_FILE = Path(__file__).parent.parent / "data" / "reels_raw.json"
SESSION_FILE = Path(__file__).parent.parent / "data" / "ig_session.json"


def _ts_to_date(ts) -> str:
    if not ts:
        return ""
    try:
        from datetime import datetime, timezone
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return str(ts)


def extract_reels_from_json(obj, results=None) -> list[dict]:
    """遞迴從任意 JSON 結構中找出 reel 資料。"""
    if results is None:
        results = []
    seen = {r["shortcode"] for r in results}

    def walk(o):
        if isinstance(o, dict):
            shortcode = o.get("shortcode") or o.get("code", "")
            is_video = o.get("is_video") or o.get("media_type") == 2 or o.get("product_type") == "clips"
            if shortcode and is_video and shortcode not in seen:
                caption = ""
                # 格式 1: edge_media_to_caption
                edges = o.get("edge_media_to_caption", {}).get("edges", [])
                if edges:
                    caption = edges[0].get("node", {}).get("text", "")
                # 格式 2: caption dict
                if not caption and isinstance(o.get("caption"), dict):
                    caption = o["caption"].get("text", "")
                # 格式 3: caption string
                if not caption and isinstance(o.get("caption"), str):
                    caption = o["caption"]

                taken_at = o.get("taken_at_timestamp") or o.get("taken_at")
                results.append({
                    "shortcode": shortcode,
                    "url": f"https://www.instagram.com/reel/{shortcode}/",
                    "date": _ts_to_date(taken_at),
                    "caption": caption.strip() if caption else "",
                    "hashtags": re.findall(r"#(\w+)", caption) if caption else [],
                    "likes": o.get("edge_liked_by", {}).get("count", 0) if isinstance(o.get("edge_liked_by"), dict) else o.get("like_count", 0),
                })
                seen.add(shortcode)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for item in o:
                walk(item)

    walk(obj)
    return results


def scrape(max_posts: int = 50, headless: bool = False, login: bool = False) -> list[dict]:
    collected: dict[str, dict] = {}

    def handle_response(response: Response):
        if len(collected) >= max_posts:
            return
        url = response.url
        if not any(k in url for k in ("graphql", "api/v1", "query", "web_profile")):
            return
        try:
            body = response.json()
            reels = extract_reels_from_json(body)
            for r in reels:
                if r["shortcode"] not in collected:
                    collected[r["shortcode"]] = r
                    print(f"  [{len(collected)}] {r['date']} — {r['caption'][:60]}...")
        except Exception:
            pass

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)

        ctx_options = {
            "viewport": {"width": 1280, "height": 900},
            "user_agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "locale": "zh-TW",
        }
        if SESSION_FILE.exists() and not login:
            ctx_options["storage_state"] = str(SESSION_FILE)
            print("✓ 載入已儲存的 IG session")

        context = browser.new_context(**ctx_options)
        page = context.new_page()

        # 手動登入模式
        if login:
            print("開啟 Instagram 登入頁面，請在瀏覽器中完成登入...")
            page.goto("https://www.instagram.com/accounts/login/", wait_until="domcontentloaded", timeout=30000)
            input("👉 在瀏覽器中登入 IG 後，回來按 Enter 繼續...")
            time.sleep(3)
            context.storage_state(path=str(SESSION_FILE))
            print(f"✓ Session 已儲存到 {SESSION_FILE}")

        # 先掛上 response handler 再導航
        page.on("response", handle_response)

        print(f"前往 {TARGET_URL}")
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=30000)
        time.sleep(5)  # 等 API 回應完成

        # 關掉彈窗
        for selector in [
            "button:has-text('Allow all cookies')",
            "button:has-text('接受所有 Cookie')",
            "button:has-text('只接受必要')",
            "[aria-label='Close']",
            "button:has-text('Not Now')",
            "button:has-text('現在不要')",
            "button:has-text('稍後再說')",
        ]:
            try:
                page.locator(selector).first.click(timeout=1500)
                time.sleep(0.5)
            except Exception:
                pass

        # 嘗試從頁面 HTML 中提取嵌入的 JSON 資料
        try:
            scripts = page.query_selector_all("script[type='application/ld+json']")
            for s in scripts:
                try:
                    data = json.loads(s.inner_text())
                    extract_reels_from_json(data, list(collected.values()))
                except Exception:
                    pass
        except Exception:
            pass

        time.sleep(3)

        # === 階段一：滾動頁面，攔截 API ===
        print("階段一：滾動頁面載入 reels...")
        last_count = 0
        no_new_count = 0

        while len(collected) < max_posts and no_new_count < 6:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(3)
            page.evaluate("window.scrollBy(0, 800)")
            time.sleep(2)

            if len(collected) == last_count:
                no_new_count += 1
                print(f"  （沒有新資料，{no_new_count}/6）")
            else:
                no_new_count = 0
                last_count = len(collected)

        # === 階段二：從 DOM 找 reel 連結，逐一訪問取 caption ===
        print("\n階段二：從頁面找出所有 reel 連結...")
        reel_links = page.evaluate("""
            () => {
                const links = document.querySelectorAll('a[href*="/reel/"]');
                return [...new Set([...links].map(a => a.getAttribute('href')))];
            }
        """)
        print(f"  找到 {len(reel_links)} 個 reel 連結")

        # 過濾掉已收集的
        new_links = []
        for link in reel_links:
            match = re.search(r"/reel/([^/]+)", link)
            if match and match.group(1) not in collected:
                new_links.append(link)

        if new_links:
            print(f"  其中 {len(new_links)} 個尚未收集，逐一訪問...")
            for i, link in enumerate(new_links):
                if len(collected) >= max_posts:
                    break
                full_url = f"https://www.instagram.com{link}" if link.startswith("/") else link
                shortcode = re.search(r"/reel/([^/]+)", link).group(1)
                try:
                    page.goto(full_url, wait_until="domcontentloaded", timeout=15000)
                    time.sleep(2)

                    # 如果 API 攔截沒抓到，嘗試從 meta tag 取
                    if shortcode not in collected:
                        try:
                            desc_el = page.query_selector('meta[property="og:description"]')
                            title_el = page.query_selector('meta[property="og:title"]')
                            caption = ""
                            if desc_el:
                                caption = desc_el.get_attribute("content") or ""
                            if not caption and title_el:
                                caption = title_el.get_attribute("content") or ""
                            if caption:
                                collected[shortcode] = {
                                    "shortcode": shortcode,
                                    "url": f"https://www.instagram.com/reel/{shortcode}/",
                                    "date": "",
                                    "caption": caption.strip(),
                                    "hashtags": re.findall(r"#(\w+)", caption),
                                    "likes": 0,
                                }
                                print(f"  [{len(collected)}] (meta) {caption[:60]}...")
                        except Exception:
                            pass
                except Exception as e:
                    print(f"  ⚠ 無法訪問 {shortcode}: {e}")

        # === 階段三：補齊空 caption 的 reels ===
        empty_reels = [sc for sc, r in collected.items() if not r["caption"]]
        if empty_reels:
            print(f"\n階段三：補齊 {len(empty_reels)} 個空 caption 的 reels...")
            for i, shortcode in enumerate(empty_reels):
                if len(collected) > max_posts:
                    break
                url = f"https://www.instagram.com/reel/{shortcode}/"
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=15000)
                    time.sleep(3)

                    # 檢查是否被 API handler 補上了
                    if collected[shortcode]["caption"]:
                        print(f"  [{i+1}/{len(empty_reels)}] ✓ (API) {collected[shortcode]['caption'][:50]}...")
                        continue

                    # 從 meta tag 取
                    caption = ""
                    for sel in ['meta[property="og:description"]', 'meta[name="description"]', 'meta[property="og:title"]']:
                        el = page.query_selector(sel)
                        if el:
                            val = el.get_attribute("content") or ""
                            if val and len(val) > len(caption):
                                caption = val

                    # 從頁面文字取
                    if not caption:
                        try:
                            # 嘗試找到 caption 元素
                            span = page.query_selector('h1') or page.query_selector('span[class*="Caption"]')
                            if span:
                                caption = span.inner_text()
                        except Exception:
                            pass

                    if caption:
                        collected[shortcode]["caption"] = caption.strip()
                        collected[shortcode]["hashtags"] = re.findall(r"#(\w+)", caption)
                        print(f"  [{i+1}/{len(empty_reels)}] ✓ {caption[:50]}...")
                    else:
                        print(f"  [{i+1}/{len(empty_reels)}] ⚠ 仍然空白: {shortcode}")
                except Exception as e:
                    print(f"  [{i+1}/{len(empty_reels)}] ⚠ 失敗: {shortcode} ({e})")

        browser.close()

    reels = [r for r in collected.values() if r["caption"]]
    print(f"\n✓ 共抓到 {len(reels)} 則有 caption 的 reels")
    return reels


def main():
    parser = argparse.ArgumentParser(description="用 Playwright 爬取 @littlesunandme reels")
    parser.add_argument("--max", type=int, default=50)
    parser.add_argument("--headless", action="store_true", help="不顯示瀏覽器視窗")
    parser.add_argument("--login", action="store_true", help="手動在瀏覽器登入 IG（儲存 session 供下次使用）")
    args = parser.parse_args()

    reels = scrape(max_posts=args.max, headless=args.headless, login=args.login)

    if not reels:
        print("⚠ 沒有抓到任何資料。試試: python scraper/scrape_reels.py --login")
        return

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(reels, f, ensure_ascii=False, indent=2)
    print(f"✓ 已儲存到 {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
