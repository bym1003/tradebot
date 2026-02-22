import json
import os
import sys
import time
import traceback
from collections import deque
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from workspace.scripts.bitget_client import BitgetClient
from workspace.scripts.virtual_broker import VirtualBroker
from workspace.scripts.load_env import load_dotenv
from workspace.scripts.openclaw_strategy import (
    generate_signal,
    MarketData,
    EngineConfig,
    ContractConfig,
    AdaptiveOptimizer,
    TradeRecord,
)

# Reconfigure console output to avoid cp950 emoji errors on Windows terminals
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

load_dotenv()

# User-required watchlist
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT", "XRPUSDT"]

# ── ONE LIFE Heavy Mode ──
MASTER_VAULT_USD = 1000.0          # $1000 vault (ALL-IN ONE LIFE)
BULLET_SIZE_USD = 1000.0           # $1000 single bullet
MAX_BULLETS = 1                    # ONE LIFE -- no reload
BULLET_DEATH_THRESHOLD_USD = 100.0 # 10% of $1000 = bullet dead
SESSION_PRINCIPAL_USD = BULLET_SIZE_USD

# Execution policy -- Fixed Heavy Margin
FIXED_HEAVY_MARGIN_USD = 100.0  # Fixed $100 per trade — allows 10 concurrent positions for higher frequency
FIXED_ORDER_COST_USD = 100.0    # Legacy -- fallback cap
BASE_LEVERAGE = 20
MIN_TRADES_PER_15M = 0
WINDOW_SECONDS = 15 * 60
CYCLE_SLEEP_SECONDS = 10
MAX_OPEN_PER_SYMBOL = 1       # Strictly ONE position per symbol (Pyramiding expands this one)
MAX_OPEN_TOTAL = 10           # Allow room for all symbols

# Pyramiding — Bitget One-Way Mode
MAX_PYRAMID_LAYERS = 3              # Max add-ons per position
PYRAMID_ROI_THRESHOLD = 0.20        # Must be +20% ROI before pyramiding
PYRAMID_SIZE_RATIO = 0.50           # Add 50% of original margin per pyramid
LIQUIDITY_MIN_CONFIDENCE = 0.30     # Hyper-Aggressive: accept low-confidence sweeps

# SMC Sniper Risk Management (HEAVY MODE)
MAX_RISK_PCT = 0.05            # 💥 UPGRADED to 5% risk per trade (Heavy Position)
MAX_LOSS_PCT = 0.30            # Allow up to 30% equity loss on a bad streak
MAX_LEVERAGE_CAP = 75          # Global hard cap

# Smart Dynamic Leverage
TARGET_ROI_AT_SL = 0.80        # Aim for -80% ROI when SL is hit
SMART_LEV_MIN = 5
SMART_LEV_CAPS = {
    "BTCUSDT": 75,
    "ETHUSDT": 75,
    "SOLUSDT": 25,
    "SUIUSDT": 25,
    "XRPUSDT": 25,
}
SMART_LEV_DEFAULT_CAP = 25
DAILY_DD_LIMIT = 0.15          # Loosened to 15% for heavy mode
TP_RR_RATIO = 1.0
BREAKEVEN_TRIGGER_RATIO = 0.5
STOP_BUFFER_PCT = 0.001
PENDING_ORDER_EXPIRY = 30
MARKET_EXEC_MIN_CONF = 0.40
EMA_PERIOD = 50
TREND_EMA_TIMEFRAME = "15m"
TREND_EMA_REFRESH = 30
RSI_PERIOD = 14
RSI_OVERSOLD = 30
RSI_OVERBOUGHT = 70
SMALL_ACCOUNT_THRESHOLD = 200

# Water Testing (Probe) - Disabled in this logic but kept for compat
PROBE_CONFIDENCE_THRESHOLD = 0.65
PROBE_MARGIN_USD = 50.0
PROBE_LEVERAGE = 10
PROBE_SL_PCT = 0.005
CONVICTION_ROI_THRESHOLD = 0.10
CONVICTION_MARGIN_USD = 100.0
CONVICTION_LEVERAGE_FLOOR = 10

# Contrarian Detection
CONTRARIAN_LOOKBACK = 5
CONTRARIAN_MIN_LOSSES = 3
CONTRARIAN_LOSS_THRESHOLD = -1.5
CONTRARIAN_DECAY_CYCLES = 100

LOG_DIR = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\logs"
STATE_FILE = os.path.join(LOG_DIR, "bot_state.json")
TRADE_FILE = os.path.join(LOG_DIR, "paper_trades.jsonl")
BROKER_FILE = os.path.join(LOG_DIR, "virtual_broker.json")
OPTIMIZER_STATE = os.path.join(LOG_DIR, "optimizer_state.json")
TRAINING_FILE = os.path.join(LOG_DIR, "sft_training_data.jsonl")
MAJOR_EVENTS_FILE = os.path.join(LOG_DIR, "major_events.jsonl")
LIQUIDITY_MAP_PATH = os.path.join(LOG_DIR, "liquidity_map.json")

os.makedirs(LOG_DIR, exist_ok=True)


def clean_candles(raw_data):
    if not raw_data or "data" not in raw_data:
        return []
    cleaned = [
        {
            "ts": int(c[0]),
            "open": float(c[1]),
            "high": float(c[2]),
            "low": float(c[3]),
            "close": float(c[4]),
            "vol": float(c[5]),
        }
        for c in raw_data["data"]
    ]
    cleaned.sort(key=lambda x: x["ts"])
    return cleaned


def count_open_for_symbol(broker, symbol):
    return sum(1 for p in broker.positions if p.symbol == symbol)


def safe_json_write(path, payload):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    os.replace(tmp, path)


def append_jsonl(path, row):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def safe_print(*args, **kwargs):
    try:
        print(*args, **kwargs)
    except OSError:
        try:
            msg = " ".join(str(a) for a in args)
            print(msg)
        except Exception:
            pass


def calc_ema(candles, period):
    closes = [c["close"] for c in candles]
    if len(closes) < period:
        return None
    multiplier = 2.0 / (period + 1)
    ema = sum(closes[:period]) / period
    for price in closes[period:]:
        ema = (price - ema) * multiplier + ema
    return ema


def calc_rsi(candles, period=RSI_PERIOD):
    closes = [c["close"] for c in candles]
    if len(closes) < period + 1:
        return None
    gains = []
    losses = []
    for i in range(1, len(closes)):
        delta = closes[i] - closes[i - 1]
        gains.append(max(delta, 0))
        losses.append(max(-delta, 0))
    if len(gains) < period:
        return None
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def calculate_smart_leverage(entry_price, stop_loss_price, symbol=""):
    if not stop_loss_price or not entry_price or entry_price <= 0:
        return 10
    dist_pct = abs(entry_price - stop_loss_price) / entry_price
    if dist_pct < 0.001:
        return 10
    raw_leverage = TARGET_ROI_AT_SL / dist_pct
    max_cap = SMART_LEV_CAPS.get(symbol, SMART_LEV_DEFAULT_CAP)
    final_leverage = max(SMART_LEV_MIN, min(int(raw_leverage), max_cap))
    return final_leverage


def calc_position_size(equity, entry_price, sl_price, symbol="", max_risk_pct=MAX_RISK_PCT):
    """Dynamic position sizing with HEAVY MODE capability."""
    distance = abs(entry_price - sl_price)
    if distance <= 0 or entry_price <= 0:
        return None

    risk_usd = equity * max_risk_pct
    size_coins = risk_usd / distance
    position_value = size_coins * entry_price

    leverage = calculate_smart_leverage(entry_price, sl_price, symbol)
    margin = position_value / leverage

    # Cap margin at 50% of equity (Loose constraint for heavy mode)
    max_margin = equity * 0.50
    if margin > max_margin:
        margin = max_margin
        position_value = margin * leverage
        size_coins = position_value / entry_price

    potential_loss = distance * size_coins
    if potential_loss > equity * MAX_LOSS_PCT:
        return None

    if margin < 1.0:
        return None

    return round(margin, 4), leverage, round(size_coins, 8)


def calc_fixed_margin_position(margin_usd, entry_price, sl_price, symbol=""):
    """Fixed-margin position sizing for Structure-Aware Heavy Sniper.
    Margin is always $250. Leverage is calculated from structural SL distance.
    """
    if not sl_price or not entry_price or entry_price <= 0:
        return None
    distance = abs(entry_price - sl_price)
    if distance <= 0:
        return None

    leverage = calculate_smart_leverage(entry_price, sl_price, symbol)
    position_value = margin_usd * leverage
    size_coins = position_value / entry_price

    # Safety: max loss should not exceed 3x margin
    potential_loss = distance * size_coins
    if potential_loss > margin_usd * 3.0:
        return None

    if margin_usd < 1.0:
        return None

    return round(margin_usd, 4), leverage, round(size_coins, 8)


def check_daily_drawdown(broker_history, session_start_ts, equity, principal, limit=DAILY_DD_LIMIT):
    today_pnl = 0.0
    for rec in broker_history:
        close_time = rec.get("close_time", "")
        if not close_time:
            continue
        try:
            ct = datetime.fromisoformat(close_time)
            if ct.timestamp() >= session_start_ts:
                today_pnl += rec.get("pnl", 0)
        except (ValueError, TypeError):
            continue

    drawdown = abs(today_pnl) / principal if today_pnl < 0 else 0
    return drawdown >= limit, round(drawdown * 100, 2), round(today_pnl, 2)


def apply_trend_filter(action, current_price, trend_ema, rsi=None):
    if trend_ema is None:
        return True, "no_trend_ema"
    if action == "buy" and current_price < trend_ema:
        if rsi is not None and rsi < RSI_OVERSOLD:
            return True, f"RSI_OVERRIDE: buy below EMA but RSI={rsi:.1f}<{RSI_OVERSOLD}"
        return False, f"BLOCKED: buy below EMA ({current_price:.2f} < {trend_ema:.2f})"
    if action == "sell" and current_price > trend_ema:
        if rsi is not None and rsi > RSI_OVERBOUGHT:
            return True, f"RSI_OVERRIDE: sell above EMA but RSI={rsi:.1f}>{RSI_OVERBOUGHT}"
        return False, f"BLOCKED: sell above EMA ({current_price:.2f} > {trend_ema:.2f})"
    return True, "trend_aligned"


def recalc_tp_1to1(entry, sl, side):
    distance = abs(entry - sl)
    if side == "buy":
        return entry + distance * TP_RR_RATIO
    else:
        return entry - distance * TP_RR_RATIO


class ContraryTracker:
    def __init__(self):
        self.flags = {}

    def check_and_flag(self, broker_history, symbol, direction, current_cycle):
        sym_flags = self.flags.get(symbol, {})
        existing = sym_flags.get(direction)
        if existing:
            if (current_cycle - existing["cycle"]) < CONTRARIAN_DECAY_CYCLES:
                return True
            else:
                sym_flags.pop(direction, None)

        symbol_trades = [r for r in broker_history if r.get("symbol") == symbol]
        recent = symbol_trades[-CONTRARIAN_LOOKBACK:] if len(symbol_trades) >= CONTRARIAN_LOOKBACK else symbol_trades
        if len(recent) < CONTRARIAN_MIN_LOSSES:
            return False

        same_dir = [r for r in recent if r.get("side") == direction]
        tail = same_dir[-CONTRARIAN_MIN_LOSSES:] if len(same_dir) >= CONTRARIAN_MIN_LOSSES else same_dir
        if len(tail) < CONTRARIAN_MIN_LOSSES:
            return False

        if not all(r.get("pnl", 0) < 0 for r in tail):
            return False

        cum_roi = 0.0
        for r in tail:
            size = r.get("size", 0)
            entry = r.get("entry_price", 0)
            lev = r.get("leverage", 1) or 1
            pnl = r.get("pnl", 0)
            margin = (size * entry / lev) if size and entry and lev else 0
            cum_roi += (pnl / margin) if margin else 0

        if cum_roi < CONTRARIAN_LOSS_THRESHOLD:
            self.flags.setdefault(symbol, {})[direction] = {
                "cycle": current_cycle,
                "cum_roi": round(cum_roi, 4),
            }
            return True
        return False

    def on_success(self, symbol, direction):
        opposite = "sell" if direction == "buy" else "buy"
        sym_flags = self.flags.get(symbol, {})
        sym_flags.pop(opposite, None)

    def get_all_flags(self):
        return {sym: dict(dirs) for sym, dirs in self.flags.items() if dirs}


def flip_signal(action, current_price, stop_loss, take_profit):
    new_side = "sell" if action == "buy" else "buy"
    if stop_loss and take_profit:
        sl_dist = abs(current_price - stop_loss)
        tp_dist = abs(current_price - take_profit)
        if new_side == "buy":
            new_sl = current_price - sl_dist
            new_tp = current_price + tp_dist
        else:
            new_sl = current_price + sl_dist
            new_tp = current_price - tp_dist
    else:
        if new_side == "buy":
            new_sl = current_price * 0.99
            new_tp = current_price * 1.02
        else:
            new_sl = current_price * 1.01
            new_tp = current_price * 0.98
    return new_side, new_sl, new_tp


def reset_broker_session(broker: VirtualBroker, reason: str):
    snapshot = {
        "time": datetime.now().isoformat(),
        "event": "capital_reset",
        "reason": reason,
        "before": {
            "balance": broker.balance,
            "open_positions": len(broker.positions),
            "history_count": len(broker.history),
        },
        "dropped_open_positions": [p.__dict__ for p in broker.positions],
    }
    append_jsonl(MAJOR_EVENTS_FILE, snapshot)
    broker.positions = []
    broker.balance = SESSION_PRINCIPAL_USD
    broker._save()
    return snapshot


def read_liquidity_map():
    try:
        if os.path.exists(LIQUIDITY_MAP_PATH):
            with open(LIQUIDITY_MAP_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception:
        pass
    return None


def try_pyramid(broker, symbol, current_price, equity_now):
    """Attempt to pyramid into an existing winning position.
    CRITICAL FIX: REMOVED LIQUIDITY SWEEP CHECK.
    If ROI > 20% and we have money, we pyramid. Simple as that.
    """
    pos = broker.get_position_for_symbol(symbol)
    if pos is None:
        return False

    margin = (pos.size * pos.entry_price) / pos.leverage if pos.leverage else 0
    if margin <= 0:
        return False
    roi = pos.pnl / margin

    if pos.pyramid_count >= MAX_PYRAMID_LAYERS:
        return False
    if roi < PYRAMID_ROI_THRESHOLD:
        return False

    # Calculate pyramid size: 50% of original margin (inferred)
    base_margin = getattr(pos, 'original_margin', margin)
    pyramid_margin = base_margin * PYRAMID_SIZE_RATIO

    if broker.balance < pyramid_margin:
        safe_print(f"  [PYR FAIL] {symbol}: Insufficient Balance ${broker.balance:.2f} < ${pyramid_margin:.2f}")
        return False

    pyramid_size = (pyramid_margin * pos.leverage) / current_price

    safe_print(f"  🚀 [PYRAMID TRIGGER] {symbol} ROI={roi*100:.1f}% > 20%. Adding ${pyramid_margin:.2f}...")

    success = broker.add_to_position(pos, current_price, pyramid_size, pyramid_margin)
    if success:
        # RELAXED SL: Give room for volatility (1% from avg entry, NOT breakeven)
        if pos.side == "buy":
            pos.sl = pos.entry_price * 0.99   # -1% room
        else:
            pos.sl = pos.entry_price * 1.01   # +1% room

        safe_print(
            f"  [PYRAMID #{pos.pyramid_count}] {symbol} Executed! "
            f"New Avg: {pos.entry_price:.4f} | SL: {pos.sl:.4f} (1% room)"
        )
        return True
    return False


def run_bot_loop():
    client = BitgetClient()
    if not os.path.exists(BROKER_FILE):
        broker = VirtualBroker(
            initial_balance=BULLET_SIZE_USD, file_path=BROKER_FILE,
            vault_balance=MASTER_VAULT_USD - BULLET_SIZE_USD,
            bullet_size=BULLET_SIZE_USD,
        )
    else:
        broker = VirtualBroker(file_path=BROKER_FILE)

    optimizer = AdaptiveOptimizer()
    optimizer.load_state(OPTIMIZER_STATE)

    engine_config = EngineConfig(
        mode="paper",
        account_balance=broker.balance,
        asset_type="crypto",
        contract=ContractConfig(
            leverage=BASE_LEVERAGE,
            max_leverage=MAX_LEVERAGE_CAP,
            auto_leverage=True,
            risk_per_trade_pct=MAX_RISK_PCT,
            min_rr_ratio=1.0,
        ),
        optimizer=optimizer,
    )

    safe_print("=" * 64)
    safe_print("OPENCLAW HEAVY BERSERKER BOT STARTED")
    safe_print(f"watchlist: {', '.join(SYMBOLS)}")
    safe_print(f"risk: {MAX_RISK_PCT*100:.0f}% per trade | Smart Lev: BTC/ETH={SMART_LEV_CAPS.get('BTCUSDT',75)}x")
    safe_print(f"bullet: ${BULLET_SIZE_USD:.0f} | vault: ${MASTER_VAULT_USD:.0f} | Pyramiding: ENABLED")
    safe_print("=" * 64)

    if broker.balance < 0:
        reset_broker_session(broker, "negative_balance")

    cycle_count = 0
    trade_open_times = deque()
    contrarian = ContraryTracker()
    trend_emas = {}
    ema_last_refresh = 0
    session_start_ts = time.time()
    daily_dd_halted = False
    game_over = False

    while True:
        try:
            cycle_count += 1
            broker.update_account()
            bullet_equity = broker.get_bullet_equity()
            equity_now = bullet_equity
            engine_config.account_balance = max(equity_now, 1.0)

            # Refresh trend EMA
            if cycle_count - ema_last_refresh >= TREND_EMA_REFRESH or not trend_emas:
                for sym in SYMBOLS:
                    try:
                        ema_raw = clean_candles(client.get_candles(sym, TREND_EMA_TIMEFRAME, 250))
                        ema_val = calc_ema(ema_raw, EMA_PERIOD)
                        if ema_val is not None:
                            trend_emas[sym] = ema_val
                    except Exception:
                        pass
                ema_last_refresh = cycle_count
                if trend_emas:
                    safe_print(f"[{TREND_EMA_TIMEFRAME} EMA] refreshed.")

            # Daily drawdown circuit breaker
            dd_hit, dd_pct, dd_pnl = check_daily_drawdown(
                broker.history, session_start_ts, equity_now, BULLET_SIZE_USD,
            )
            if dd_hit and not daily_dd_halted:
                daily_dd_halted = True
                safe_print(f"\n*** DAILY DRAWDOWN HALT: {dd_pct}% ({dd_pnl} USDT)")

            if game_over:
                safe_print("[GAME OVER] Vault depleted.")
                time.sleep(60)
                continue

            last_signal_export = None
            opened_this_cycle = 0

            for symbol in SYMBOLS:
                safe_print(f"[{datetime.now().strftime('%H:%M:%S')}] scanning {symbol} ...")

                try:
                    m15_data = clean_candles(client.get_candles(symbol, "15m", 200))
                    m5_data = clean_candles(client.get_candles(symbol, "5m", 200))
                    m1_data = clean_candles(client.get_candles(symbol, "1m", 200))
                except Exception:
                    continue

                if not m15_data or not m5_data or not m1_data:
                    continue

                current_price = m15_data[-1]["close"]
                m1_high = m1_data[-1]["high"]
                m1_low = m1_data[-1]["low"]
                
                broker.on_tick_symbol(symbol, current_price, high=m1_high, low=m1_low)

                # Check Stop-Entries
                triggered_orders = broker.check_pending_orders(symbol, m1_high, m1_low, trend_ema=trend_emas.get(symbol))
                if triggered_orders:
                    for _ in triggered_orders: opened_this_cycle += 1

                # Generate Signal (for pipeline logging / dashboard only)
                md = MarketData(m1_data, m5_data, m15_data, current_timestamp=int(time.time() * 1000), symbol=symbol)
                signal = generate_signal(md, engine_config)

                last_signal_export = {
                    "symbol": symbol,
                    "action": signal.action,
                    "confidence": signal.confidence,
                    "reason": signal.rejection_reason,
                    "sl": signal.stop_loss,
                    "tp": signal.take_profit,
                    "bias": getattr(signal, 'bias', None),
                    "killzone": getattr(signal, 'killzone', None),
                    "logs": [{"step": l.step, "name": l.name, "passed": l.passed, "details": str(getattr(l, 'details', ''))} for l in (signal.pipeline_log or [])],
                }

                # ── TRY PYRAMID (Relaxed: just ROI + balance check) ──
                if broker.has_position_for_symbol(symbol):
                    pyramided = try_pyramid(broker, symbol, current_price, equity_now)
                    if pyramided:
                        opened_this_cycle += 1
                        append_jsonl(TRAINING_FILE, {"type": "pyramid", "symbol": symbol, "price": current_price})
                    continue

                # ══════════════════════════════════════════
                # MULTI-TF STRUCTURE-AWARE LIQUIDITY ENTRY
                # Any TF sweep (5m/15m/4h) = valid entry
                # ══════════════════════════════════════════
                if daily_dd_halted:
                    continue

                liq_map = read_liquidity_map()
                if not liq_map:
                    continue

                sym_liq = liq_map.get("symbols", {}).get(symbol, {})
                active_sweep = sym_liq.get("active_sweep")
                if not active_sweep:
                    continue  # No sweep on ANY TF = no entry

                sweep_conf = active_sweep.get("confidence", 0)
                if sweep_conf < LIQUIDITY_MIN_CONFIDENCE:
                    continue

                # Read structure data — use the TF that triggered the sweep
                sweep_tf = sym_liq.get("active_sweep_tf", "15m")
                trend = sym_liq.get("active_sweep_trend", "SIDEWAYS")
                sweep_dir = active_sweep.get("direction")
                wick_ratio = active_sweep.get("wick_ratio", 0)
                sweep_candle_high = active_sweep.get("sweep_candle_high")
                sweep_candle_low = active_sweep.get("sweep_candle_low")

                # Pool type from the sweep's source TF
                tf_data = sym_liq.get("timeframes", {}).get(sweep_tf, {})
                pool_up_type = tf_data.get("pool_up_type", sym_liq.get("pool_up_type", "MINOR_POOL"))
                pool_down_type = tf_data.get("pool_down_type", sym_liq.get("pool_down_type", "MINOR_POOL"))

                # Swing points: prefer sweep-source TF, fallback to 15m
                swing_high = tf_data.get("swing_high") or sym_liq.get("swing_high")
                swing_low = tf_data.get("swing_low") or sym_liq.get("swing_low")

                # Determine trade type and direction
                open_side = None
                trade_type = None

                # TREND FOLLOWING: Pullback sweep in trend direction
                if trend == "BULLISH" and sweep_dir == "DOWN":
                    open_side = "buy"
                    trade_type = "TREND_FOLLOW"
                elif trend == "BEARISH" and sweep_dir == "UP":
                    open_side = "sell"
                    trade_type = "TREND_FOLLOW"
                # REVERSAL: Sweep MAJOR swing point AGAINST trend
                elif trend == "BULLISH" and sweep_dir == "UP" and pool_up_type == "MAJOR_POOL":
                    open_side = "sell"
                    trade_type = "REVERSAL"
                elif trend == "BEARISH" and sweep_dir == "DOWN" and pool_down_type == "MAJOR_POOL":
                    open_side = "buy"
                    trade_type = "REVERSAL"
                # SIDEWAYS: Allow any direction
                elif trend == "SIDEWAYS":
                    open_side = active_sweep.get("suggested_side")
                    trade_type = "SIDEWAYS"
                # CATCH-ALL: Any wick signal = follow suggested_side
                else:
                    open_side = active_sweep.get("suggested_side")
                    trade_type = "WICK_SCALP"

                if not open_side:
                    continue

                # STRUCTURAL STOP LOSS (Invalidation Point)
                if open_side == "buy":
                    raw_sl = sweep_candle_low * 0.998 if sweep_candle_low else current_price * 0.98
                    # Sanity: BUY SL must be BELOW entry price
                    if raw_sl >= current_price:
                        raw_sl = current_price * 0.995  # fallback: -0.5%
                    open_sl = raw_sl
                else:
                    raw_sl = sweep_candle_high * 1.002 if sweep_candle_high else current_price * 1.02
                    # Sanity: SELL SL must be ABOVE entry price
                    if raw_sl <= current_price:
                        raw_sl = current_price * 1.005  # fallback: +0.5%
                    open_sl = raw_sl

                # TAKE PROFIT = Next External Swing Point (from sweep's TF)
                if open_side == "buy" and swing_high and swing_high > current_price:
                    open_tp = swing_high
                elif open_side == "sell" and swing_low and swing_low < current_price:
                    open_tp = swing_low
                else:
                    open_tp = recalc_tp_1to1(current_price, open_sl, open_side)

                # Sanity: TP must be on correct side of entry
                if open_side == "buy" and open_tp <= current_price:
                    open_tp = current_price * 1.005  # fallback: +0.5%
                elif open_side == "sell" and open_tp >= current_price:
                    open_tp = current_price * 0.995  # fallback: -0.5%

                # Fixed $250 margin with smart leverage from structural SL
                sizing = calc_fixed_margin_position(FIXED_HEAVY_MARGIN_USD, current_price, open_sl, symbol=symbol)
                if not sizing:
                    safe_print(f"  [SIZE] {symbol} sizing failed (SL too close?)")
                    continue

                open_cost, open_lev, _ = sizing

                if broker.balance < open_cost:
                    safe_print(f"  [BAL] {symbol}: ${broker.balance:.2f} < ${open_cost:.2f}")
                    continue

                safe_print(
                    f"  [EXEC] {symbol} {open_side.upper()} {trade_type} @{sweep_tf} "
                    f"lev={open_lev}x cost=${open_cost:.2f} "
                    f"SL={open_sl:.4f} TP={open_tp:.4f} "
                    f"trend={trend} wick={wick_ratio:.1f}"
                )

                pos = broker.open_position(
                    symbol=symbol, side=open_side, price=current_price,
                    cost_usd=open_cost, leverage=open_lev,
                    sl=open_sl, tp=open_tp, tag=trade_type,
                    trend_ema=trend_emas.get(symbol),
                )
                if pos:
                    opened_this_cycle += 1
                    append_jsonl(TRADE_FILE, {
                        "time": datetime.now().isoformat(), "symbol": symbol,
                        "action": open_side, "price": current_price,
                        "type": trade_type, "trend": trend,
                        "sweep_tf": sweep_tf,
                        "wick_ratio": wick_ratio, "sweep_conf": sweep_conf,
                    })

            # Export State
            positions_export = [
                {
                    "symbol": p.symbol, "side": p.side, "size": p.size,
                    "entryPrice": p.entry_price, "unrealizedPL": p.pnl,
                    "leverage": p.leverage, "pyramid_count": getattr(p, 'pyramid_count', 0),
                    "exit_mode": p.exit_mode, "tag": p.tag
                }
                for p in broker.positions
            ]
            
            state = {
                "timestamp": int(time.time() * 1000),
                "virtual_account": broker.get_account_summary(),
                "virtual_positions": positions_export,
                "last_signal": last_signal_export,
                "session_principal_usd": BULLET_SIZE_USD,
                "net_profit_usd": round(bullet_equity - BULLET_SIZE_USD, 2),
                "roi_pct": round((bullet_equity - BULLET_SIZE_USD)/BULLET_SIZE_USD*100, 2),
                "vault_balance": broker.vault_balance,
                "bullet_number": broker.bullet_number,
                "max_bullets": MAX_BULLETS,
                "bullets_remaining": int(broker.vault_balance / BULLET_SIZE_USD) if BULLET_SIZE_USD > 0 else 0,
                "bullet_equity": round(bullet_equity, 2),
                "game_over": game_over,
                "cycle": cycle_count,
            }

            # Bullet Death Check
            if bullet_equity <= BULLET_DEATH_THRESHOLD_USD and not game_over:
                safe_print(f"\n*** BULLET #{broker.bullet_number} DEAD ***")
                for pos in list(broker.positions):
                    broker.close_position(pos, pos.entry_price, "BULLET_DEATH")
                reload_event = broker.reload_bullet()
                if not reload_event:
                    game_over = True
                    safe_print("*** GAME OVER: Vault Depleted ***")
                else:
                    safe_print(f"*** RELOADED! Bullet #{broker.bullet_number} Ready. ***")
                    # Reset session trackers
                    daily_dd_halted = False
                    session_start_ts = time.time()
                    optimizer.consecutive_losses = 0

            safe_json_write(STATE_FILE, state)
            time.sleep(CYCLE_SLEEP_SECONDS)

        except KeyboardInterrupt:
            break
        except Exception as e:
            safe_print(f"Loop error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    run_bot_loop()