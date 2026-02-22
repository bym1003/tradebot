# D:\multAgent AGENTS Playbook

本文件是本專案的「單一作業入口」。  
任何 Agent 在開始修改前，必須先讀完本檔，再讀 `AGENT.md` 與 `SOUL.md`。

## 1. 專案目標
- 以 SMC 為核心策略持續交易與訓練。
- 監控與交易重點標的固定為：`BTCUSDT`, `ETHUSDT`, `SOLUSDT`, `SUIUSDT`, `XRPUSDT`。
- 目標節奏：至少 `15 分鐘 3 單`（paper/sim 模式）。
- 每筆開倉固定成本：`100 USDT`（不可漂移）。
- Session 本金固定：`1000 USDT`。
- 必須輸出 `net_profit_usd` 與 `roi_pct`（收益率）。
- 所有交易、策略上下文、檢討資料要可持久化，重啟不可遺失。

## 2. 當前架構總覽
- 策略核心：`workspace/scripts/openclaw_strategy.py`
- 交易主程式：`workspace/scripts/trade_bot.py`
- 模擬券商：`workspace/scripts/virtual_broker.py`
- 監控面板/API：`workspace/scripts/monitor_server.py`
- 檢討資料彙整：`workspace/scripts/build_review_hub.py`
- 環境載入：`workspace/scripts/load_env.py`
- **Skill 目錄入口**：`skill/README.md`（路徑導引 + 策略更新紀錄，每次進 skill/ 先讀）
- **Skill 交易邏輯**：`skill/TRADING_LOGIC.md`（完整拆解，修改策略前必讀）
- **Skill 前端擴充指南**：`skill/UI_AGENTS.md`（Dashboard 結構/API/CSS 規範，修改前端前必讀）

## 3. 交易與開單邏輯（必讀）
### 3.1 交易迴圈
- 主迴圈在 `trade_bot.py`。
- 每輪掃描 5 個標的，抓 `M15/M5/M1` K 線，執行 `generate_signal()`。
- 會更新模擬持倉 PnL 與 `bot_state.json`。

### 3.2 開單規則
- 優先使用 SMC 訊號（`signal.action in buy/sell`）。
- 若 15 分鐘內單數不足 3，啟用 fallback 強制補單（仍依 SMC bias/momentum 決定方向）。
- 單筆成本固定 `100 USDT`，不使用 signal 回傳的倉位金額。
- 風險限制：
  - 單筆開倉成本有上限（避免極端過大倉位）。
  - 有每幣與總持倉上限。

### 3.3 本金重置規則
- 以 `1000 USDT` 為單一 session 本金基準。
- 若 equity 觸發「本金打完」（目前閾值 `<= 0`），自動重置回 `1000 USDT`。
- 每次重置必須寫入重大事件檔：`logs/major_events.jsonl`。

### 3.4 前端開單
- 面板開單 API：`POST /api/open_position`
- `mode=auto`：有 `virtual_account` -> `sim`，否則 `real`。

## 4. 前後端資料統一規格

### 4.1 API 端點一覽
| 方法 | 路徑 | 說明 |
|------|------|------|
| GET | `/api/snapshot` | 即時快照（account/positions/strategy/session） |
| GET | `/api/history?limit=N` | Snapshot 歷史（供 Equity 曲線） |
| GET | `/api/candles?symbol=X&granularity=15m&limit=80` | K 線資料 |
| GET | `/api/training_stats` | 訓練數據統計（win rate/PnL by symbol/close reasons） |
| GET | `/api/paper_trades?limit=N` | Paper trades 紀錄 |
| GET | `/api/bot_state` | 原始 bot_state.json |
| GET | `/api/status` | 實盤帳戶狀態 |
| POST | `/api/open_position` | 開倉（sim/real） |

### 4.2 snapshot 欄位
- `snapshot` 已正規化欄位：
  - `mode`, `btc_price`, `account`, `positions`, `strategy`, `session`
  - `positions` 統一欄位：`symbol/side/size/entry_price/mark_price/pnl/leverage/source`
  - `session` 新增欄位：`principal/net_profit/roi_pct/cycle/trades_15m/target_15m/opened_this_cycle`
- 歷史檔：`workspace/runs/2026-02-12T15-43-57Z-train01/logs/snapshot_history.jsonl`

### 4.3 前端 Dashboard
- 檔案：`workspace/scripts/monitor_server.py`（內嵌 HTML/CSS/JS）
- 圖表庫：Chart.js 4（CDN）
- 面板結構（可擴充）：
  - **Overview**：KPI 卡片 + Equity 曲線 + BTC K 線 + Position PnL 橫條圖 + SMC Pipeline
  - **Positions**：持倉摘要 + 詳細表格
  - **Training**：訓練統計（win rate/PnL by symbol/Win-Loss 甜甜圈圖/近期平倉表）
  - **History**：Snapshot 歷史表格
  - **Trade**：手動開倉表單
  - **Logs**：即時日誌
- 擴充方式：新增 `<section>` + 對應 `<button class="tab">` 即可加入新面板

## 5. 資料落地與檢討輸出
### 5.1 日誌/狀態檔
- `workspace/runs/2026-02-12T15-43-57Z-train01/logs/bot_state.json`
- `workspace/runs/2026-02-12T15-43-57Z-train01/logs/virtual_broker.json`
- `workspace/runs/2026-02-12T15-43-57Z-train01/logs/paper_trades.jsonl`
- `workspace/runs/2026-02-12T15-43-57Z-train01/logs/sft_training_data.jsonl`
- `workspace/runs/2026-02-12T15-43-57Z-train01/logs/snapshot_history.jsonl`

### 5.2 檢討資料夾（LLM 專用）
- 產生器：`workspace/scripts/build_review_hub.py`
- 輸出根目錄：`workspace/review_hub/`
- 每次輸出一包時間戳資料夾，並更新 `workspace/review_hub/LATEST.txt`

## 6. Agent 作業流程（強制）
1. 先讀：`AGENTS.md` -> `AGENT.md` -> `SOUL.md`
2. 若任務涉及策略/交易/風控修改，必須先讀：`skill/README.md` → `skill/TRADING_LOGIC.md`
3. 若任務涉及前端 Dashboard 修改/新增面板，必須先讀：`skill/README.md` → `skill/UI_AGENTS.md`
4. 再確認任務是否影響：
   - 策略邏輯（`openclaw_strategy.py`）
   - 開單執行（`trade_bot.py`/`virtual_broker.py`）
   - 前端呈現（`monitor_server.py`）
   - 資料檔規格（logs/review_hub）
4. 修改時維持向後相容：
   - 不可破壞 `api/snapshot` 欄位結構
   - 不可改掉既有 logs 關鍵欄位名稱
5. 修改後至少驗證：
   - Python AST 無錯
   - `monitor_server.py` 可啟動
   - `/api/snapshot` 與 `/api/history` 回 200
   - `trade_bot.py` 可進入主迴圈
6. 若修改了策略/交易/風控邏輯：
   - 同步更新 `skill/TRADING_LOGIC.md` 對應章節。
   - 在 `skill/README.md` §2 新增一筆 Changelog 紀錄。

## 7. 啟動命令（PowerShell）
```powershell
cd D:\multAgent
$env:PYTHONIOENCODING='utf-8'
python workspace/scripts/monitor_server.py
```

```powershell
cd D:\multAgent
$env:PYTHONIOENCODING='utf-8'
python workspace/scripts/trade_bot.py
```

## 8. 禁止事項
- 未經確認不得改動交易資料結構欄位名稱。
- 不可刪除歷史檔（`snapshot_history.jsonl`, `paper_trades.jsonl`, `sft_training_data.jsonl`）。
- 不可將策略從 SMC 核心改為無關策略（除非明確需求）。
- 不可在回報中輸出 API 金鑰或敏感資訊。

## 9. 版本更新規則
- 每次重大改動（策略、開單、資料格式）需同步更新本檔對應章節。
- 策略/交易/風控邏輯變更時，必須同步更新 `skill/TRADING_LOGIC.md`，並在 `skill/README.md` §2 留下 Changelog。
- 若本檔或 Skill 檔與實際程式不一致，先修文件再進行下一步任務。
