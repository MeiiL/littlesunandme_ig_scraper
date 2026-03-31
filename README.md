# littlesunandme IG Reels → Experiments

從 [@littlesunandme](https://www.instagram.com/littlesunandme/) 爬取 reels 文字，用 Claude API 自動轉換成 `experiments.json` 格式，供 `littlesunandme_website` 使用。

## 流程

```
IG reels
  ↓ scraper/scrape_reels.py
data/reels_raw.json
  ↓ generator/generate_experiments.py (Claude API)
data/experiments.json
  ↓ 複製到 littlesunandme_website/data/experiments.json
```

## 環境準備

Python 需要 3.12+，用 winget 安裝：

```powershell
winget install Python.Python.3.12
```

安裝套件與瀏覽器：

```powershell
pip install -r requirements.txt
python -m playwright install chromium
```

## 步驟 1：爬取 reels

用 Playwright 開真實 Chromium 瀏覽器，攔截 Instagram API 回應取得 reel 文字。

```powershell
python scraper/scrape_reels.py           # 爬最新 50 則
python scraper/scrape_reels.py --max 20  # 只爬 20 則
python scraper/scrape_reels.py --headless  # 不顯示瀏覽器視窗
```

輸出：`data/reels_raw.json`

> **注意**：Instagram 可能因為網路環境不同而限制爬取數量，若抓不到資料可以去掉 `--headless` 觀察瀏覽器行為。

## 步驟 2：用 Claude 轉換成 experiments.json

```powershell
set ANTHROPIC_API_KEY=sk-ant-...
python generator/generate_experiments.py
```

輸出：`data/experiments.json`

- 已處理過的 slug 不會重複處理（增量更新）
- 不像實驗的 reel 會自動跳過

## 步驟 3：複製到網站

```powershell
copy data\experiments.json ..\littlesunandme_website\data\experiments.json
```

## 一鍵更新（完整 pipeline）

```powershell
python scraper/scrape_reels.py --max 50
set ANTHROPIC_API_KEY=sk-ant-...
python generator/generate_experiments.py
copy data\experiments.json ..\littlesunandme_website\data\experiments.json
```

## experiments.json 欄位說明

| 欄位 | 說明 |
|------|------|
| `slug` | kebab-case ID，例如 `milk-rainbow` |
| `emoji` | 代表實驗的 emoji |
| `bg` | 卡片背景色（自動填入） |
| `badge` | 分類：Science / Chemistry / Physics / Biology / Art+Science / Math |
| `level` | 難度 1-3 |
| `title` | 實驗名稱（繁體中文） |
| `desc` | 一句介紹 |
| `tags` | 標籤陣列，例如 `["化學", "5歲+"]` |
| `time` | 所需時間 |
| `materials` | 材料清單 |
| `steps` | 步驟陣列 |
| `note` | 💡 科學原理 |
| `tips` | 延伸探索建議 |
| `videoType` | `"ig"` |
| `videoLink` | Instagram reel URL |
