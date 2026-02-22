# OPENCLAW Profitable Strategy Snapshot
**Date**: 2026-02-15
**Session**: 2026-02-12T15-43-57Z-train01

---

## Session Performance

| Metric | Value |
|--------|-------|
| Total Trades | 254 |
| Net Profit | +$860.33 |
| Win Rate | 91.5% |
| Profit Factor | 37.22 |
| Starting Capital | $1,000 |
| Peak Equity | ~$1,860 |
| Best Symbol | XRP (+$604, 160 trades) |
| Conviction Win Rate | 100% |

---

## Core Execution Parameters

```python
# Capital & Position Management
SESSION_PRINCIPAL_USD = 1000.0
FIXED_ORDER_COST_USD = 100.0        # Legacy absolute cap
MAX_OPEN_PER_SYMBOL = 1             # Strictly ONE position per symbol
MAX_OPEN_TOTAL = 10

# Risk Management
MAX_RISK_PCT = 0.02                 # 2% max risk per trade
MAX_LOSS_PCT = 0.20                 # 20% max equity loss per trade
MAX_LEVERAGE_CAP = 75               # Global hard cap

# Smart Dynamic Leverage
TARGET_ROI_AT_SL = 0.80             # Aim for -80% ROI when SL hits
SMART_LEV_MIN = 5
SMART_LEV_CAPS = {
    "BTCUSDT": 75,
    "ETHUSDT": 75,
    "SOLUSDT": 25,
    "SUIUSDT": 25,
    "XRPUSDT": 25,
}

# Market Execution
MARKET_EXEC_MIN_CONF = 0.65         # Confidence >= 65% -> immediate market order

# Daily Circuit Breaker
DAILY_DD_LIMIT = 0.10               # 10% daily drawdown -> halt

# Risk-Reward & TP/SL
TP_RR_RATIO = 1.0                   # 1:1 risk-reward (Golden Ratio)
BREAKEVEN_TRIGGER_RATIO = 0.5       # Move SL to entry at 0.5x distance
STOP_BUFFER_PCT = 0.001             # 0.1% buffer
```

---

## Trend Filter Configuration

```python
EMA_PERIOD = 50                     # M15 EMA for trend filter
TREND_EMA_TIMEFRAME = "15m"         # M15 (not H4) for scalping
TREND_EMA_REFRESH = 30              # Refresh every 30 cycles (~5 min)
RSI_PERIOD = 14
RSI_OVERSOLD = 30                   # RSI < 30 -> allow counter-trend BUY
RSI_OVERBOUGHT = 70                 # RSI > 70 -> allow counter-trend SELL
```

---

## Hybrid Exit Strategy (SCALP / TREND)

### Exit Mode Determination
```
TREND = price aligned with EMA direction (ride the trend)
SCALP = counter-trend or no EMA data (protect profits aggressively)
```

### SCALP Mode (Aggressive)
| ROI Threshold | Trailing Callback |
|---------------|-------------------|
| > 100% | 0.5% (strict lock) |
| > 50% | 1.0% (tight) |
| > 30% | 2.0% (standard) |

### TREND Mode (Moonbag)
- At ROI > 50%:
  - Bank 50% of position (partial close)
  - Move SL to breakeven
  - Switch to wide trailing: 5% callback
- Trailing stop actively follows peak price

---

## Contrarian Detection

```python
CONTRARIAN_LOOKBACK = 5             # Check last N trades per symbol
CONTRARIAN_MIN_LOSSES = 3           # Consecutive same-direction losses to trigger
CONTRARIAN_LOSS_THRESHOLD = -1.5    # Cumulative ROI < -150% triggers flip
CONTRARIAN_DECAY_CYCLES = 100       # ~16 minutes auto-expiry
```

---

## Smart Dynamic Leverage Formula

```
distance_pct = |entry_price - stop_loss| / entry_price
raw_leverage = TARGET_ROI_AT_SL / distance_pct
              = 0.80 / distance_pct
final_leverage = max(SMART_LEV_MIN, min(raw_leverage, per_symbol_cap))
```

**Example**: If SL is 1% away:
- raw_leverage = 0.80 / 0.01 = 80x
- BTC cap = 75x -> final = 75x
- XRP cap = 25x -> final = 25x

---

## Position Size Calculation

```
size = (equity * risk_pct) / |entry - SL|
position_value = size * entry_price
leverage = Smart Dynamic Leverage
margin = position_value / leverage
max_margin = 50% of equity
min_margin = $1.00
```

---

## Probe / Water Testing (Legacy - disabled in Market Exec mode)

```python
PROBE_CONFIDENCE_THRESHOLD = 0.65
PROBE_MARGIN_USD = 25.0             # $25 per probe, $50 total for pair
PROBE_LEVERAGE = 10                 # Conservative 10x
PROBE_SL_PCT = 0.005                # 0.5% tight SL
CONVICTION_ROI_THRESHOLD = 0.10     # 10% ROI triggers conviction upgrade
CONVICTION_MARGIN_USD = 50.0
```
> Note: Probes are disabled when MAX_OPEN_PER_SYMBOL = 1 (need 2 slots)

---

## Watchlist

```python
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT", "XRPUSDT"]
```

---

## Timing

```python
CYCLE_SLEEP_SECONDS = 10            # Sleep between cycles
WINDOW_SECONDS = 900                # 15-minute window
MIN_TRADES_PER_15M = 0              # No minimum
PENDING_ORDER_EXPIRY = 30           # 30 cycles (~5 min)
```

---

## Key Strategy Characteristics

1. **One-Position-Per-Symbol**: Prevents over-leveraging on single symbols
2. **Aggressive Market Execution**: Immediate entry at >= 65% confidence
3. **Dynamic Leverage**: 5-75x based on SL distance and symbol caps
4. **Dual Exit Modes**: SCALP (aggressive trailing) vs TREND (partial TP + moonbag)
5. **Contrarian Flipping**: Reverses after 3+ consecutive same-direction losses
6. **Trend Filter**: Blocks counter-trend unless RSI extreme (< 30 or > 70)
7. **Daily Circuit Breaker**: Halts at 10% drawdown
8. **Small Account Protection**: Below $200, loosens risk guard

---

## File References

| File | Purpose |
|------|---------|
| `scripts/trade_bot.py` | Main bot loop, execution logic |
| `scripts/openclaw_strategy.py` | SMC structure detection, signal generation |
| `scripts/virtual_broker.py` | Position lifecycle, exit strategy |
| `scripts/regime_lab.py` | Market regime + anti-manipulation |
| `scripts/monitor_server.py` | Unified API + dashboard |

---

## Performance Notes

- XRP dominated (160/254 trades, +$604) - high liquidity, tight spreads
- Conviction trades had 100% win rate
- SCALP mode protected profits effectively with aggressive trailing
- Smart Leverage worked well: higher leverage on tight SL, capped by symbol
- The 91.5% win rate with 37.22 profit factor indicates excellent entry timing
- Most losses were small (SL hit quickly), wins were larger (trailing rode trends)
