# Trading Logic Skill Reference

> **用途**：供後續迭代模型在修改策略、開單、風控邏輯時作為唯一參照物。
> **維護規則**：任何策略/交易/風控邏輯修改，必須同步更新本檔。

---

## 1. 整體架構與資料流

```
trade_bot.py  (主迴圈 / 調度器)
  │
  ├─ BitgetClient.get_candles()          → 取 M15/M5/M1 K 線
  │     └─ clean_candles()               → { ts, open, high, low, close, vol }
  │
  ├─ MarketData(m1, m5, m15)
  │     └─ generate_signal()             → 7 步 Pipeline（見 §3）
  │           ├─ detect_swing_points()    → SwingPoint[]
  │           ├─ detect_structure()       → Bias + BOS/CHoCH
  │           ├─ is_in_killzone()         → 交易時段判定
  │           ├─ detect_liquidity_sweep() → 流動性掃蕩
  │           ├─ find_poi_zones()         → POI (OB/FVG)
  │           ├─ calculate_contract_params() → 風控參數
  │           ├─ optimizer.get_adjustments() → 自適應槓桿/風險
  │           └─ Signal { action, confidence, leverage, sl, tp, … }
  │
  ├─ virtual_broker.open_position()      → 模擬開倉
  ├─ virtual_broker.on_tick_symbol()     → 更新 PnL / 觸發 SL·TP
  ├─ virtual_broker.close_position()     → 模擬平倉
  │
  └─ 狀態持久化
        ├─ bot_state.json
        ├─ virtual_broker.json
        ├─ paper_trades.jsonl
        ├─ sft_training_data.jsonl
        └─ major_events.jsonl
```

---

## 2. 核心常數與可調參數

### 2.1 資金與倉位控制 (`trade_bot.py`)

| 常數 | 值 | 說明 |
|------|----|------|
| `SESSION_PRINCIPAL_USD` | 1000.0 | Session 本金 |
| `FIXED_ORDER_COST_USD` | 100.0 | Legacy 保證金上限（動態計算覆蓋） |
| `BASE_LEVERAGE` | 20 | 預設槓桿倍數（was 50） |
| `MAX_LEVERAGE_CAP` | 20 | 硬上限，永不超過 |
| `MAX_RISK_PCT` | 0.02 | 每筆交易最大風險 2% |
| `MAX_LOSS_PCT` | 0.05 (0.10) | SL 虧損 > 5% Equity 拒絕（<$200 帳戶放寬至 10%） |
| `SMALL_ACCOUNT_THRESHOLD` | 200 | 小帳戶門檻 — 低於此放寬風控 |
| `DAILY_DD_LIMIT` | 0.10 | 日內回撤 > 10% 暫停交易 |
| `TP_RR_RATIO` | 1.0 | 1:1 風險報酬比 |
| `STOP_BUFFER_PCT` | 0.001 | Stop-entry 觸發價緩衝 0.1% |
| `PENDING_ORDER_EXPIRY` | 30 | 掛單 30 cycles (~5 min) 後過期 |
| `EMA_PERIOD` | 50 | M15 EMA 趨勢濾波器週期（was 200） |
| `TREND_EMA_TIMEFRAME` | "15m" | 趨勢 EMA 時間軸（was "4H"） |
| `TREND_EMA_REFRESH` | 30 | 趨勢 EMA 更新間隔 (~5 min) |
| `RSI_PERIOD` | 14 | RSI 週期 |
| `RSI_OVERSOLD` | 30 | RSI < 30 允許反趨勢做多 |
| `RSI_OVERBOUGHT` | 70 | RSI > 70 允許反趨勢做空 |
| `RESET_EQUITY_THRESHOLD_USD` | 10.0 | Equity ≤ $10 → 自動回滿 $1000 |
| `CYCLE_SLEEP_SECONDS` | 10 | 主迴圈休眠秒數 |
| `MAX_OPEN_PER_SYMBOL` | 3 | 單幣最大持倉數 |
| `MAX_OPEN_TOTAL` | 10 | 總最大持倉數 |

### 2.2 策略引擎參數 (`openclaw_strategy.py` — `EngineConfig`)

| 參數 | 值 | 說明 |
|------|----|------|
| `m15_swing_left` | 2 | M15 Swing 左回看 bar 數 |
| `m15_swing_right` | 2 | M15 Swing 右確認 bar 數 |
| `m1_swing_left` | 1 | M1 Swing 左回看 |
| `m1_swing_right` | 1 | M1 Swing 右確認 |
| `min_sweep_wick_ratio` | 0.3 | 流動性掃蕩最小影線比 |
| `ob_impulse_ratio` | 1.2 | Order Block 脈衝比門檻 |
| `fvg_min_gap_pct` | 0.0001 | FVG 最小缺口百分比 |
| `use_contract_mode` | True | 啟用合約模式 |
| `account_balance` | 10000.0 | 引擎內計算用餘額（會被覆寫為即時 equity） |

### 2.3 合約風控參數 (`openclaw_strategy.py` — `ContractConfig`)

| 參數 | 值 | 說明 |
|------|----|------|
| `leverage` | 20 | 預設槓桿（was 50） |
| `max_leverage` | 20 | 最大槓桿 hard cap（was 50） |
| `auto_leverage` | True | 依信心度動態調槓桿 |
| `risk_per_trade_pct` | 0.02 | 單筆風險佔比 2%（was 20%） |
| `max_risk_per_trade_pct` | 0.05 | 最大風險 5%（was 50%） |
| `min_rr_ratio` | 1.0 | 最低報酬風險比 1:1 |
| `target_rr_ratio` | 1.0 | 目標報酬風險比 1:1 Golden Ratio（was 2.0） |
| `sl_buffer_pct` | 0.0005 | 止損結構級位緩衝（0.05%） |
| `max_sl_pct` | 0.02 | 止損最大距離（2%） |
| `confidence_leverage_map` | {0.9:50, 0.8:40, 0.7:30, 0.6:20, 0.5:10} | 信心度→槓桿對照 |
| Margin safety guard | `sl_dist_pct * lev < 0.9` | 確保 SL 損失不超過 90% 保證金 |

---

## 3. Signal Pipeline — 7 步訊號生成

> 檔案：`openclaw_strategy.py` → `generate_signal(market_data, engine_config)`

### Step 1：M15 Bias 偵測（confidence +0.3 / +0.1）

```
detect_swing_points(m15, left=2, right=2)
detect_structure(m15, swing_highs, swing_lows)
  ├─ HH + HL → BULLISH  (+0.3)
  ├─ LH + LL → BEARISH  (+0.3)
  └─ NEUTRAL  → 看最近 5 根動量 → 強制偏向 (+0.1)
```

- **BOS (Break of Structure)**：收盤突破前一個 Swing High/Low，標記 protected level。
- **CHoCH (Change of Character)**：收盤突破 protected level，方向翻轉。

### Step 2：Killzone 判定（confidence +0.1）

```
is_in_killzone(timestamp)
  └─ 目前模式：全天交易（Data Washing Mode），永遠回傳 True
  └─ 預設時段：Asia 20:00-23:00 / London 02:00-05:00 / NY 07:00-10:00 (UTC)
```

### Step 3：流動性掃蕩驗證（confidence +0.2 if found）

```
detect_liquidity_sweep(m15[-20:], levels, min_wick=0.5)
  ├─ High Sweep：影線穿過等級但收盤在下方 → wick/range ≥ 0.5
  ├─ Low Sweep：影線穿過等級但收盤在上方
  └─ 有效掃蕩須與 Bias 方向對齊：
       Bullish → 需 below sweep（掃底）
       Bearish → 需 above sweep（掃頂）
```

### Step 4：M1 CHoCH 對齊（目前跳過）

```
check_m1_choch_alignment(m1, bias, left=2, right=1)
  └─ 目前停用以增加交易頻率
```

### Step 5：M5 POI 偵測（confidence +0.2）

```
find_poi_zones(m5, bias, lookback=50)
  ├─ OB + FVG 重疊 → strength 0.9（最強）
  ├─ Inverted FVG  → strength 0.7
  ├─ OB 單獨       → strength 0.6
  ├─ FVG 單獨      → strength 0.5
  └─ 無 POI → 回傳 "hold"（不開單）
```

#### Order Block 偵測邏輯

```
detect_order_blocks(candles, min_impulse=1.5, lookback=50)
  Bullish OB：紅K → 綠K，綠K body ≥ 紅K body × 1.5
  Bearish OB：綠K → 紅K，紅K body ≥ 綠K body × 1.5
  Mitigated：價格收盤穿過 OB 區域 → 失效
```

#### FVG 偵測邏輯

```
detect_fvg(candles, min_gap=0.0003, lookback=50)
  Bullish FVG：c1.high < c3.low（缺口 = c3.low - c1.high）
  Bearish FVG：c1.low > c3.high（缺口 = c1.low - c3.high）
  Normalized gap ≥ 0.03% of mid-price
  filled=True  → 價格回填缺口
  inverted=True → 價格收盤穿越缺口（反轉信號）
```

### Step 6：Filter Bonus（confidence +0.1）

```
目前為 placeholder，固定加 0.1 bonus
預留接口：CVD / Volume Profile / ADX
```

### Step 7：風控計算 & 最終訊號

```
optimizer.get_adjustments()
  ├─ circuit_breaker → 連敗超限 → "hold"
  ├─ leverage_multiplier（預設 1.0，獎懲動態調整，上限 1.5）
  └─ risk_multiplier（預設 1.0，POI 勝率高 +1.2，上限 1.5）

calculate_contract_params(action, entry, balance, confidence, config, ...)
  ├─ Step A：止損位（優先：liquidity sweep → OB boundary → protected level）
  │    BUY：取 entry 下方最近的候選位 × (1 - buffer)
  │    SELL：取 entry 上方最近的候選位 × (1 + buffer)
  │    預設：entry × 0.99 (BUY) / entry × 1.01 (SELL)
  │    驗證：距離不超過 max_sl_pct (2%)，不低於 0.05%
  │
  ├─ Step B：動態槓桿（confidence → confidence_leverage_map 查表）
  │    + 保證金安全護欄：max_safe_lev = 0.9 / sl_dist_pct
  │    lev = min(lev, max_safe_lev) → 確保 SL 損失 < 90% 保證金
  │
  ├─ Step C：倉位大小
  │    risk_usd = balance × risk_pct（confidence > 0.8 用 50%，否則 20%）
  │    position_size_usd = risk_usd / distance_pct
  │    上限 = balance × leverage
  │    margin = position_size_usd / leverage
  │    size_coins = position_size_usd / entry_price
  │
  ├─ Step D：止盈位
  │    tp = entry ± (entry - sl) × target_rr_ratio (1:2)
  │
  └─ Step E：強平價格
       BUY:  liq = entry × (1 - 1/leverage + 0.004)
       SELL: liq = entry × (1 + 1/leverage - 0.004)
       0.004 = 維持保證金率

→ 最終 Signal { action, confidence, leverage, sl, tp, entry_price, poi_type, bias, forced, pipeline_logs }
```

---

## 4. 開單執行邏輯 (`trade_bot.py`)

### 4.1 正常開單流程

```
FOR EACH symbol IN [BTCUSDT, ETHUSDT, SOLUSDT, SUIUSDT, XRPUSDT]:
  1. 取 M15/M5/M1 K 線（各 200 根）
  2. 取當前價 = M15[-1].close
  3. broker.on_tick_symbol(symbol, price)  → 更新 PnL、觸發 SL/TP
  4. signal = generate_signal(market_data, engine_config)
  5. IF signal.action ∈ {buy, sell} AND can_open_more(symbol):
       broker.open_position(symbol, side, price, 100 USDT, leverage, sl, tp)
```

### 4.2 Fallback 強制補單（目前已關閉）

> **目前狀態**：`FORCE_OPEN_ENABLED = False`，訓練模式下不會觸發。

```
IF 正常信號為 hold 或不可開倉 AND FORCE_OPEN_ENABLED AND need_more > 0:
  side = choose_force_side(signal.bias, m15_data)
    ├─ 有 bias → 跟隨 bias
    └─ 無 bias → m15[-1].close ≥ m15[-5].close ? buy : sell

  SL/TP 固定護欄：
    BUY:  sl = price × 0.992,  tp = price × 1.012
    SELL: sl = price × 1.008,  tp = price × 0.988

  leverage = FORCE_LEVERAGE (30x)
  標記 forced=True
```

### 4.3 開倉後持倉管理

```
broker.open_position(symbol, side, price, cost_usd, leverage, sl, tp):
  size = (cost_usd × leverage) / price
  balance -= cost_usd（保證金鎖定）
  建立 VirtualPosition → 加入 positions[]
  持久化 → virtual_broker.json

broker.on_tick_symbol(symbol, current_price):
  FOR EACH pos OF symbol:
    pos.update_pnl(current_price)
      BUY:  pnl = (current_price - entry_price) × size
      SELL: pnl = (entry_price - current_price) × size
    trigger = pos.check_trigger(high, low)
      BUY:  SL if low ≤ sl,  TP if high ≥ tp
      SELL: SL if high ≥ sl, TP if low ≤ tp
    IF triggered:
      broker.close_position(pos, trigger_price, reason)
        margin = (size × entry_price) / leverage
        balance += (margin + pnl)
        移入 history[]
```

### 4.4 15 分鐘交易頻率控制

```
trade_open_times = deque()     # 紀錄每筆開倉時間戳

每個 cycle：
  prune_trade_times()          # 移除 > 900 秒前的紀錄
  need_more = max(0, 3 - len(trade_open_times))

  IF 正常開倉成功:
    trade_open_times.append(time.time())
    need_more = recalculate

  IF need_more > 0:
    對後續 symbol 啟用 fallback 強制補單
```

---

## 5. Equity、PnL 計算與本金重置

### 5.1 帳戶彙整

```
get_account_summary():
  used_margin    = Σ((size × entry_price) / leverage)   # 所有持倉鎖定保證金
  unrealized_pnl = Σ(pos.pnl)                           # 所有持倉浮動損益
  equity         = balance + used_margin + unrealized_pnl
  available      = self.balance                          # 可用餘額

net_profit_usd = equity - SESSION_PRINCIPAL_USD
roi_pct        = (net_profit_usd / SESSION_PRINCIPAL_USD) × 100
```

### 5.2 本金重置

```
IF equity <= RESET_EQUITY_THRESHOLD_USD (0.0):
  1. 快照當前持倉與餘額
  2. 清空所有持倉
  3. balance = SESSION_PRINCIPAL_USD (1000)
  4. 寫入 major_events.jsonl
  5. 清空 trade_open_times
  6. 繼續交易
```

---

## 6. 自適應優化器 (`AdaptiveOptimizer`) + 獎懲機制

### 6.1 record_trade — 獎懲調整

```
record_trade(trade_result):
  更新 total_trades, consecutive_wins/losses
  更新 symbol_stats[symbol] (wins/losses/total_pnl)
  更新 POI 勝負統計

  獎勵（勝）：
    leverage_adjustment += 0.05（上限 1.5）
    risk_adjustment += 0.05（上限 1.5）
    連勝 ≥ 3 → leverage_adjustment += 0.1（額外加碼）

  懲罰（敗）：
    leverage_adjustment -= 0.08（下限 0.3）
    risk_adjustment -= 0.1（下限 0.5）
    連敗 ≥ 3 → leverage_adjustment -= 0.15
    連敗 ≥ 5 → circuit_breaker 啟動（暫停 5 分鐘）
```

### 6.2 get_adjustments — 信號調整

```
get_adjustments(signal_context) → { leverage_multiplier, risk_multiplier, should_trade }:
  ├─ leverage_multiplier：
  │    預設 1.0（初始值）
  │    連敗 ≥ 10 → × 0.8（降槓桿）
  │    連勝 ≥ 2  → × 1.1（升槓桿，上限 1.5）
  │    Symbol 勝率 < 30%（≥10 筆）→ × 0.5（懲罰虧損幣種）
  │    最終上限 1.5
  │
  ├─ risk_multiplier：
  │    預設 1.0
  │    POI 類型勝率 > 50% → × 1.2
  │    最終上限 1.5
  │
  └─ should_trade：
       circuit_breaker 觸發 → False（5 分鐘後自動解除）

generate_signal 中 adj_lev 上限 = 1.5（防止槓桿失控）
```

### 6.3 Trailing Stop（虛擬持倉）

```
VirtualPosition 新增欄位：
  peak_price         — 開倉後最有利價格
  trailing_active    — 是否啟動追蹤止損
  trailing_callback_pct = 0.005（0.5% 回撤）

on_tick_symbol() 邏輯：
  1. 更新 peak_price（買單取最高，賣單取最低）
  2. 計算 risk_dist = |entry - original_sl|
  3. 啟動條件：浮盈 ≥ 1× risk_dist → 移動 SL 到入場價（保本）
  4. 追蹤邏輯：
     買單：new_sl = peak_price × (1 - 0.005)
     賣單：new_sl = peak_price × (1 + 0.005)
     SL 只往有利方向移動，不回退
  5. 觸發平倉時標記 reason = "TRAIL"

trade_bot.py 傳入 m1_high/m1_low 提高觸發精度
```

---

## 7. 狀態持久化一覽

| 檔案 | 格式 | 寫入時機 | 內容 |
|------|------|----------|------|
| `bot_state.json` | JSON | 每個 cycle 結尾 | 完整狀態快照：equity, positions, signal, watchlist |
| `virtual_broker.json` | JSON | 每次開/平倉 | balance, positions[], history[] |
| `paper_trades.jsonl` | JSONL | 每次開倉 | time, symbol, action, price, forced, reason |
| `sft_training_data.jsonl` | JSONL | 開倉（`type:"open"`）+ 平倉（`type:"close"`） | 開倉：訊號+執行+市場上下文+poi_type；平倉：pnl+close_reason |
| `snapshot_history.jsonl` | JSONL | 每個 cycle | 供前端歷史查詢 |
| `optimizer_state.json` | JSON | 每個 cycle 結尾 | 優化器累計統計 |
| `major_events.jsonl` | JSONL | 本金重置時 | 重大事件紀錄 |

---

## 8. 前端 Dashboard API 一覽

| 方法 | 路徑 | 說明 |
|------|------|------|
| GET | `/api/snapshot` | 即時快照（account/positions/strategy/session） |
| GET | `/api/history?limit=N` | Snapshot 歷史（供 Equity 曲線） |
| GET | `/api/candles?symbol=X&granularity=15m&limit=80` | K 線資料 |
| GET | `/api/training_stats` | 訓練數據統計（win rate/PnL/close reasons） |
| GET | `/api/paper_trades?limit=N` | Paper trades 紀錄 |
| POST | `/api/open_position` | 開倉（sim/real） |

Dashboard 面板（可擴充）：Overview / Positions / Training / History / Trade / Logs

擴充新面板步驟：
1. HTML 加 `<section id="xxx" class="panel">` + `<button class="tab" data-tab="xxx">`
2. JS 加 `fetchXxx()` 函數
3. 若需新資料，在 Python 加 API handler + 對應 `get_xxx()` 函數

---

## 10. Water Testing（試水 / Probe）策略

### 10.1 概念

當信號存在但信心度不足時，同時開多空兩個小倉位（probe）試探市場方向。當一邊明顯勝出後，關閉虧損方並以較大資金開「conviction」倉位跟進贏家。

### 10.2 三路執行分支

```
Signal arrives from generate_signal()
  │
  ├─ confidence >= 0.65 → DIRECT ENTRY（正常開倉，tag="normal"）
  │
  ├─ confidence < 0.65 AND 無現有 probes → PROBE ENTRY
  │     同時開 LONG + SHORT，小保證金（25 USDT 各一），低槓桿（10x）
  │     緊 SL（0.5%），無 TP（觀察方向）
  │
  └─ 已有 probes → 檢查 CONVICTION TRIGGER
        若勝出 probe ROI >= 10%（保證金的 10%）：
          關閉虧損方（reason="PROBE_LOSS"）→ 開 conviction 倉（150 USDT, 20x+）
```

### 10.3 參數一覽（`trade_bot.py`）

| 常數 | 值 | 說明 |
|------|----|------|
| `PROBE_CONFIDENCE_THRESHOLD` | 0.65 | 低於此值觸發 probe |
| `PROBE_MARGIN_USD` | 25.0 | 每個 probe 保證金（兩個共 50） |
| `PROBE_LEVERAGE` | 10 | Probe 槓桿（保守） |
| `PROBE_SL_PCT` | 0.005 | Probe 止損距離 0.5% |
| `CONVICTION_ROI_THRESHOLD` | 0.10 | Probe ROI 達 10% 觸發 conviction |
| `CONVICTION_MARGIN_USD` | 150.0 | Conviction 倉位保證金 |
| `CONVICTION_LEVERAGE_FLOOR` | 20 | Conviction 最低槓桿 |

### 10.4 風險概況（每對 Probe）

- 保證金：25 × 2 = 50 USDT
- 單方最大虧損（0.5% SL × 10x）：25 × 10 × 0.005 = **1.25 USDT**
- 雙方同時觸 SL 最大虧損：**2.50 USDT**（本金 1000 的 0.25%）
- Conviction 觸發條件：保證金 ROI 10% = 價格移動約 1%

### 10.5 Position Tag 機制

`VirtualPosition.tag` 欄位值：
- `"normal"` — 正常信號開倉（預設）
- `"probe"` — 試水倉
- `"conviction"` — conviction 跟進倉

所有倉位匯出（`bot_state.json`）與平倉紀錄（`sft_training_data.jsonl`）均包含 `tag` 欄位。

### 10.6 邊界情況

| 情境 | 處理 |
|------|------|
| 兩個 probe 都觸 SL | 無 conviction 開倉，系統回歸 IDLE，下一信號可重新開 probe |
| 一個 probe 觸 SL，存活方達到 threshold | conviction 開倉（無 loser 需關閉） |
| 餘額不足 50 USDT | 跳過 probe 開倉 |
| Conviction 方向與信號不一致 | 使用保守 SL/TP（1% / 2%） |

### 10.7 Helper Functions（`trade_bot.py`）

| 函數 | 用途 |
|------|------|
| `get_probes_for_symbol(broker, symbol)` | 取得指定幣種的 probe 倉位 |
| `has_active_probes(broker, symbol)` | 檢查是否有活躍 probe |
| `can_open_probe_pair(broker, symbol)` | 檢查是否有空間開 2 個 probe |
| `open_probe_pair(broker, symbol, price)` | 同時開多空 probe |
| `check_conviction_trigger(broker, symbol)` | 檢查 probe 勝負，回傳 (winner, loser) |

---

## 9. 修改策略時的 Checklist

修改任何交易邏輯前，依序確認：

1. **辨識影響範圍**：修改屬於 Pipeline 哪一步？是否連動其他步驟？
2. **參數變更**：是否需要同步修改 `EngineConfig` / `ContractConfig` / `trade_bot.py` 常數？
3. **Fallback 一致性**：正常單與強制補單的邏輯是否同步？
4. **持久化相容性**：是否改變了 JSONL/JSON 的欄位結構？若是，須同步更新 `AGENTS.md §4`。
5. **風控護欄**：止損/止盈/槓桿上限是否仍在安全範圍？
6. **測試驗證**：
   - Python AST 無錯
   - `monitor_server.py` 可啟動
   - `/api/snapshot` 與 `/api/history` 回 200
   - `trade_bot.py` 可進入主迴圈並正常開單
7. **文件同步**：更新本檔 (`TRADING_LOGIC.md`) 對應章節 + `AGENTS.md`。
8. **策略歸檔**：修改前必須先執行 `create_strategy_archive()`（見 §12）。

---

## 11. Contrarian Detection（反向偵測）

### 11.1 概念

當同一幣種同一方向連續虧損時，自動翻轉信號方向。例如 SOLUSDT 連續 3 筆 SELL 虧損 → 下次 SELL 信號自動翻為 BUY。

### 11.2 參數（`trade_bot.py`）

| 常數 | 值 | 說明 |
|------|----|------|
| `CONTRARIAN_LOOKBACK` | 5 | 每幣種檢查最近 N 筆交易 |
| `CONTRARIAN_MIN_LOSSES` | 3 | 同方向至少 3 筆連續虧損才觸發 |
| `CONTRARIAN_LOSS_THRESHOLD` | -1.5 | 累計 ROI < -150% 觸發翻轉 |
| `CONTRARIAN_DECAY_CYCLES` | 100 | ~16 分鐘（100 × 10 秒）後旗標自動過期 |

### 11.3 偵測邏輯（`ContraryTracker`）

```
check_and_flag(broker_history, symbol, direction, cycle):
  1. 已有未過期旗標 → 直接返回 True（翻轉）
  2. 取最近 LOOKBACK 筆該幣種交易
  3. 篩選同方向，取最後 MIN_LOSSES 筆
  4. 全部虧損 + 累計 ROI < LOSS_THRESHOLD → 建立旗標
  5. 否則 → False（不翻轉）
```

### 11.4 信號翻轉（`flip_signal()`）

```
flip_signal(action, price, sl, tp):
  buy → sell, sell → buy
  SL/TP 以 entry 為中心鏡像翻轉：
    sl_dist = |price - sl|
    tp_dist = |price - tp|
    新方向的 SL/TP = price ± dist
```

### 11.5 主迴圈整合點

```
signal = generate_signal(md, engine_config)
        ↓
★ contrarian.check_and_flag(broker.history, symbol, signal.action, cycle_count)
  → If True: flip_signal() 翻轉 action/sl/tp
  → 標記 contrarian_flipped = True
        ↓
三路分支（conviction / direct / probe）
```

### 11.6 重置條件

- **成功重置**：翻轉後方向獲利 → `on_success()` 清除原方向旗標
- **時間過期**：超過 DECAY_CYCLES → 旗標自動失效
- **重啟清除**：ContraryTracker 為純記憶體物件，重啟自動清空

### 11.7 影響範圍

- **Branch 2（高信心直接開倉）**：受翻轉影響
- **Branch 1（Conviction）**：不受影響（方向由 probe 勝方決定）
- **Branch 3（Probe）**：不受影響（同時開多空）

### 11.8 狀態輸出

- `bot_state.json` 新增 `contrarian_flags` 欄位
- `sft_training_data.jsonl` 開倉紀錄新增 `contrarian_flip` 欄位

---

## 12. Strategy Archive Protocol（策略歸檔協議）

### 12.1 目的

每次修改策略前強制保存當前狀態，確保可回溯、可比較、可迭代。

### 12.2 歸檔位置

```
workspace/strategy_archives/{YYYYMMDDTHHMMSS}/
  ├── openclaw_strategy.py     # 策略引擎快照
  ├── trade_bot.py             # 交易機器人快照
  ├── virtual_broker.py        # 虛擬經紀商快照
  ├── manifest.json            # 歸檔原因、時間、修改檔案清單
  ├── parameters_snapshot.json # trade_bot 常數 + optimizer_state
  └── trade_summary.json       # 勝/負/PnL 統計 + 異常偵測
```

### 12.3 呼叫方式

```python
from workspace.scripts.strategy_archiver import create_strategy_archive

create_strategy_archive(
    reason="Pre-contrarian baseline",
    modified_files=["trade_bot.py", "optimizer_state.json"],
    extra_notes="Optional context",
)
```

### 12.4 異常偵測（`trade_summary.json`）

- 同幣種同方向連續虧損 ≥ 3 筆
- 槓桿超過 max_leverage (50)
- ROI 低於 -100%

### 12.5 強制規則

- **AGENT.md On Start 第 4 步**：修改策略前必須執行歸檔
- 歸檔失敗不應阻擋修改，但須記錄原因

---

## 13. SMC Sniper 風控模組（2026-02-15）

### 13.1 Breakout Stop Orders

```
generate_signal() → 產生信號
  ├─ 計算 trigger_price = M5 signal candle High + 0.1% (buy)
  │                     = M5 signal candle Low - 0.1% (sell)
  ├─ 建立 PendingOrder（而非立即開倉）
  ├─ 每個 tick 檢查：high >= trigger → 觸發入場
  └─ 30 cycles (~5 min) 未觸發 → 自動取消 = 零損失
```

### 13.2 Dynamic Position Sizing (Anti-Rekt)

```
calc_position_size(equity, entry, sl):
  risk_usd = equity × 0.02 (2%)
  size_coins = risk_usd / |entry - sl|
  margin = size_coins × entry / leverage
  安全檢查：
    1. margin ≤ equity × 25%
    2. potential_loss ≤ equity × 5% → 否則拒絕
       （小帳戶 < $200 放寬至 10%）
    3. margin ≥ $5
```

### 13.3 M15 EMA 50 Trend Filter + RSI Exception

```
apply_trend_filter(action, price, trend_ema, rsi):
  price > M15 EMA 50 → 只允許 BUY
  price < M15 EMA 50 → 只允許 SELL

  RSI 例外：
    RSI < 30 (超賣) → 允許反趨勢 BUY（即使 price < EMA）
    RSI > 70 (超買) → 允許反趨勢 SELL（即使 price > EMA）

  EMA 每 30 cycles (~5 min) 刷新一次（TREND_EMA_TIMEFRAME="15m"）
  RSI 每 cycle 用 M15 K 線即時計算
```

### 13.4 Daily Drawdown Circuit Breaker

```
check_daily_drawdown(history, session_start, equity, principal):
  today_pnl = Σ(session 內平倉 PnL)
  drawdown% = |today_pnl| / principal
  drawdown% ≥ 10% → daily_dd_halted = True → 所有新開倉暫停
  重啟或 auto-reset 後解除
```

### 13.5 1:1 Golden Ratio + Breakeven

```
TP = entry ± |entry - SL| × 1.0 (1:1 R:R)
Breakeven: 當價格達到 0.5× risk distance → 移動 SL 到 entry
Trailing: 1.0× risk distance 後啟動 trailing (0.5% callback)
```

### 13.6 Auto-Reset

```
IF equity ≤ $10:
  1. 清空持倉
  2. balance = $1000
  3. 重置 optimizer (lev=1.0, risk=1.0)
  4. 解除 daily DD halt
  5. 繼續訓練
```

### 13.7 如何防止 -247% 災難

| 防護層 | 機制 | 效果 |
|--------|------|------|
| 1. Trend Filter | H4 EMA 200 | 不再逆勢做空強勢幣 |
| 2. Dynamic Sizing | 2% equity risk | 單筆最大虧損 $20（而非 $100+） |
| 3. Leverage Cap | 20x hard cap | 不會出現 125x 爆倉 |
| 4. Stop Orders | 價格確認才入場 | 假信號不入場 = 零損失 |
| 5. Daily DD | 10% halt | 單日虧損 $100 就停止 |
| 6. Breakeven | 0.5x 移 SL | 快速鎖定保本 |
| 7. Auto-Reset | $10 → $1000 | 永不歸零，持續訓練 |

## 14. Auto Model V2 + Close Logic Dataset (2026-02-18)

### 14.1 Model Routing
- Active model is controlled by `BOT_MODEL_ACTIVE`.
- Supported models:
  - `liquidity_smc_v1` (legacy structure + sweep direction)
  - `wick_liquidity_exit_v2` (new mandatory wick + side-score model)

### 14.2 Mandatory Long-Wick Entry
- Config:
  - `MANDATORY_WICK_ENTRY` (default true)
  - `MANDATORY_WICK_RATIO` (default 1.5)
- If active sweep wick ratio >= threshold, entry is forced (`WICK_MANDATORY`) even under lower confidence.

### 14.3 Side Decision with Backtest Feedback
- The V2 model combines:
  - trend + sweep direction + suggested side
  - pool type (`MAJOR_POOL` bonus)
  - wick/volume contribution
  - recent broker side stats (`win_rate`, `expectancy`) per symbol
- Output: `buy_score` / `sell_score`, model confidence, and entry reason.

### 14.4 Liquidation Heatmap for Smart TP/SL
- Uses `liquidation_zones` from liquidity map.
- Entry side gets:
  - nearest profit-side liquidation target (`liq_tp_price`) for TP refinement
  - nearest risk-side liquidation level (`liq_sl_price`) for SL refinement
- Close layer adds reasons:
  - `LIQ_TP`
  - `LIQ_SL`

### 14.5 Close Logic Training Data
- Added dedicated dataset file:
  - `logs/close_logic_training.jsonl`
- Each snapshot stores:
  - `threat_score`, `smc_signals`, `mfe`, `mae`, `max_rr`, `time_phase`
  - `model_name`, `model_confidence`, `entry_reason`, `entry_rr`
  - `sweep_tf`, `sweep_conf`, `wick_ratio`
  - `liq_tp_price`, `liq_sl_price`, `liq_zone_distance_pct`
  - `close_reason`, `is_close_event`

### 14.6 Bot State Export Additions
- `active_model`, `supported_models`
- `market_data_source`
- `mandatory_wick_entry`, `mandatory_wick_ratio`
- `opened_this_cycle`, `trades_last_15m`, `target_trades_per_15m`

## 15. Profit Acceleration Quant Tuning (2026-02-18)

### 15.1 Market-Fit Gate (Model V2)
- Added `MODEL_MIN_MARKET_FIT` (default `0.90`) for V2 entries.
- Mandatory wick trigger now requires context quality (trend/sweep/confidence + fit score), not wick-only.

### 15.2 Confidence-Based Leverage Boost
- Added `apply_alpha_leverage_boost()` in `trade_bot.py`.
- Parameters:
  - `ALPHA_LEVERAGE_CONF_FLOOR` (default `0.70`)
  - `ALPHA_LEVERAGE_BOOST_MAX` (default `1.35`)
- High-confidence entries receive boosted leverage within symbol hard caps.

### 15.3 Winner Expansion (Pyramiding)
- Updated to faster scaling on strong winners:
  - `MAX_PYRAMID_LAYERS = 4`
  - `PYRAMID_ROI_THRESHOLD = 0.12`
  - `PYRAMID_SIZE_RATIO = 1.00`

### 15.4 Exit Engine De-Sensitization
- Reduced false-positive exit pressure by lowering minor signal weights:
  - `EQ_LEVEL_MAGNET`, `COUNTER_OB`, `FVG_FILLED`
- Raised global danger thresholds:
  - `THREAT_PANIC_CLOSE = 70`
  - `THREAT_DERISK = 45`
- Time-decay exit phases revised to avoid cutting winners too early.

### 15.5 Let Winners Run
- `IMPATIENT` exit now requires both longer hold and higher ROI:
  - `IMPATIENT_MIN_HOLD_MIN = 60`
  - `IMPATIENT_MIN_ROI = 0.20`
- Trailing / partial-close logic loosened to reduce premature exits in trend runs.

## 16. Closed Position Migration Guard (2026-02-18)

### 16.1 Goal
- Prevent stale/closed rows from staying in active `positions` and blocking new entries.

### 16.2 Virtual Broker Changes
- In `VirtualBroker._load()`:
  - Rows under `positions` with `status != open` are auto-migrated to `history`.
  - Active in-memory list keeps only `status == open`.
- In `VirtualBroker._save()`:
  - Persisted `positions` now writes only open rows.
- In `close_position()`:
  - Active position removal is enforced by `id` filter (not object reference only).
- In `has_position_for_symbol()` and `get_position_for_symbol()`:
  - Only open positions are considered.
- In `get_account_summary()`:
  - `positions_count` now reflects open positions only.

### 16.3 Expected Behavior
- After a close event, old positions are shifted to history and no longer block the same symbol from re-entry.
- Restarting bot will not resurrect stale closed rows as active positions.

## 17. Loose Entry + Strict Exit Profile (2026-02-18)

### 17.1 Entry Loosened
- `LIQUIDITY_MIN_CONFIDENCE` lowered to `0.18` (from 0.30).
- `MODEL_MIN_MARKET_FIT` default lowered to `0.55` (from 0.90).
- `MANDATORY_WICK_RATIO` default lowered to `1.1` (from 1.5).
- Added new launcher:
  - `workspace/scripts/core/tarbot_bot.py`
  - `workspace/scripts/tarbot_bot.py`

### 17.2 Exit Tightened
- Increased minor threat weights:
  - `EQ_LEVEL_MAGNET: 18`
  - `COUNTER_OB: 22`
  - `FVG_FILLED: 14`
- Lowered threat action thresholds:
  - `THREAT_PANIC_CLOSE: 58`
  - `THREAT_DERISK: 34`
- Made impatient close stricter/faster trigger:
  - `IMPATIENT_MIN_HOLD_MIN: 25`
  - `IMPATIENT_MIN_ROI: 0.05`
- Time-decay thresholds moved earlier for risk-off behavior.
- Trailing logic tightened:
  - SCALP callback tightened to `0.04/0.03/0.02` by ROI ladder.
  - TREND starts trailing earlier and partial close threshold reduced.

### 17.3 Optional Entry Blocklist
- Added env-driven symbol blocklist in `trade_bot.py`:
  - `DISABLE_ENTRY_SYMBOLS=SYMBOL1,SYMBOL2`
- Behavior:
  - Symbols remain in watchlist scan and risk management.
  - New entries are skipped for blocked symbols.
  - `bot_state.json` exports `disable_entry_symbols` for dashboard visibility.
