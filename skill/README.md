# Skill Directory — 路徑導引與策略更新紀錄

> **本檔用途**：Skill 資料夾的唯一入口索引。
> **強制規則**：每次優化/修改策略後，必須在 §2 新增一筆更新紀錄，再同步對應 Skill 檔內容。

---

## 1. Skill 檔案索引

| 檔案 | 用途 | 何時必讀 |
|------|------|----------|
| [`TRADING_LOGIC.md`](./TRADING_LOGIC.md) | 交易邏輯完整拆解：Pipeline 7 步、開單規則、風控參數、持倉管理、狀態持久化 | 修改策略 / 交易 / 風控前 |
| [`UI_AGENTS.md`](./UI_AGENTS.md) | 前端 Dashboard 擴充指南：面板結構、API 對照、CSS 規範、新增面板 SOP | 修改前端 / 新增面板前 |
| `README.md`（本檔） | Skill 路徑導引 + 策略更新歷史紀錄 | 每次進入 skill/ 時 |

> 新增 Skill 檔時，務必在上表補上一行。

---

## 2. 策略更新紀錄（Changelog）

每次策略優化必須在此新增一筆，格式：

```
### YYYY-MM-DD — 簡述標題
- **變更範圍**：列出影響的檔案
- **變更內容**：具體描述做了什麼
- **參數異動**：列出修改前後的參數值（若有）
- **同步狀態**：✅ 已同步 TRADING_LOGIC.md / ❌ 待同步
```

---

### 2026-02-13 — 初始建立 Skill 體系
- **變更範圍**：`skill/TRADING_LOGIC.md`, `skill/README.md`, `AGENTS.md`, `AGENT.md`, `SOUL.md`
- **變更內容**：
  - 從 `openclaw_strategy.py`, `trade_bot.py`, `virtual_broker.py` 提取完整交易邏輯，建立 `TRADING_LOGIC.md`
  - 建立本索引檔，作為 Skill 目錄入口與策略更新紀錄
  - `AGENTS.md` §2 加入 Skill 參照路徑、§6 加入讀取與回寫流程、§9 加入同步規則
  - `AGENT.md` On Start 加入 `AGENTS.md` 與 `skill/TRADING_LOGIC.md` 讀取步驟、Completion 加入回寫要求
  - `SOUL.md` Workspace Boundary 補上 `AGENTS.md` 為 read-only
- **參數異動**：無（首次建立，參數從程式碼原封記錄）
- **同步狀態**：✅ 已同步 TRADING_LOGIC.md

### 2026-02-13 — Dashboard 全面重構 + 新增 API 端點
- **變更範圍**：`monitor_server.py`, `AGENTS.md §4`, `skill/TRADING_LOGIC.md §8`
- **變更內容**：
  - 前端 Dashboard 完全重寫：暗色主題、Chart.js 圖表（Equity 曲線/BTC K 線/Position PnL/Win-Loss 甜甜圈/Symbol PnL）
  - 新增 6 個面板：Overview / Positions / Training / History / Trade / Logs
  - 新增 API：`/api/training_stats`（訓練統計）、`/api/paper_trades`（交易紀錄）
  - snapshot 新增 `session` 欄位（principal/net_profit/roi_pct/cycle 等）
  - AGENTS.md §4 改為完整 API 一覽表 + Dashboard 結構說明
  - TRADING_LOGIC.md 新增 §8 前端 API 一覽 + 擴充指南
- **參數異動**：無
- **同步狀態**：✅ 已同步

### 2026-02-13 — 前端新增每筆交易 ROI 顯示
- **變更範圍**：`trade_bot.py`, `monitor_server.py`, `skill/README.md`
- **變更內容**：
  - `trade_bot.py` close record 新增 `size`, `roi_pct`, `margin` 三個欄位
  - `monitor_server.py` 新增 `get_broker_history()` 函式（從 virtual_broker.json 讀取完整平倉紀錄含 ROI）
  - `get_training_stats()` 改用 broker history 計算 ROI 統計（整體/平均/最佳/最差）
  - 訓練面板新增 3 排統計卡片：ROI 四格 + 獲利/虧損/保證金/訊號類型
  - 近期平倉紀錄表格新增 ROI% 和保證金欄位
  - 新增「完整交易紀錄（Broker History）」區塊，含開倉時間/平倉時間/數量/ROI
- **參數異動**：無
- **同步狀態**：✅ 已同步

### 2026-02-13 — 新增 UI_AGENTS.md 前端擴充指南
- **變更範圍**：`skill/UI_AGENTS.md`, `skill/README.md`, `AGENTS.md`, `AGENT.md`
- **變更內容**：
  - 建立 `skill/UI_AGENTS.md`：完整前端 Dashboard 擴充指南（面板結構、API 對照表、CSS 規範、新增面板 SOP、圖表規範、語言規範、檢查清單）
  - `skill/README.md` §1 索引表新增 UI_AGENTS.md
  - `AGENTS.md` §2 新增 UI_AGENTS.md 路徑、§6 新增前端修改讀取規則
  - `AGENT.md` On Start 新增前端任務讀取 UI_AGENTS.md 步驟
- **參數異動**：無
- **同步狀態**：✅ 已同步

### 2026-02-13 — Dashboard 修復（Codex 損壞修復）
- **變更範圍**：`monitor_server.py`
- **變更內容**：
  - 修復 LOG_DIR 路徑被截斷的問題（`\runs\2026-` 缺失）
  - 修復 `"\n"` 字串被拆成實際換行導致 SyntaxError
  - 修復註解區塊 unicode 亂碼
  - 修復日誌面板標題亂碼與清除按鈕亂碼
  - 修復近期平倉紀錄欄位名稱（`entry` → `entry_price`、`close` → `close_price`）
  - 全面確認繁體中文介面完整性
- **參數異動**：無
- **同步狀態**：✅ 已同步

### 2026-02-13 — 訓練數據生成模式（關閉強制補單）
- **變更範圍**：`trade_bot.py`, `openclaw_strategy.py`
- **變更內容**：
  - 關閉強制補單 `FORCE_OPEN_ENABLED = False`
  - 最少開單要求歸零 `MIN_TRADES_PER_15M = 0`
  - `Signal` 類新增 `forced: bool` 欄位
  - `sft_training_data.jsonl` 開倉記錄加入 `type: "open"` 與 `poi_type` 欄位
  - 平倉時自動寫入 `type: "close"` 記錄（含 `pnl`, `close_reason`）到 training file
- **參數異動**：
  - `FORCE_OPEN_ENABLED`: `True` → `False`
  - `MIN_TRADES_PER_15M`: `3` → `0`
- **同步狀態**：✅ 已同步 TRADING_LOGIC.md

### 2026-02-13 — 策略優化：降槓桿 / 降 TP / 追蹤止損 / 獎懲機制
- **變更範圍**：`openclaw_strategy.py`, `virtual_broker.py`, `trade_bot.py`, `skill/TRADING_LOGIC.md`
- **變更內容**：
  - 降低槓桿：`max_leverage` 125→50，`confidence_leverage_map` 全面下調，`leverage_adjustment` 2.0→1.0，`risk_adjustment` 1.5→1.0
  - 降低止盈比：`target_rr_ratio` 5.0→2.0，讓 TP 可達
  - 新增保證金安全護欄：`sl_dist_pct × leverage < 0.9`，防止 SL 爆倉
  - 新增 Trailing Stop：VirtualPosition 追蹤止損（浮盈 ≥ 1× risk 啟動，0.5% callback）
  - 新增獎懲機制：勝 +0.05 / 敗 -0.08 槓桿調整，symbol_stats 追蹤，連敗 ≥5 熔斷
  - trade_bot.py 傳 m1 high/low 給 on_tick_symbol，呼叫 optimizer.record_trade()
  - 刪除舊 optimizer_state.json（新 defaults 自動生效）
- **參數異動**：
  - `AdaptiveState.leverage_adjustment`: `2.0` → `1.0`
  - `AdaptiveState.risk_adjustment`: `1.5` → `1.0`
  - `ContractConfig.max_leverage`: `125` → `50`
  - `ContractConfig.target_rr_ratio`: `5.0` → `2.0`
  - `confidence_leverage_map`: `{0.9:125, 0.8:100, 0.7:75, 0.6:50, 0.5:20}` → `{0.9:50, 0.8:40, 0.7:30, 0.6:20, 0.5:10}`
  - `get_adjustments` lev_mult 上限: `3.0` → `1.5`
  - `generate_signal` adj_lev 上限: 無 → `1.5`
- **同步狀態**：✅ 已同步 TRADING_LOGIC.md

### 2026-02-15 — Small Account Scalping Mode（M15 EMA + RSI + 風控放寬）
- **變更範圍**：`trade_bot.py`, `status_check.py`, `codex_strategy_prompt.md`(新), `optimizer_state.json`, `virtual_broker.json`, `skill/TRADING_LOGIC.md`, `skill/README.md`
- **變更內容**：
  - **趨勢濾波器從 H4 EMA 200 切換至 M15 EMA 50**：反應更快，避免在所有幣種都低於 H4 EMA 時完全鎖死
  - **RSI 反趨勢例外**：RSI < 30（超賣）允許反趨勢做多、RSI > 70（超買）允許反趨勢做空
  - **小帳戶風控放寬**：Equity < $200 時，MAX_LOSS_PCT 從 5% 放寬至 10%，讓小倉位能通過安全檢查
  - **新增 `calc_rsi(candles, period)`**：Wilder's RSI 計算函數，使用 M15 K 線
  - **Codex 策略總結 Prompt**：`codex_strategy_prompt.md` 提供完整分析報告模板和執行指引
  - **本金 + 歷史全面重置**：balance $1000、清空 positions/history、重置 optimizer、歸檔舊數據至 `strategy_archives/`
- **參數異動**：
  - `EMA_PERIOD`: 200 → 50
  - `TREND_EMA_TIMEFRAME`: "4H" → "15m"（新增）
  - `TREND_EMA_REFRESH`: 120 → 30（renamed from H4_REFRESH_INTERVAL）
  - `RSI_PERIOD`: 新增 14
  - `RSI_OVERSOLD`: 新增 30
  - `RSI_OVERBOUGHT`: 新增 70
  - `SMALL_ACCOUNT_THRESHOLD`: 新增 200
- **同步狀態**：✅ 已同步 TRADING_LOGIC.md

### 2026-02-15 — SMC Sniper Overhaul（緊急風控重建）
- **變更範圍**：`trade_bot.py`, `virtual_broker.py`, `openclaw_strategy.py`, `data_cleaner.py`(新), `optimizer_state.json`, `skill/TRADING_LOGIC.md`, `skill/README.md`
- **變更內容**：
  - **Breakout Stop Orders**：Branch 2 改為 Pending Stop Order，不再 Market Entry。僅在價格突破 M5 信號 K 線 High/Low + buffer 時才觸發入場，價格不到不入場 = 零損失
  - **1:1 Golden Ratio**：TP 改為 1:1 R:R（`target_rr_ratio` 2.0→1.0）。Breakeven 從 1.0x 移至 0.5x 風險距離
  - **Dynamic Position Sizing**：`Qty = (Equity * 2%) / Distance`，取代固定 $100 保證金。若 SL 虧損 > 5% Equity 則拒絕交易
  - **H4 EMA 200 Trend Filter**：價格 > EMA 只做多，價格 < EMA 只做空，防止逆勢交易
  - **Daily Drawdown Circuit Breaker**：當日虧損 > 10% 本金 → 暫停所有新開倉直到重啟
  - **Auto-Reset**：Equity ≤ $10 → 自動回滿 $1000 + 重置 optimizer + 清除 DD halt
  - **Leverage Hard Cap**：BASE_LEVERAGE 50→20，MAX_LEVERAGE_CAP 20，openclaw max_leverage 50→20
  - **PendingOrder class**：virtual_broker.py 新增 PendingOrder 類，支援 stop-entry 訂單的建立、觸發、過期、持久化
  - **Data Cleaner**：新增 `data_cleaner.py`，清除虧損訓練數據、重標 -247% 災難交易為 "hold"
  - 全面重置 optimizer_state.json（leverage_adjustment、risk_adjustment、symbol_stats 全部歸零）
- **參數異動**：
  - `BASE_LEVERAGE`: 50 → 20
  - `MAX_LEVERAGE_CAP`: 新增 20（hard cap）
  - `MAX_RISK_PCT`: 新增 0.02（2%）
  - `MAX_LOSS_PCT`: 新增 0.05（5%）
  - `DAILY_DD_LIMIT`: 新增 0.10（10%）
  - `TP_RR_RATIO`: 新增 1.0
  - `STOP_BUFFER_PCT`: 新增 0.001
  - `PENDING_ORDER_EXPIRY`: 新增 30
  - `EMA_PERIOD`: 新增 200
  - `RESET_EQUITY_THRESHOLD_USD`: 0.0 → 10.0
  - `CONVICTION_MARGIN_USD`: 150 → 50
  - `CONVICTION_LEVERAGE_FLOOR`: 20 → 10
  - `ContractConfig.leverage`: 50 → 20
  - `ContractConfig.max_leverage`: 50 → 20
  - `ContractConfig.risk_per_trade_pct`: 0.20 → 0.02
  - `ContractConfig.max_risk_per_trade_pct`: 0.50 → 0.05
  - `ContractConfig.target_rr_ratio`: 2.0 → 1.0
  - Breakeven trigger: 1.0x → 0.5x risk distance
- **同步狀態**：✅ 已同步 TRADING_LOGIC.md

### 2026-02-13 — Contrarian Detection + Strategy Archive + Optimizer Reset
- **變更範圍**：`trade_bot.py`, `strategy_archiver.py`(新), `optimizer_state.json`, `AGENT.md`, `skill/TRADING_LOGIC.md`, `skill/README.md`
- **變更內容**：
  - 新增 `strategy_archiver.py`：策略歸檔工具，修改前自動保存策略快照+交易統計+異常偵測
  - `trade_bot.py` 新增 Contrarian Detection：偵測同幣種同方向連續虧損（≥3 筆, 累計 ROI < -150%），自動翻轉信號方向
  - 新增 `ContraryTracker` 類（純記憶體，重啟自動清除），`flip_signal()` 信號鏡像翻轉函數
  - 主迴圈整合：信號生成後、三路分支前執行 contrarian 檢查
  - `bot_state.json` 新增 `contrarian_flags` 欄位，training record 新增 `contrarian_flip` 欄位
  - 修正 `optimizer_state.json` 過期參數（leverage_adjustment 2.0→1.0, risk_adjustment 1.5→1.0）
  - `AGENT.md` On Start 新增第 4 步：修改策略前必須歸檔
  - `TRADING_LOGIC.md` 新增 §11 Contrarian Detection、§12 Strategy Archive Protocol
- **參數異動**：
  - 新增 `CONTRARIAN_LOOKBACK`: 5
  - 新增 `CONTRARIAN_MIN_LOSSES`: 3
  - 新增 `CONTRARIAN_LOSS_THRESHOLD`: -1.5
  - 新增 `CONTRARIAN_DECAY_CYCLES`: 100
  - `optimizer_state.json` `leverage_adjustment`: 2.0 → 1.0
  - `optimizer_state.json` `risk_adjustment`: 1.5 → 1.0
- **同步狀態**：✅ 已同步 TRADING_LOGIC.md

### 2026-02-13 — Water Testing（試水 / Probe）策略
- **變更範圍**：`virtual_broker.py`, `trade_bot.py`, `AGENT.md`, `skill/TRADING_LOGIC.md`, `skill/README.md`
- **變更內容**：
  - `VirtualPosition` 新增 `tag` 欄位（"normal" / "probe" / "conviction"），`open_position()` 與 `_load()` 同步支援
  - `trade_bot.py` 新增 Probe 常數（PROBE_CONFIDENCE_THRESHOLD=0.65, PROBE_MARGIN_USD=25, PROBE_LEVERAGE=10, PROBE_SL_PCT=0.005）與 Conviction 常數（CONVICTION_ROI_THRESHOLD=0.10, CONVICTION_MARGIN_USD=150, CONVICTION_LEVERAGE_FLOOR=20）
  - 主迴圈開單邏輯改為三路分支：Conviction 檢查 → 高信心直接開倉 → 低信心 Probe 開倉
  - 新增 helper functions：`get_probes_for_symbol`, `has_active_probes`, `can_open_probe_pair`, `open_probe_pair`, `check_conviction_trigger`
  - Training JSONL 新增 `type: "probe_open"` 與 `type: "conviction"` 紀錄，平倉紀錄新增 `tag` 欄位
  - `bot_state.json` positions export 新增 `tag` 欄位
  - `AGENT.md` On Start 與 Completion 加入 Water Testing 說明
  - `TRADING_LOGIC.md` 新增 §10 Water Testing 策略完整文件
- **參數異動**：新增 7 個常數（見上）
- **同步狀態**：✅ 已同步 TRADING_LOGIC.md

---

## 3. 更新 SOP（Agent 必遵守）

```
策略優化完成
  │
  ├─ 1. 更新 skill/TRADING_LOGIC.md 對應章節
  │     （參數表、Pipeline 步驟、開單邏輯、風控規則）
  │
  ├─ 2. 在 skill/README.md §2 新增一筆 Changelog
  │     （日期、範圍、內容、參數異動、同步狀態）
  │
  ├─ 3. 若影響 AGENTS.md 的架構/規則描述，同步更新
  │
  └─ 4. 驗證程式可正常運行（AST / 啟動 / API 回 200）
```

### 2026-02-18 - Real Bitget Data + Auto Model V2 + Close Logic Dataset
- files: `workspace/scripts/core/trade_bot.py`, `workspace/scripts/core/virtual_broker.py`, `workspace/scripts/core/models/automodel_v2.py`, `workspace/scripts/dashboard/monitor_server.py`
- changes:
  - Added model router with two models: `liquidity_smc_v1` and `wick_liquidity_exit_v2`.
  - Added mandatory long-wick entry gate (`MANDATORY_WICK_ENTRY`, `MANDATORY_WICK_RATIO`) for sweep candles.
  - Added side backtest feedback from recent broker history to support buy/sell decision bias.
  - Added liquidation heatmap refinement for TP/SL selection and close reason tags (`LIQ_TP`, `LIQ_SL`).
  - Added dedicated close-logic training dataset: `close_logic_training.jsonl` with threat score, MFE/MAE, max RR, model metadata, and close reason.
  - Added dashboard APIs: `/api/models`, `/api/close_logic_samples`, `/api/exit_reasons`, `/api/liquidation_heatmap`.
- verification:
  - Python AST check passed for updated Python files.
- docs updated:
  - `skill/TRADING_LOGIC.md`
  - `skill/UI_AGENTS.md`
  - `skill/README.md`

### 2026-02-18 - Profit Acceleration Quant Tuning (Market-Fit)
- files: `workspace/scripts/core/models/automodel_v2.py`, `workspace/scripts/core/trade_bot.py`, `workspace/scripts/core/virtual_broker.py`, `workspace/scripts/dashboard/monitor_server.py`
- updates:
  - Added `MODEL_MIN_MARKET_FIT` gating to V2 model and context-aware mandatory wick rule.
  - Added alpha leverage boost by model confidence (`ALPHA_LEVERAGE_*`).
  - Increased winner scaling speed (`PYRAMID_ROI_THRESHOLD=0.12`, `MAX_PYRAMID_LAYERS=4`, full-size add-on).
  - Recalibrated over-sensitive SMC exit behavior (higher panic/derisk thresholds, reduced minor signal weights).
  - Relaxed trailing/early-exit rules to let trend winners run longer.
  - Added `model_min_market_fit` to bot state and `/api/models` output.
- verification:
  - `py_compile` and AST checks all passed.

### 2026-02-18 - Python Monitoring Data Wiring
- files: `workspace/scripts/dashboard/monitor_server.py`
- updates:
  - Added `/api/python_monitors` to aggregate bot, optimizer, regime-lab, liquidity-lab, and major-event monitoring data.
  - Added freshness checks (`file_age_sec`) for key monitoring files to detect stale pipelines.
  - Added Overview UI block `#pythonMonitorSummary` and frontend hook `fetchPythonMonitors()`.
  - Integrated monitor refresh into `refreshAll()` and periodic intervals.
- verification:
  - `python -m py_compile workspace/scripts/dashboard/monitor_server.py`
  - API checks returned 200 for `/api/python_monitors`, `/api/snapshot`, `/api/history`.
- docs updated:
  - `skill/UI_AGENTS.md`
  - `skill/README.md`

### 2026-02-18 - Closed Position Migration Guard
- files: `workspace/scripts/core/virtual_broker.py`
- updates:
  - Added defensive migration in `_load()`: non-open rows under `positions` are moved to `history`.
  - `_save()` now persists only open positions.
  - `close_position()` now removes active rows by `id` to avoid stale object retention.
  - `has_position_for_symbol()` / `get_position_for_symbol()` now check open status only.
  - `get_account_summary()` open position count now excludes non-open rows.
- verification:
  - `python -m py_compile workspace/scripts/core/virtual_broker.py`
  - broker reload check confirms active open positions are cleanly separated.
- docs updated:
  - `skill/TRADING_LOGIC.md`
  - `skill/README.md`

### 2026-02-18 - Loose Entry + Strict Exit + tarbot_bot
- files:
  - `workspace/scripts/core/trade_bot.py`
  - `workspace/scripts/core/virtual_broker.py`
  - `workspace/scripts/core/tarbot_bot.py`
  - `workspace/scripts/tarbot_bot.py`
- updates:
  - Loosened entry gates (`LIQUIDITY_MIN_CONFIDENCE`, `MODEL_MIN_MARKET_FIT`, `MANDATORY_WICK_RATIO` defaults).
  - Tightened exit system (higher minor threat weights, lower panic/derisk thresholds, earlier impatient close, tighter trailing).
  - Added `tarbot_bot` launcher profile for direct start.
  - Added optional env blocklist for entry symbols: `DISABLE_ENTRY_SYMBOLS`.
- verification:
  - `py_compile` and AST checks passed.
  - Live run check confirms cycle progression and active entries.
- docs updated:
  - `skill/TRADING_LOGIC.md`
  - `skill/README.md`

### 2026-02-18 - Position Card Anti-Misread (XRP Monitor vs Open Position)
- files: `workspace/scripts/dashboard/monitor_server.py`
- updates:
  - Position panel changed to explicit open-only view (`目前持倉（僅開倉）`).
  - Added summary field `開倉幣種` to show true open symbols directly.
  - Added stricter open-position filtering in snapshot/render path:
    - require `status == open`
    - reject rows with close markers (`close_time`/`closed_at`/`closed`)
    - reject `size <= 0`
  - Added Liquidity Lab position-state badges:
    - `持倉中`
    - `監控中(無倉)`
  - Added monitor note to clarify lab cards are market monitoring, not open positions.
- verification:
  - `python -m py_compile workspace/scripts/dashboard/monitor_server.py`
  - `/api/snapshot` and `/api/history` both returned 200
  - snapshot open symbols check: no false XRP open row
- docs updated:
  - `skill/UI_AGENTS.md`
  - `skill/README.md`
