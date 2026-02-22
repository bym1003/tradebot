import json
import os
import sys
import time
import traceback
from collections import deque
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))

from workspace.scripts.utils.bitget_client import BitgetClient
from workspace.scripts.core.virtual_broker import (
    VirtualBroker,
    set_exit_training_file,
    set_close_logic_training_file,
)
from workspace.scripts.utils.load_env import load_dotenv
from workspace.scripts.core.openclaw_strategy import (
    generate_signal,
    MarketData,
    EngineConfig,
    ContractConfig,
    AdaptiveOptimizer,
    TradeRecord,
    detect_order_blocks,
    detect_fvg,
    detect_swing_points,
    Direction,
)
from workspace.scripts.core.models.automodel_v2 import (
    decide_entry_liquidity_smc_v1,
    decide_entry_wick_liquidity_v2,
)

# Reconfigure console output to avoid cp950 emoji errors on Windows terminals
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

load_dotenv()

# User-required watchlist
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT", "XRPUSDT"]
DISABLE_ENTRY_SYMBOLS = {
    s.strip().upper()
    for s in os.environ.get("DISABLE_ENTRY_SYMBOLS", "").split(",")
    if s.strip()
}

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
MAX_PYRAMID_LAYERS = 4              # Max add-ons per position
PYRAMID_ROI_THRESHOLD = 0.12        # Start scaling winners earlier
PYRAMID_SIZE_RATIO = 1.00           # Add one full $100 layer per pyramid
LIQUIDITY_MIN_CONFIDENCE = 0.18     # Loose entry: accept wider sweep quality range

# SMC Sniper Risk Management (HEAVY MODE)
MAX_RISK_PCT = 0.05            # 5% risk per trade (Heavy Position)
MAX_LOSS_PCT = 0.30            # Allow up to 30% equity loss on a bad streak
MAX_LEVERAGE_CAP = 50          # Global hard cap (reduced from 75: at 75x even 0.7% SL = 52% loss)

# Smart Dynamic Leverage
# Target: SL hit = at most -40% ROI on margin (was 80% — caused 57% margin wipeouts)
# Formula: leverage = TARGET_ROI_AT_SL / sl_distance_pct
# Example: SL=0.5%, target=-40% → leverage = 0.40/0.005 = 80 → capped at 50
TARGET_ROI_AT_SL = 0.40        # Max -40% ROI when SL hits (protects margin)
SMART_LEV_MIN = 5
SMART_LEV_CAPS = {
    "BTCUSDT": 50,             # BTC: liquid, 50x max
    "ETHUSDT": 50,             # ETH: liquid, 50x max (was 75 — caused -$232 loss)
    "SOLUSDT": 25,
    "SUIUSDT": 20,             # SUI: volatile, cap lower
    "XRPUSDT": 25,
}
SMART_LEV_DEFAULT_CAP = 20
# DAILY_DD_LIMIT removed — bot never stops opening trades
TP_RR_RATIO = 2.0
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

# Auto model routing
SUPPORTED_MODELS = ("liquidity_smc_v1", "wick_liquidity_exit_v2")
BOT_MODEL_ACTIVE = os.environ.get("BOT_MODEL_ACTIVE", "wick_liquidity_exit_v2").strip() or "wick_liquidity_exit_v2"
if BOT_MODEL_ACTIVE not in SUPPORTED_MODELS:
    BOT_MODEL_ACTIVE = "wick_liquidity_exit_v2"
MARKET_DATA_SOURCE = "bitget_api_real"
MANDATORY_WICK_ENTRY = (os.environ.get("MANDATORY_WICK_ENTRY", "1").strip().lower() not in ("0", "false", "off", "no"))
MANDATORY_WICK_RATIO = float(os.environ.get("MANDATORY_WICK_RATIO", "1.1"))
SIDE_BACKTEST_LOOKBACK = int(os.environ.get("SIDE_BACKTEST_LOOKBACK", "120"))
MODEL_MIN_MARKET_FIT = float(os.environ.get("MODEL_MIN_MARKET_FIT", "0.55"))
ALPHA_LEVERAGE_CONF_FLOOR = float(os.environ.get("ALPHA_LEVERAGE_CONF_FLOOR", "0.70"))
ALPHA_LEVERAGE_BOOST_MAX = float(os.environ.get("ALPHA_LEVERAGE_BOOST_MAX", "1.35"))

LOG_DIR = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\logs"
STATE_FILE = os.path.join(LOG_DIR, "bot_state.json")
TRADE_FILE = os.path.join(LOG_DIR, "paper_trades.jsonl")
BROKER_FILE = os.path.join(LOG_DIR, "virtual_broker.json")
OPTIMIZER_STATE = os.path.join(LOG_DIR, "optimizer_state.json")
TRAINING_FILE = os.path.join(LOG_DIR, "sft_training_data.jsonl")
MAJOR_EVENTS_FILE = os.path.join(LOG_DIR, "major_events.jsonl")
LIQUIDITY_MAP_PATH = os.path.join(LOG_DIR, "liquidity_map.json")
LIQUIDITY_HISTORY_FILE = os.path.join(LOG_DIR, "liquidity_history.jsonl")
GENERATIONS_FILE = os.path.join(LOG_DIR, "generations.jsonl")
EXIT_TRAINING_FILE = os.path.join(LOG_DIR, "exit_training.jsonl")
CLOSE_LOGIC_TRAINING_FILE = os.path.join(LOG_DIR, "close_logic_training.jsonl")

os.makedirs(LOG_DIR, exist_ok=True)

# Set exit training file path for virtual_broker's training data collection
set_exit_training_file(EXIT_TRAINING_FILE)
set_close_logic_training_file(CLOSE_LOGIC_TRAINING_FILE)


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


def apply_alpha_leverage_boost(base_leverage, model_confidence, symbol=""):
    if base_leverage <= 0:
        return base_leverage
    if model_confidence <= ALPHA_LEVERAGE_CONF_FLOOR:
        return int(base_leverage)
    denom = max(1e-6, (1.0 - ALPHA_LEVERAGE_CONF_FLOOR))
    alpha = min(1.0, max(0.0, (model_confidence - ALPHA_LEVERAGE_CONF_FLOOR) / denom))
    boost = 1.0 + (ALPHA_LEVERAGE_BOOST_MAX - 1.0) * alpha
    cap = min(MAX_LEVERAGE_CAP, SMART_LEV_CAPS.get(symbol, SMART_LEV_DEFAULT_CAP))
    return max(1, min(cap, int(round(base_leverage * boost))))


# check_daily_drawdown removed — bot never stops trading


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


def recalc_tp(entry, sl, side):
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


def _normalize_side(side):
    s = (side or "").strip().lower()
    if s in ("buy", "long"):
        return "buy"
    if s in ("sell", "short"):
        return "sell"
    return None


def _iter_liq_zone_prices(raw):
    prices = []
    if isinstance(raw, dict):
        for v in raw.values():
            prices.extend(_iter_liq_zone_prices(v))
    elif isinstance(raw, list):
        for item in raw:
            prices.extend(_iter_liq_zone_prices(item))
    elif isinstance(raw, (int, float)):
        prices.append(float(raw))
    elif isinstance(raw, str):
        try:
            prices.append(float(raw))
        except Exception:
            pass
    return prices


def _calc_side_backtest(broker_history, symbol, lookback=SIDE_BACKTEST_LOOKBACK):
    rows = [r for r in broker_history if r.get("symbol") == symbol][-lookback:]
    out = {
        "buy": {"count": 0, "win_rate": 0.5, "expectancy": 0.0},
        "sell": {"count": 0, "win_rate": 0.5, "expectancy": 0.0},
    }
    for side in ("buy", "sell"):
        s_rows = [r for r in rows if _normalize_side(r.get("side")) == side]
        count = len(s_rows)
        if count == 0:
            continue
        wins = sum(1 for r in s_rows if float(r.get("pnl", 0.0)) > 0)
        pnl_sum = sum(float(r.get("pnl", 0.0)) for r in s_rows)
        out[side] = {
            "count": count,
            "win_rate": wins / count,
            "expectancy": pnl_sum / count if count else 0.0,
        }
    return out


def _build_model_decision(sym_liq, side_backtest):
    if BOT_MODEL_ACTIVE == "liquidity_smc_v1":
        return decide_entry_liquidity_smc_v1(sym_liq, LIQUIDITY_MIN_CONFIDENCE)
    return decide_entry_wick_liquidity_v2(
        sym_liq=sym_liq,
        min_confidence=LIQUIDITY_MIN_CONFIDENCE,
        mandatory_wick_entry=MANDATORY_WICK_ENTRY,
        mandatory_wick_ratio=MANDATORY_WICK_RATIO,
        side_backtest=side_backtest,
        min_market_fit=MODEL_MIN_MARKET_FIT,
    )


def _extract_liq_targets(liq_zones, current_price, side):
    if current_price <= 0:
        return None, None, 0.0
    prices = sorted(
        set(
            p for p in _iter_liq_zone_prices(liq_zones)
            if p > 0 and current_price * 0.3 <= p <= current_price * 3.0
        )
    )
    if not prices:
        return None, None, 0.0
    profit_candidates = [p for p in prices if (p > current_price if side == "buy" else p < current_price)]
    risk_candidates = [p for p in prices if (p < current_price if side == "buy" else p > current_price)]
    if side == "buy":
        liq_tp = min(profit_candidates) if profit_candidates else None
        liq_sl = max(risk_candidates) if risk_candidates else None
    else:
        liq_tp = max(profit_candidates) if profit_candidates else None
        liq_sl = min(risk_candidates) if risk_candidates else None
    distance_pct = 0.0
    if liq_tp:
        distance_pct = abs(liq_tp - current_price) / current_price * 100.0
    return liq_tp, liq_sl, round(distance_pct, 4)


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
    safe_print(
        f"model: {BOT_MODEL_ACTIVE} | mandatory_wick={MANDATORY_WICK_ENTRY} (ratio>={MANDATORY_WICK_RATIO:.2f}) "
        f"| market_fit>={MODEL_MIN_MARKET_FIT:.2f}"
    )
    if DISABLE_ENTRY_SYMBOLS:
        safe_print(f"entry_blocklist: {', '.join(sorted(DISABLE_ENTRY_SYMBOLS))}")
    safe_print(
        f"profit_mode: pyramid_layers={MAX_PYRAMID_LAYERS}, pyramid_roi>={PYRAMID_ROI_THRESHOLD:.2f}, "
        f"lev_boost_max={ALPHA_LEVERAGE_BOOST_MAX:.2f}"
    )
    safe_print(f"data_source: {MARKET_DATA_SOURCE}")
    safe_print("=" * 64)

    if broker.balance < 0:
        reset_broker_session(broker, "negative_balance")

    cycle_count = 0
    trade_open_times = deque()
    contrarian = ContraryTracker()
    trend_emas = {}
    ema_last_refresh = 0
    session_start_ts = time.time()
    game_over = False

    # ── INFINITE TRAINING: Generation System ──
    generation_number = 1
    cumulative_trades = 0
    cumulative_pnl = 0.0

    # Restore generation state from previous runs
    if os.path.exists(GENERATIONS_FILE):
        try:
            with open(GENERATIONS_FILE, 'r', encoding='utf-8') as f:
                lines = f.readlines()
            if lines:
                last_gen = json.loads(lines[-1].strip())
                generation_number = last_gen.get("generation", 0) + 1
                cumulative_trades = last_gen.get("cumulative_trades", 0)
                cumulative_pnl = last_gen.get("cumulative_pnl", 0.0)
                safe_print(f"[RESUME] Generation #{generation_number} | Cumulative: {cumulative_trades} trades, ${cumulative_pnl:.2f} PnL")
        except Exception:
            pass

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

            # ── INFINITE REFILL: Auto-reload when balance too low to open a trade ──
            if broker.balance < FIXED_HEAVY_MARGIN_USD:
                # Log generation stats before refill
                gen_trades = len(broker.history)
                gen_wins = len([h for h in broker.history if (h.get("pnl", 0) if isinstance(h, dict) else getattr(h, "pnl", 0)) > 0])
                gen_pnl = sum(h.get("pnl", 0) if isinstance(h, dict) else getattr(h, "pnl", 0) for h in broker.history)
                gen_win_rate = (gen_wins / gen_trades * 100) if gen_trades > 0 else 0

                deficit = BULLET_SIZE_USD - broker.balance
                old_balance = broker.balance

                generation_record = {
                    "generation": generation_number,
                    "refill_time": datetime.now().isoformat(),
                    "final_balance": round(old_balance, 2),
                    "starting_balance": BULLET_SIZE_USD,
                    "total_trades": gen_trades,
                    "wins": gen_wins,
                    "win_rate": round(gen_win_rate, 2),
                    "generation_pnl": round(gen_pnl, 2),
                    "cumulative_trades": cumulative_trades + gen_trades,
                    "cumulative_pnl": round(cumulative_pnl + gen_pnl, 2),
                }
                append_jsonl(GENERATIONS_FILE, generation_record)

                cumulative_trades += gen_trades
                cumulative_pnl += gen_pnl
                generation_number += 1

                # Reset broker to fresh $1000
                broker.balance = BULLET_SIZE_USD
                broker.history = []
                broker.bullet_start_balance = BULLET_SIZE_USD
                broker._save()

                session_start_ts = time.time()
                optimizer.consecutive_losses = 0

                safe_print(f"\n[REFILL] Gen {generation_number}: ${old_balance:.2f} -> ${BULLET_SIZE_USD:.0f} (+${deficit:.2f})")
                safe_print(f"  Previous gen: {gen_trades} trades, {gen_win_rate:.1f}% WR, ${gen_pnl:.2f} PnL\n")

            last_signal_export = None
            opened_this_cycle = 0
            liq_map = read_liquidity_map() or {}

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
                sym_liq = (liq_map.get("symbols", {}) or {}).get(symbol, {})

                broker.on_tick_symbol(symbol, current_price, high=m1_high, low=m1_low,
                                     candles_m5=m5_data, candles_m15=m15_data,
                                     liq_context=sym_liq)

                # Check Stop-Entries
                triggered_orders = broker.check_pending_orders(symbol, m1_high, m1_low, trend_ema=trend_emas.get(symbol))
                if triggered_orders:
                    for _ in triggered_orders:
                        opened_this_cycle += 1
                        trade_open_times.append(time.time())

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
                    "model_active": BOT_MODEL_ACTIVE,
                    "data_source": MARKET_DATA_SOURCE,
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
                if symbol in DISABLE_ENTRY_SYMBOLS:
                    continue
                if not liq_map:
                    continue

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

                # Liquidation zones for TP refinement
                liq_zones = sym_liq.get("liquidation_zones", {})

                side_backtest = _calc_side_backtest(broker.history, symbol)
                model_decision = _build_model_decision(sym_liq, side_backtest)
                if not model_decision.should_open:
                    continue
                open_side = model_decision.side
                trade_type = model_decision.trade_type
                model_meta = model_decision.metadata or {}
                model_conf = float(model_decision.confidence or sweep_conf or 0.0)
                market_fit_score = float(model_meta.get("market_fit_score", 0.0))

                if open_side not in ("buy", "sell"):
                    continue
                liq_tp_price, liq_sl_price, liq_zone_distance_pct = _extract_liq_targets(liq_zones, current_price, open_side)

                # ═══ SMART SL: Structural + OB + FVG ═══
                # Priority: 1) Sweep candle  2) M5 OB boundary  3) M5 FVG boundary  4) Fallback %
                ob_sl = None
                fvg_sl = None

                try:
                    # Find M5 Order Blocks that could provide structural SL
                    m5_obs = detect_order_blocks(m5_data, min_impulse=1.5, lookback=30)
                    if open_side == "buy":
                        # Find nearest bullish OB below price (support)
                        buy_obs = [ob for ob in m5_obs if ob.direction == Direction.BULLISH
                                   and not ob.mitigated and ob.low < current_price]
                        if buy_obs:
                            nearest = max(buy_obs, key=lambda ob: ob.low)
                            ob_sl = nearest.low * 0.998
                    else:
                        # Find nearest bearish OB above price (resistance)
                        sell_obs = [ob for ob in m5_obs if ob.direction == Direction.BEARISH
                                    and not ob.mitigated and ob.high > current_price]
                        if sell_obs:
                            nearest = min(sell_obs, key=lambda ob: ob.high)
                            ob_sl = nearest.high * 1.002
                except Exception:
                    pass

                try:
                    # Find M5 FVGs that could provide structural SL
                    m5_fvgs = detect_fvg(m5_data, lookback=30)
                    if open_side == "buy":
                        buy_fvgs = [f for f in m5_fvgs if f.direction == Direction.BULLISH
                                    and not f.filled and f.low < current_price]
                        if buy_fvgs:
                            nearest = max(buy_fvgs, key=lambda f: f.low)
                            fvg_sl = nearest.low * 0.998
                    else:
                        sell_fvgs = [f for f in m5_fvgs if f.direction == Direction.BEARISH
                                     and not f.filled and f.high > current_price]
                        if sell_fvgs:
                            nearest = min(sell_fvgs, key=lambda f: f.high)
                            fvg_sl = nearest.high * 1.002
                except Exception:
                    pass

                # SL selection: sweep candle > OB > FVG > fallback
                if open_side == "buy":
                    raw_sl = sweep_candle_low * 0.998 if sweep_candle_low else None
                    if raw_sl and raw_sl >= current_price:
                        raw_sl = None  # Invalid sweep SL
                    # Pick best structural SL (tightest valid one)
                    candidates = [s for s in [raw_sl, ob_sl, fvg_sl] if s and s < current_price]
                    if candidates:
                        open_sl = max(candidates)  # Tightest (closest to entry)
                    else:
                        open_sl = current_price * 0.997
                        safe_print(f"  [SL FIX] {symbol} BUY SL fallback to {open_sl:.4f}")
                else:
                    raw_sl = sweep_candle_high * 1.002 if sweep_candle_high else None
                    if raw_sl and raw_sl <= current_price:
                        raw_sl = None
                    candidates = [s for s in [raw_sl, ob_sl, fvg_sl] if s and s > current_price]
                    if candidates:
                        open_sl = min(candidates)  # Tightest
                    else:
                        open_sl = current_price * 1.003
                        safe_print(f"  [SL FIX] {symbol} SELL SL fallback to {open_sl:.4f}")

                # ═══ SMART TP: Swing Point > Counter-OB > Counter-FVG > 2:1 R:R ═══
                ob_tp = None
                fvg_tp = None

                try:
                    if open_side == "buy":
                        # TP at nearest bearish OB above (resistance)
                        sell_obs = [ob for ob in m5_obs if ob.direction == Direction.BEARISH
                                    and not ob.mitigated and ob.low > current_price]
                        if sell_obs:
                            ob_tp = min(sell_obs, key=lambda ob: ob.low).low
                        # TP at nearest bearish FVG above
                        sell_fvgs = [f for f in m5_fvgs if f.direction == Direction.BEARISH
                                     and not f.filled and f.high > current_price]
                        if sell_fvgs:
                            fvg_tp = min(sell_fvgs, key=lambda f: f.high).high
                    else:
                        # TP at nearest bullish OB below (support)
                        buy_obs = [ob for ob in m5_obs if ob.direction == Direction.BULLISH
                                   and not ob.mitigated and ob.high < current_price]
                        if buy_obs:
                            ob_tp = max(buy_obs, key=lambda ob: ob.high).high
                        buy_fvgs = [f for f in m5_fvgs if f.direction == Direction.BULLISH
                                    and not f.filled and f.low < current_price]
                        if buy_fvgs:
                            fvg_tp = max(buy_fvgs, key=lambda f: f.low).low
                except Exception:
                    pass

                # TP selection: swing point > OB > FVG > 2:1 R:R
                if open_side == "buy":
                    tp_candidates = [t for t in [swing_high, ob_tp, fvg_tp] if t and t > current_price]
                    if tp_candidates:
                        open_tp = min(tp_candidates)  # Nearest target
                    else:
                        open_tp = recalc_tp(current_price, open_sl, open_side)
                else:
                    tp_candidates = [t for t in [swing_low, ob_tp, fvg_tp] if t and t < current_price]
                    if tp_candidates:
                        open_tp = max(tp_candidates)  # Nearest target
                    else:
                        open_tp = recalc_tp(current_price, open_sl, open_side)

                # Heatmap refinement: prefer nearest liquidation target on profit side,
                # and tighten SL toward the nearest opposite-side liquidation level.
                if open_side == "buy":
                    if liq_tp_price and liq_tp_price > current_price:
                        open_tp = min(open_tp, liq_tp_price)
                    if liq_sl_price and liq_sl_price < current_price:
                        open_sl = max(open_sl, liq_sl_price * 0.999)
                else:
                    if liq_tp_price and liq_tp_price < current_price:
                        open_tp = max(open_tp, liq_tp_price)
                    if liq_sl_price and liq_sl_price > current_price:
                        open_sl = min(open_sl, liq_sl_price * 1.001)

                # Final sanity: TP on correct side
                if open_side == "buy" and open_tp <= current_price:
                    open_tp = recalc_tp(current_price, open_sl, open_side)
                elif open_side == "sell" and open_tp >= current_price:
                    open_tp = recalc_tp(current_price, open_sl, open_side)

                # R:R is logged for training data, never blocks entry
                tp_distance = abs(open_tp - current_price)
                sl_distance = abs(current_price - open_sl)
                calculated_rr = tp_distance / sl_distance if sl_distance > 0 else 0

                # Fixed $100 margin with smart leverage from structural SL
                sizing = calc_fixed_margin_position(FIXED_HEAVY_MARGIN_USD, current_price, open_sl, symbol=symbol)
                if not sizing:
                    safe_print(f"  [SIZE] {symbol} sizing failed (SL too close?)")
                    continue

                open_cost, open_lev, _ = sizing
                open_lev = apply_alpha_leverage_boost(open_lev, model_conf, symbol=symbol)

                if broker.balance < open_cost:
                    safe_print(f"  [BAL] {symbol}: ${broker.balance:.2f} < ${open_cost:.2f}")
                    continue

                safe_print(
                    f"  [EXEC] {symbol} {open_side.upper()} {trade_type} @{sweep_tf} "
                    f"lev={open_lev}x cost=${open_cost:.2f} "
                    f"SL={open_sl:.4f} TP={open_tp:.4f} "
                    f"trend={trend} wick={wick_ratio:.1f} "
                    f"model={BOT_MODEL_ACTIVE} conf={model_conf:.2f} fit={market_fit_score:.2f}"
                )

                position_meta = {
                    "model_name": BOT_MODEL_ACTIVE,
                    "model_confidence": model_conf,
                    "market_fit_score": market_fit_score,
                    "entry_reason": model_decision.reason,
                    "entry_rr": round(calculated_rr, 3),
                    "sweep_tf": sweep_tf,
                    "sweep_conf": sweep_conf,
                    "wick_ratio": wick_ratio,
                    "liq_tp_price": liq_tp_price,
                    "liq_sl_price": liq_sl_price,
                    "liq_zone_distance_pct": liq_zone_distance_pct,
                    "data_source": MARKET_DATA_SOURCE,
                }
                position_meta.update(model_meta)

                pos = broker.open_position(
                    symbol=symbol, side=open_side, price=current_price,
                    cost_usd=open_cost, leverage=open_lev,
                    sl=open_sl, tp=open_tp, tag=trade_type,
                    trend_ema=trend_emas.get(symbol),
                    meta=position_meta,
                )
                if pos:
                    opened_this_cycle += 1
                    trade_open_times.append(time.time())
                    append_jsonl(TRADE_FILE, {
                        "time": datetime.now().isoformat(), "symbol": symbol,
                        "action": open_side, "price": current_price,
                        "type": trade_type, "trend": trend,
                        "sweep_tf": sweep_tf,
                        "wick_ratio": wick_ratio, "sweep_conf": sweep_conf,
                        "entry_rr": round(calculated_rr, 2),
                        "model": BOT_MODEL_ACTIVE,
                        "model_confidence": round(model_conf, 4),
                        "market_fit_score": round(market_fit_score, 4),
                        "entry_reason": model_decision.reason,
                        "liq_tp_price": liq_tp_price,
                        "liq_sl_price": liq_sl_price,
                        "liq_zone_distance_pct": liq_zone_distance_pct,
                        "sl": open_sl, "tp": open_tp,
                    })
                    append_jsonl(TRAINING_FILE, {
                        "type": "open",
                        "timestamp": int(time.time() * 1000),
                        "symbol": symbol,
                        "side": open_side,
                        "price": current_price,
                        "sl": open_sl,
                        "tp": open_tp,
                        "leverage": open_lev,
                        "margin": open_cost,
                        "entry_rr": round(calculated_rr, 3),
                        "model": BOT_MODEL_ACTIVE,
                        "model_confidence": round(model_conf, 4),
                        "market_fit_score": round(market_fit_score, 4),
                        "entry_reason": model_decision.reason,
                        "sweep_tf": sweep_tf,
                        "sweep_conf": sweep_conf,
                        "wick_ratio": wick_ratio,
                        "liq_tp_price": liq_tp_price,
                        "liq_sl_price": liq_sl_price,
                        "liq_zone_distance_pct": liq_zone_distance_pct,
                    })

            # Export State
            positions_export = [
                {
                    "symbol": p.symbol, "side": p.side, "size": p.size,
                    "entryPrice": p.entry_price, "unrealizedPL": p.pnl,
                    "leverage": p.leverage, "pyramid_count": getattr(p, 'pyramid_count', 0),
                    "exit_mode": p.exit_mode, "tag": p.tag,
                    "model_name": getattr(p, 'model_name', ''),
                    "model_confidence": getattr(p, 'model_confidence', 0.0),
                    "market_fit_score": getattr(p, 'market_fit_score', 0.0),
                    "entry_reason": getattr(p, 'entry_reason', ''),
                    "entry_rr": getattr(p, 'entry_rr', 0.0),
                    "sweep_tf": getattr(p, 'sweep_tf', ''),
                    "sweep_conf": getattr(p, 'sweep_conf', 0.0),
                    "wick_ratio": getattr(p, 'wick_ratio', 0.0),
                    "liq_tp_price": getattr(p, 'liq_tp_price', 0.0),
                    "liq_sl_price": getattr(p, 'liq_sl_price', 0.0),
                    "liq_zone_distance_pct": getattr(p, 'liq_zone_distance_pct', 0.0),
                    "max_rr_achieved": getattr(p, 'max_rr_achieved', 0.0),
                    "max_favorable_excursion": getattr(p, 'max_favorable_excursion', 0.0),
                    "max_adverse_excursion": getattr(p, 'max_adverse_excursion', 0.0)
                }
                for p in broker.positions
            ]

            now_ts = time.time()
            while trade_open_times and now_ts - trade_open_times[0] > WINDOW_SECONDS:
                trade_open_times.popleft()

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
                "opened_this_cycle": opened_this_cycle,
                "trades_last_15m": len(trade_open_times),
                "target_trades_per_15m": MIN_TRADES_PER_15M,
                "active_model": BOT_MODEL_ACTIVE,
                "supported_models": list(SUPPORTED_MODELS),
                "market_data_source": MARKET_DATA_SOURCE,
                "disable_entry_symbols": sorted(DISABLE_ENTRY_SYMBOLS),
                "mandatory_wick_entry": MANDATORY_WICK_ENTRY,
                "mandatory_wick_ratio": MANDATORY_WICK_RATIO,
                "model_min_market_fit": MODEL_MIN_MARKET_FIT,
                "generation": generation_number,
                "cumulative_trades": cumulative_trades + len(broker.history),
                "cumulative_pnl": round(cumulative_pnl + sum(h.get("pnl", 0) if isinstance(h, dict) else getattr(h, "pnl", 0) for h in broker.history), 2),
            }

            # Generation death replaced by auto-refill at top of cycle (no manual death needed)

            safe_json_write(STATE_FILE, state)
            time.sleep(CYCLE_SLEEP_SECONDS)

        except KeyboardInterrupt:
            break
        except Exception as e:
            safe_print(f"Loop error: {e}")
            time.sleep(5)

if __name__ == "__main__":
    run_bot_loop()
