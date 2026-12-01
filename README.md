# AI 圈 X 熱度儀表板

每週把一份 AI 圈帳號在 X 上的發文收成熱度。人、指標、熱度權重都在 `config/`，換人、加欄位先改設定，不必先改程式。

維護：Crystal Chang。頁面上的人名維持英文，其餘標籤是繁體中文。

這個倉庫附上一週**範例資料**。那些數字是虛構的，用來在沒有 token 時把整條管線跑通，不是從 X 量到的。

## Overview

一支帳號在某個七天窗口裡的熱度，只和「這個窗口有發文的人」互相比較。沒發文的人留在名單上，分數是空的，也不會把別人的分數拉高或壓低。

預設追蹤 14 個帳號。窗口是最近 7 天，時間用 `Asia/Taipei`。計入原創、引用、回覆，排除轉發。

## Project structure

```
config/accounts.yaml          帳號、群組、時區、窗口天數
config/metrics.yaml           指標、熱度權重、代表貼文、比較欄位
src/ai_x_heat/                抓取、計算、週對週、報表
src/ai_x_heat/plugins.py      新聚合方式的程式插口
fixtures/example/             範例原始資料（example_data: true）
notes/                        每週人工或 AI 週記，不進熱度
data/                         每週 JSON 快照與 diff
reports/                      每週 Markdown 與 HTML
raw/                          正式抓取留下的原始包（不進 git）
examples/weekly.cron.example  沒有安裝的 cron 範例
.github/workflows/            預設關閉的每週 workflow
```

## Requirements

- Python 3.11 或以上
- 正式抓取時，還要一組看得到使用者時間軸、以及 `public_metrics.impression_count` 的 X API v2 bearer token

## Setup

在專案根目錄：

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## How to run

沒有 token 時，用範例資料跑完整週：

```bash
pytest
python -m ai_x_heat run --fixture
```

這會寫出：

- `data/2026-11-24.json`（範例的上一週，只當比較基準）
- `data/2026-12-01.json`
- `data/2026-12-01.diff.json`
- `reports/2026-12-01.md`
- `reports/2026-12-01.html`

用瀏覽器打開 `reports/2026-12-01.html`。終端機會印 `Example data only. These numbers are not from X.`

正式抓取：

```bash
cp .env.example .env
# 把 X_BEARER_TOKEN 填進 .env。不要把 .env 提交。
python -m ai_x_heat run
```

Token 只從環境變數讀。指令沒有可以傳 token 的參數，錯誤訊息也不會印出 token 的值。已存在的環境變數優先於 `.env`。

也可以拆開跑：

```bash
python -m ai_x_heat fetch
python -m ai_x_heat compute --raw raw/2026-12-01.json
python -m ai_x_heat report --week 2026-12-01
```

`fetch` 預設把原始包寫到 `raw/<週>.json`。`report` 會重讀 `notes/<週>.md`，所以只改了週記時不必重抓。

窗口終點預設是現在。要指定終點（必須帶時區）：

```bash
python -m ai_x_heat run --as-of 2026-12-01T21:00:00+08:00
```

## Configuration

兩個檔一起決定一週怎麼算。

- `config/accounts.yaml`：`timezone`、`window_days`、`groups`、`accounts`
- `config/metrics.yaml`：哪些貼文類型要計入、指標、熱度權重、代表貼文怎麼排、週對週比哪些欄、抓取的分頁與等待上限

熱度權重加總必須是 1，否則程式直接拒絕計算。

## How to change people

編輯 `config/accounts.yaml` 的 `accounts`。每一筆要有：

- `handle`：X 的 username，大小寫照帳號本身，例如 `AndrewYNg`
- `display_name`：頁面上的英文名
- `group`：必須是同一個檔案裡 `groups` 的鍵

群組標籤在 `groups.<鍵>.label_zh`。要新的群組，先在 `groups` 加一筆再引用。刪掉一筆帳號之後，下一週的 diff 會把這個人列在移出名單；上一週的快照不會被改寫。

改完之後重跑 `python -m ai_x_heat run --fixture` 或正式的 `run`。

## How to add a metric

有三層，由外而內。

**只改設定。** 內建聚合已經夠用時，在 `config/metrics.yaml` 的 `metrics` 加一筆。完整指標表會自己多一欄。`highlight: true` 會把它放到每個人的摘要列。可用的 `agg`：

| agg | 做什麼 | 還要填 |
| --- | --- | --- |
| `user_field` | 讀帳號上的欄位 | `field` |
| `count` | 計入的貼文則數 | |
| `count_type` | 某一種類型的則數 | `field`：`original`、`quote` 或 `reply` |
| `sum` | 單欄加總 | `field` |
| `mean` | 單欄平均；沒有貼文是空值 | `field` |
| `median` | 單欄中位數；偶數則取中間兩則的平均 | `field` |
| `sum_fields` | 多欄相加後再跨貼文加總 | `fields` |
| `ratio` | 分子加總 / 分母加總；分母是 0 或空值時結果是空值 | `numerator`、`denominator` |

`format` 是 `integer`、`decimal` 或 `percent`。`percent` 在資料裡存的是比值（`0.02` 表示 2%）。

要讓新指標進入熱度，在 `heat.components` 加一筆，`source` 用指標的 `id`，`transform` 用 `log` 或 `identity`，然後把所有 `weight` 調回加總 1。

**新的算法。** 內建聚合表達不了時，寫一個模組並在 `config/metrics.yaml` 的 `plugins` 列出它。說明與範例在 `src/ai_x_heat/plugins.py`：

```python
from ai_x_heat.agg import register_agg

@register_agg("p90_views")
def p90_views(posts, user, spec):
    ...
```

`posts` 已經濾好窗口與類型。回傳數字，或在算不出來時回傳 `None`。然後把 `agg: p90_views` 用在某一筆指標上。

新的熱度轉換（`log` 和 `identity` 以外）用 `ai_x_heat.heat.register_transform`，再把名字寫進 `heat.components`。

**新的原始欄位。** 指標要一個 API 還沒映射進來的數字時，改 `src/ai_x_heat/fetch.py` 的 `map_tweet`，並在 `fixtures/example/` 的貼文上補上同一個欄位。計算只認原始包，不認 X 的 JSON。

原始包裡一則貼文長這樣：

```yaml
id: "..."
author_username: sama
created_at: "2026-11-26T00:00:00Z"   # 要有時區
type: original                      # original、quote、reply、repost
text: "..."
views: 10                           # 缺了就是空值，不要補 0
likes: 1
reposts: 0
replies: 0
quotes: 0
```

## Heat formula

預設權重在 `config/metrics.yaml`：

```
熱度 = 100 ×（40% × 正規化 ln(總瀏覽) + 40% × 正規化 ln(總互動) + 20% × 正規化 互動率）
```

步驟：

1. 入選的人：這個窗口裡 `post_count > 0`，而且每個 `log` 分量都有數字。沒發文的人不入選。
2. `log` 用自然對數 `ln(max(x, 1))`。`0` 和 `1` 都變成 `0`，所以不會因為取對數而壞掉。min-max 之後，對數的底不影響 0–100 的分數。
3. 每個分量在入選的人之間做 min-max，拉到 0–1。這一輪所有人的值都一樣時：值是 `0` 就給 `0`，否則給 `1`。因此整週只有一個人、而且瀏覽、互動都大於 1、互動率也不是 0，熱度是 100。互動剛好是 1 時，`ln` 之後是 0，這一項不會因為沒有別人就變成滿分。
4. `identity` 分量如果是空值（互動率在總瀏覽為 0 時），這一項按 0，人仍然留在熱度裡。`log` 分量如果是空值（例如 API 沒有給瀏覽），這個人不進熱度，頁面上會寫缺少哪個指標。
5. 加權後乘上 `heat.scale`（預設 100），四捨五入到小數兩位。
6. 名次是競賽名次：分數相同共用名次，下一名會跳號。同分的排列用 handle，名次數字相同。

總互動 = 喜歡 + 轉發 + 回覆 + 引用，都是窗口內計入貼文的加總。互動率 = 總互動 / 總瀏覽，用的是加總，不是每則貼文互動率的平均。

## Data rules

- 計入：原創 `original`、引用 `quote`、回覆 `reply`
- 排除：轉發 `repost`。就算原始包裡還有轉發，計算也會丟掉，喜歡和瀏覽都不進加總
- 一則貼文同時是回覆又是引用時，算回覆。這個判斷在抓取時做成 `type`，計算信任 `type`
- 窗口起點包含、終點不包含，對齊 X API 的 `start_time` / `end_time`
- 快照檔名是窗口終點在 `Asia/Taipei` 的日期，例如終點 `2026-12-01T21:00:00+08:00` 的檔名是 `2026-12-01`
- 追蹤數是抓取當下的 `public_metrics.followers_count`，不是從貼文加出來的
- 瀏覽是 `public_metrics.impression_count`。欄位不存在時，該則的瀏覽是空值；只要有一則計入的貼文缺瀏覽，這個人的總瀏覽就是空值，並且不進熱度。程式不會把缺測填成 0
- 沒有計入的貼文時，加總在 JSON 裡是 0，平均、中位數、互動率、熱度是空值。頁面上這些欄顯示「—」
- 平均是算術平均。中位數在偶數則時取中間兩則的平均
- 代表貼文先比瀏覽，再比該則互動（喜歡 + 轉發 + 回覆 + 引用），再比喜歡，最後用較小的 id 讓排序穩定
- 頁面上 `integer` 欄四捨五入到整數；JSON 裡的平均和中位數保留到小數四位，互動率保留到小數六位
- 週記不進入任何一個數字

範例的當週檔 `fixtures/example/raw_current.yaml` 故意放了一則轉發和一則窗口外的貼文。跑完之後，Elon Musk 的計入貼文是 4 則、總瀏覽是 156,000,000，那兩則都不會出現。Andrew Ng 在範例的這一週沒有計入的貼文，熱度是空的；上一週他有發文，所以 diff 會標成離開熱度。

## Weekly notes

每一週一個檔，`notes/<週 id>.md`。空白範本是 `notes/_template.md`。三個標題可以用中文或英文：

```markdown
## 本週話題
## 重點
## 設計靈感
```

對應的英文標題是 `Weekly topics`、`Takeaways`、`Design inspiration`。標題以外的前言不會進頁面。檔案不存在時，頁面仍留這三格，並寫明該建立的路徑。

`python -m ai_x_heat report --week 2026-12-01` 會重讀筆記並更新該週的快照與頁面。

## Week-over-week diff

`data/<週>.diff.json` 比較這一週和 `data/` 裡更早的最近一份快照。

正式抓取會**略過** `example_data: true` 的快照，所以倉庫裡的範例週不會變成真資料的基準。範例流程是明確拿範例的上一週來比，兩份都標成範例。

名次變化 = 上週名次 − 本週名次。正數代表名次上升。任一邊沒有熱度時，熱度差和名次變化是空值。追蹤數這類數字欄仍然相減。

開始收正式資料之前，可以把 `data/` 和 `reports/` 裡的範例週刪掉，避免和真快照放在一起。程式不會拿它們來算正式的週對週，但頁面若還指到舊檔，人會看混。

## Output

| 路徑 | 內容 |
| --- | --- |
| `raw/<週>.json` | X API 映射後的原始包。在 `.gitignore` |
| `data/<週>.json` | 指標、熱度、代表貼文、週記 |
| `data/<週>.diff.json` | 和上一份快照的差 |
| `reports/<週>.md` | 給 git 閱讀的週報 |
| `reports/<週>.html` | 單檔靜態頁 |

快照的 `meta.example_data` 為真時，內文會寫明這是範例。`meta.rules` 與 `meta.heat` 記錄這一週實際用的規則和權重，所以之後改了設定，舊檔仍然能解釋自己。

## Fetching from X

抓取用官方 X API v2，base URL 是 `https://api.x.com/2`。

- `GET /2/users/by`：一次查名單。讀 `public_metrics.followers_count`
- `GET /2/users/:id/tweets`：`exclude=retweets`，`max_results=100`，帶 `start_time` 與 `end_time`，並請求 `public_metrics`、`referenced_tweets`、`note_tweet`。有 `next_token` 就繼續翻頁，預設最多 10 頁
- 長文使用 `note_tweet.text`
- `end_time` 會被拉到比請求時間早至少 30 秒（`fetch.min_seconds_before_end`），因為 API 不接受太靠近「現在」的終點

速率限制照回應標頭來，不把方案的配額寫死：

- 使用者查詢和時間軸分開計
- 回應的 `x-rate-limit-remaining` 是 0 時，下一次請求等到 `x-rate-limit-reset` 再加 1 秒
- HTTP 429 等到 reset 和 `Retry-After` 裡較晚的那個，再加緩衝
- HTTP 500、502、503、504 用 1、2、4… 秒的退避，最多 5 次
- 單次等待超過 `fetch.max_rate_limit_wait_seconds`（預設 960 秒）就停止，並請你稍後重跑
- 某一個帳號失敗不會丟掉整週；錯誤記在快照的 `meta.fetch_errors`

401 多半是 token 無效。403 多半是這個 token 的方案不能讀該端點或讀不到瀏覽數。

## Scheduling

預設不排程。

- `.github/workflows/weekly-x-heat.yml` 的 job 有 `if: false`，手動觸發也不會跑。要開啟：刪掉那一行、取消檔案裡 `schedule` 的註解，並在倉庫密鑰加入 `X_BEARER_TOKEN`。註解裡的提交步驟也還沒打開
- `examples/weekly.cron.example` 只是一行 crontab 範例，沒有被安裝

## Tests

```bash
pytest
```

測試蓋住指標（類型、窗口邊界、平均、中位數、互動率、代表貼文）、熱度公式（權重、沒發文的人不進分母、對數地板、自訂轉換）、週對週、速率限制與翻頁，以及範例週會產出報表。熱度測試裡的公式是測試自己寫的，用來對照實作。
