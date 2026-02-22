# 前端 Dashboard UI 擴充指南

> **本檔用途**：所有 Agent 在修改前端 Dashboard 或新增面板/元件前，必須先讀此檔。
> **目標**：確保前端擴充有一致的架構、命名與樣式規範，避免重複或衝突。

---

## 1. 檔案位置

| 項目 | 路徑 |
|------|------|
| Dashboard 主檔（後端 + 內嵌 HTML） | `workspace/scripts/monitor_server.py` |
| 交易邏輯 Skill（後端邏輯參照） | `skill/TRADING_LOGIC.md` |
| 專案作業入口 | `AGENTS.md` |

> Dashboard 使用 **單檔內嵌** 架構：HTML/CSS/JS 全部寫在 `monitor_server.py` 的 `DASHBOARD_HTML` 變數中。

---

## 2. 目前 Dashboard 結構

### 2.1 面板（Tabs）

| Tab ID | 按鈕文字 | 用途 |
|--------|----------|------|
| `overview` | 總覽 | KPI 卡片 + 權益曲線 + BTC K 線 + 持倉 PnL 長條圖 + SMC Pipeline |
| `positions` | 持倉 | 持倉摘要 + 持倉明細表格 |
| `training` | 訓練 | 訓練統計卡片 + 分幣種 PnL + 勝率甜甜圈 + 近期平倉紀錄 |
| `history` | 歷史 | 快照歷史表格 |
| `trade` | 交易 | 手動開倉表單 |
| `logs` | 日誌 | 即時日誌輸出 |

### 2.2 KPI 卡片（6 格）

| ID | 標籤 | 資料來源 |
|----|------|----------|
| `kBtc` | BTC 價格 | `snapshot.btc_price` |
| `kEq` | 權益 | `snapshot.account.equity` |
| `kProfit` | 淨利 | `snapshot.session.net_profit` |
| `kRoi` | ROI | `snapshot.session.roi_pct` |
| `kPnl` | 未實現 PnL | `snapshot.account.unrealized_pnl` |
| `kPos` | 持倉數 | `snapshot.positions.length` |

### 2.3 圖表實例

| 變數名 | 類型 | 用途 |
|--------|------|------|
| `eqChartInst` | Line | 權益曲線 |
| `btcChartInst` | Line | BTC/USDT 15m 價格 |
| `pnlChartInst` | Bar | 持倉 PnL 橫條 |
| `symChartInst` | Bar | 分幣種 PnL |
| `wlChartInst` | Doughnut | 勝/敗比例 |

---

## 3. API 端點一覽

| 方法 | 路徑 | 回傳 | 用途 |
|------|------|------|------|
| GET | `/api/snapshot` | JSON | 即時快照（account/positions/strategy/session） |
| GET | `/api/history?limit=N` | JSON Array | Snapshot 歷史（供權益曲線） |
| GET | `/api/candles?symbol=X&granularity=15m&limit=80` | JSON Array | K 線資料 |
| GET | `/api/training_stats` | JSON | 訓練數據統計 |
| GET | `/api/paper_trades?limit=N` | JSON Array | Paper trades 紀錄 |
| GET | `/api/bot_state` | JSON | 原始 bot_state.json |
| GET | `/api/status` | JSON | 實盤帳戶狀態 |
| POST | `/api/open_position` | JSON | 開倉（sim/real） |

> 新增 API 時，需同步更新 `AGENTS.md §4.1` 的端點表。

---

## 4. 新增面板 SOP

### 步驟一：後端（若需要新 API）

```python
# 在 monitor_server.py 中新增函式
def get_my_new_data():
    # 讀取/計算邏輯
    return {"key": "value"}

# 在 MonitorHandler.do_GET 中新增路由
if path == "/api/my_new_data":
    self._respond(200, "application/json",
        json.dumps(get_my_new_data(), ensure_ascii=False))
    return
```

### 步驟二：前端 HTML

```html
<!-- 在 .tabs 區塊新增按鈕 -->
<button class="tab" data-tab="myPanel">我的面板</button>

<!-- 在最後一個 </section> 之後新增 -->
<section id="myPanel" class="panel">
  <div class="card full">
    <div class="card-title">
      <div class="dot-ind"></div>我的面板標題
    </div>
    <div id="myContent"></div>
  </div>
</section>
```

### 步驟三：前端 JS

```javascript
// 新增資料抓取函式
async function fetchMyData(){
  try{
    const data = await(await fetch('/api/my_new_data')).json();
    document.getElementById('myContent').innerHTML = '...';
  }catch(e){ lg('err', `myData: ${e.message}`) }
}

// 在 tab 切換邏輯中加入
// (已自動處理，只要 data-tab 與 section id 一致即可)

// 若需要自動刷新，加入 setInterval
setInterval(fetchMyData, 10000);
```

### 步驟四：樣式

- 使用既有 CSS 變數（見 §5）
- 卡片用 `.card`，表格用 `<table>`，統計用 `.stats-grid > .stat-card`
- 圖表容器用 `.chart-box`

---

## 5. CSS 設計規範

### 5.1 色彩變數（:root）

| 變數 | 色碼 | 用途 |
|------|------|------|
| `--bg` | `#0a0e1a` | 頁面底色 |
| `--surface` | `#111827` | 表面/工具列 |
| `--card` | `#1a2332` | 卡片背景 |
| `--border` | `#2d3a4f` | 邊框 |
| `--text` | `#e5e7eb` | 主文字 |
| `--muted` | `#6b7280` | 次要文字 |
| `--accent` | `#3b82f6` | 主色（藍） |
| `--accent2` | `#6366f1` | 輔色（紫） |
| `--green` | `#10b981` | 正向/盈利 |
| `--red` | `#ef4444` | 負向/虧損 |
| `--yellow` | `#f59e0b` | 警告/BTC |
| `--cyan` | `#06b6d4` | 資訊 |

### 5.2 命名慣例

- Tab button: `class="tab"` + `data-tab="panelId"`
- Section: `id="panelId"` + `class="panel"`
- 卡片: `class="card"` / `class="card full"`
- 圖表容器: `class="chart-box"`
- KPI: `class="kpi kpi-xxx"`
- 正/負色: `class="up"` / `class="dn"`
- 多空: `class="pos-long"` / `class="pos-short"`
- 等寬字型: `class="mono"`

### 5.3 響應式斷點

| 寬度 | 調整 |
|------|------|
| `<= 1100px` | KPI 3 欄、row2/row-equal 單欄、stats-grid 2 欄 |
| `<= 700px` | KPI 2 欄、form-grid 單欄 |

---

## 6. 圖表規範（Chart.js 4）

- CDN: `https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js`
- 全域設定已套用: `Chart.defaults.color` / `Chart.defaults.borderColor`
- 更新邏輯：先檢查 instance 是否存在，存在則更新 data + `.update()`，否則 `new Chart()`
- 所有圖表設定 `responsive: true, maintainAspectRatio: false`

---

## 7. 語言規範

- Dashboard 介面語言：**繁體中文**
- 所有使用者看得到的文字（按鈕、標籤、表頭、提示）一律使用繁體中文
- 技術名詞可保留英文（如 BTC、PnL、ROI、Bias、Killzone、SMC）
- 變數名/函式名/API 路徑維持英文

---

## 8. 擴充檢查清單

新增/修改前端時，確認以下事項：

```
[ ] 1. 讀過本檔（skill/UI_AGENTS.md）
[ ] 2. 新 API 端點已加入 monitor_server.py 的 do_GET/do_POST
[ ] 3. 新面板的 tab button data-tab 與 section id 一致
[ ] 4. 使用既有 CSS 變數，未引入新的硬編碼色碼
[ ] 5. 圖表遵守「存在則 update / 不存在則 new」模式
[ ] 6. 介面文字使用繁體中文
[ ] 7. 驗證 Python AST 無錯
[ ] 8. monitor_server.py 可啟動、API 回 200
[ ] 9. 同步更新 AGENTS.md §4（若新增 API）
[ ] 10. 同步更新本檔 §2（若新增面板/KPI/圖表）
[ ] 11. 在 skill/README.md §2 新增 Changelog 紀錄
```

---

## 9. 禁止事項

- 不可將 Dashboard 拆成獨立 HTML/CSS/JS 檔案（維持單檔內嵌架構）
- 不可移除現有面板或 API 端點（向後相容）
- 不可引入 Chart.js 以外的圖表庫（除非明確需求）
- 不可使用 emoji 作為按鈕文字（用純繁體中文）
- 不可在前端硬編碼 API 路徑前綴（統一使用相對路徑 `/api/...`）

## 10. Model & Close-Logic Panels (2026-02-18)

### 10.1 New Backend APIs for Dashboard
- `GET /api/models`
  - active model, supported models, data source, mandatory wick config, open positions by model
- `GET /api/close_logic_samples?limit=N`
  - latest close-logic training records
- `GET /api/exit_reasons?limit=N`
  - aggregated close reasons and PnL by model
- `GET /api/liquidation_heatmap?symbol=BTCUSDT`
  - symbol-level sweep + liquidation zones snapshot

### 10.2 New Frontend Blocks
- `#modelSummary` in Overview
  - shows active model, real-data source, mandatory wick status, open-position counts by model
- `#exitReasonSummary` in Overview
  - top close reasons and model-level PnL summary
- `#closeLogicBox` in Training
  - table view for close-logic samples (threat score, MFE/MAE, RR, close reason, ROI)

### 10.3 Frontend Update Hooks
- Added periodic refresh for model and close-logic data:
  - `fetchModelSummary()`
  - `fetchCloseLogic()`
- Integrated into `refreshAll()` and timed intervals.

## 10.4 Profit-Tuning UI Additions (2026-02-18)
- `/api/models` now includes `model_min_market_fit`.
- Overview model summary shows market-fit threshold in addition to active model, data source, and wick policy.
- Use this value to confirm whether entries are being filtered too strictly or too loosely.

## 10.5 Python Monitor Aggregation (2026-02-18)
- Added backend API:
  - `GET /api/python_monitors?events_limit=N`
- Aggregates monitoring data from:
  - `bot_state.json`
  - `optimizer_state.json`
  - `regime_lab_status.json`
  - `liquidity_map.json`
  - `major_events.jsonl`
- Added overview block:
  - `#pythonMonitorSummary`
- Added periodic frontend hook:
  - `fetchPythonMonitors()`
  - integrated into `refreshAll()` and interval refresh.

## 10.6 Position vs Monitor Visual Separation (2026-02-18)
- Position panel is explicitly open-only:
  - title updated to `目前持倉（僅開倉）`
  - summary row now includes `開倉幣種`
- Snapshot/UI open-position filtering is stricter:
  - ignore non-open status
  - ignore rows with close markers (`close_time`/`closed_at`/`closed`)
  - ignore `size <= 0`
- Liquidity Lab cards now show explicit position state badge:
  - `持倉中`
  - `監控中(無倉)`
- Added visual note under lab update time to prevent monitor cards being mistaken for open positions.
