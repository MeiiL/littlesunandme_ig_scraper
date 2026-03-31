"""
generate_experiments.py
Convert scraped IG reels captions into experiments.json format using Claude API.

Usage:
    python generator/generate_experiments.py
    python generator/generate_experiments.py --input data/reels_raw.json --output data/experiments.json

The output format matches littlesunandme_website/data/experiments.json.
Set ANTHROPIC_API_KEY in your environment before running.
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

try:
    import anthropic
except ImportError:
    sys.exit("請先安裝: pip install anthropic")

DEFAULT_INPUT = Path(__file__).parent.parent / "data" / "reels_raw.json"
DEFAULT_OUTPUT = Path(__file__).parent.parent / "data" / "experiments.json"

BG_PALETTE = [
    "#FFF3B0",  # 黃
    "#E8F5F3",  # 薄荷
    "#FFF0E8",  # 珊瑚
    "#EEF0FF",  # 紫
    "#F0FBE8",  # 綠
    "#FFF5FF",  # 粉紫
    "#E8F0FF",  # 藍
    "#FFF8E8",  # 橘黃
]

SYSTEM_PROMPT = """\
你是「小日光與我」親子 STEAM 網站的內容編輯。
根據 Instagram reel 的文字描述，提取或推斷實驗資訊，輸出嚴格符合格式的 JSON。
若文字不像實驗（例如純分享日常），在 slug 欄位回傳空字串 ""，其他欄位留空。
只輸出 JSON，不要加任何解說或 markdown 代碼塊。
"""

USER_PROMPT_TEMPLATE = """\
以下是一則 Instagram reel 的相關資料：

Instagram URL: {url}
日期: {date}
文字內容:
{caption}

請輸出符合以下 TypeScript 介面的 JSON 物件：

{{
  "slug": string,          // kebab-case，例如 "milk-rainbow"。若不像實驗則留 ""
  "emoji": string,         // 最能代表這個實驗的單一 emoji
  "bg": string,            // 留空字串 ""（程式會自動填入顏色）
  "badge": string,         // 分類，選一個: "Science" | "Chemistry" | "Physics" | "Biology" | "Art+Science" | "Math"
  "level": number,         // 難度 1（簡單）、2（中等）、3（進階）
  "title": string,         // 實驗名稱，繁體中文，10字以內
  "desc": string,          // 一句吸引人的介紹，30字以內
  "tags": string[],        // 2-4 個標籤，例如 ["化學", "安全無毒", "5歲+"]
  "time": string,          // 所需時間，例如 "約 20 分鐘"
  "materials": string[],   // 材料清單，每項 10字以內
  "steps": string[],       // 實驗步驟，3-6 步，每步 15-25字
  "note": string,          // 以 💡 開頭的科學原理說明，60字以內
  "tips": string[],        // 3-5 個延伸探索問題或建議
  "videoType": "ig",       // 固定為 "ig"
  "videoLink": "{url}"     // 直接填入上方的 Instagram URL
}}
"""


def caption_to_experiment(client: anthropic.Anthropic, reel: dict, bg: str) -> dict | None:
    prompt = USER_PROMPT_TEMPLATE.format(
        url=reel["url"],
        date=reel["date"],
        caption=reel["caption"],
    )

    message = client.messages.create(
        model="claude-opus-4-6",
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
    )

    raw = message.content[0].text.strip()

    # 有時 Claude 會包在 ```json ... ``` 裡，把它剝掉
    raw = re.sub(r"^```(?:json)?\s*", "", raw)
    raw = re.sub(r"\s*```$", "", raw)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"  ⚠ JSON 解析失敗 ({reel['shortcode']}): {e}")
        print(f"  原始回應: {raw[:200]}")
        return None

    if not data.get("slug"):
        print(f"  → 跳過（不像實驗）: {reel['url']}")
        return None

    # 補上背景色
    data["bg"] = bg
    return data


def main():
    parser = argparse.ArgumentParser(description="將爬到的 reels 轉換成 experiments.json")
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--delay", type=float, default=1.5, help="每次 API 呼叫間隔秒數")
    args = parser.parse_args()

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        sys.exit("請設定環境變數 ANTHROPIC_API_KEY")

    if not args.input.exists():
        sys.exit(f"找不到輸入檔案: {args.input}\n請先執行 scraper/scrape_reels.py")

    with open(args.input, encoding="utf-8") as f:
        reels = json.load(f)

    print(f"共 {len(reels)} 則 reels，開始用 Claude 轉換...")

    # 若 output 已存在，載入已處理過的 slug 避免重複
    existing: list[dict] = []
    existing_slugs: set[str] = set()
    if args.output.exists():
        with open(args.output, encoding="utf-8") as f:
            existing = json.load(f)
        existing_slugs = {e["slug"] for e in existing}
        print(f"  （已有 {len(existing)} 筆，只處理新的）")

    client = anthropic.Anthropic(api_key=api_key)
    results = list(existing)

    for i, reel in enumerate(reels):
        bg = BG_PALETTE[i % len(BG_PALETTE)]
        print(f"\n[{i+1}/{len(reels)}] {reel['date']} {reel['url']}")
        print(f"  Caption: {reel['caption'][:80].strip()}...")

        experiment = caption_to_experiment(client, reel, bg)
        if experiment is None:
            continue

        if experiment["slug"] in existing_slugs:
            print(f"  → 已存在，跳過: {experiment['slug']}")
            continue

        results.append(experiment)
        existing_slugs.add(experiment["slug"])
        print(f"  ✓ 新增: {experiment['slug']} — {experiment['title']}")

        # 每次都寫入，避免中途失敗丟失進度
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)

        time.sleep(args.delay)

    print(f"\n✓ 完成！共 {len(results)} 筆實驗，已儲存到 {args.output}")


if __name__ == "__main__":
    main()
