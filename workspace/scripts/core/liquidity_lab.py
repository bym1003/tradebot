"""
Liquidity Lab v3 -- Multi-Timeframe Structure-Aware Radar
Standalone process: pure observation, NO trading.

Scans THREE timeframes per symbol: 5m / 15m / 4h
Each TF independently detects:
  1. Fractal Swing Points (3-bar)
  2. Market Trend (HH+HL / LL+LH / SIDEWAYS)
  3. Liquidity Pools (HH/LL)
  4. Pool Classification (MAJOR / MINOR)
  5. Sweep Detection (wick rejection + volume)
  6. Invalidation Levels (sweep candle high/low)

Output:
  logs/liquidity_map.json       -- atomic overwrite every 15s
  logs/liquidity_history.jsonl  -- append sweep events
"""

import json
import os
import sys
import time
import tempfile
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))

from workspace.scripts.utils.bitget_client import BitgetClient
from workspace.scripts.utils.load_env import load_dotenv

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

load_dotenv()

# --- Configuration ---
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT", "XRPUSDT"]
# Bitget Futures valid: 1m,3m,5m,15m,30m,1H,4H,6H,12H,1D,1W,1M
TIMEFRAMES = ["1m", "3m", "5m", "15m", "30m", "1H", "4H", "12H", "1D"]
CANDLE_LIMIT = 200
CYCLE_INTERVAL = 15                     # Seconds between scans

# Per-timeframe pool lookback
POOL_LOOKBACK_MAP = {
    "1m":  50,     # 50 x 1min  = ~50 min  (micro scalp)
    "3m":  50,     # 50 x 3min  = ~2.5 hrs
    "5m":  50,     # 50 x 5min  = ~4 hrs
    "15m": 50,     # 50 x 15min = ~12 hrs
    "30m": 50,     # 50 x 30min = ~25 hrs
    "1H":  50,     # 50 x 1hr   = ~2 days
    "4H":  50,     # 50 x 4hr   = ~8 days
    "12H": 50,     # 50 x 12hr  = ~25 days
    "1D":  50,     # 50 x 1day  = ~50 days
}
VOLUME_MA_PERIOD = 20

# --- Hyper-Aggressive Filters ---
VOLUME_SPIKE_RATIO = 1.0      # Average volume = sufficient
WICK_BODY_RATIO = 0.6          # Wick 60% of body = valid rejection
SWEEP_ACTIVE_BARS = 12

# --- Structure Analysis ---
FRACTAL_LEFT = 1               # 3-bar fractal (fast)
FRACTAL_RIGHT = 1
MAJOR_POOL_PROXIMITY_PCT = 0.003  # 0.3%

LOG_DIR = os.path.join(
    os.path.dirname(__file__), '..', '..', 'runs',
    '2026-02-12T15-43-57Z-train01', 'logs'
)
MAP_FILE = os.path.join(LOG_DIR, "liquidity_map.json")
HISTORY_FILE = os.path.join(LOG_DIR, "liquidity_history.jsonl")
os.makedirs(LOG_DIR, exist_ok=True)


def safe_print(msg):
    try:
        print(msg)
    except Exception:
        pass


def clean_candles(raw_data):
    """Parse Bitget candle API response into sorted dicts."""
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


# === STRUCTURE ANALYSIS ===

def detect_fractal_swing_points(candles, left_bars=FRACTAL_LEFT, right_bars=FRACTAL_RIGHT):
    """Detect fractal swing highs and lows.
    Returns: (swing_highs, swing_lows) -- each a list of {index, price, ts}
    """
    swing_highs = []
    swing_lows = []
    if len(candles) < left_bars + right_bars + 1:
        return swing_highs, swing_lows

    for i in range(left_bars, len(candles) - right_bars):
        high_i = candles[i]["high"]
        low_i = candles[i]["low"]

        is_sh = True
        for j in range(i - left_bars, i):
            if candles[j]["high"] >= high_i:
                is_sh = False
                break
        if is_sh:
            for j in range(i + 1, i + right_bars + 1):
                if candles[j]["high"] >= high_i:
                    is_sh = False
                    break
        if is_sh:
            swing_highs.append({"index": i, "price": high_i, "ts": candles[i]["ts"]})

        is_sl = True
        for j in range(i - left_bars, i):
            if candles[j]["low"] <= low_i:
                is_sl = False
                break
        if is_sl:
            for j in range(i + 1, i + right_bars + 1):
                if candles[j]["low"] <= low_i:
                    is_sl = False
                    break
        if is_sl:
            swing_lows.append({"index": i, "price": low_i, "ts": candles[i]["ts"]})

    return swing_highs, swing_lows


def determine_market_trend(swing_highs, swing_lows):
    """BULLISH: HH+HL | BEARISH: LL+LH | SIDEWAYS: mixed
    Returns: (trend, swing_high_value, swing_low_value)
    """
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        sh_val = swing_highs[-1]["price"] if swing_highs else None
        sl_val = swing_lows[-1]["price"] if swing_lows else None
        return "SIDEWAYS", sh_val, sl_val

    sh1, sh2 = swing_highs[-2], swing_highs[-1]
    sl1, sl2 = swing_lows[-2], swing_lows[-1]

    hh = sh2["price"] > sh1["price"]
    hl = sl2["price"] > sl1["price"]
    lh = sh2["price"] < sh1["price"]
    ll = sl2["price"] < sl1["price"]

    if hh and hl:
        trend = "BULLISH"
    elif ll and lh:
        trend = "BEARISH"
    else:
        trend = "SIDEWAYS"

    return trend, sh2["price"], sl2["price"]


def classify_pool_type(pool_level, swing_highs, swing_lows, proximity_pct=MAJOR_POOL_PROXIMITY_PCT):
    """MAJOR_POOL if near a fractal swing point, else MINOR_POOL."""
    for sh in swing_highs[-6:]:
        if sh["price"] > 0 and abs(pool_level - sh["price"]) / sh["price"] <= proximity_pct:
            return "MAJOR_POOL"
    for sl in swing_lows[-6:]:
        if sl["price"] > 0 and abs(pool_level - sl["price"]) / sl["price"] <= proximity_pct:
            return "MAJOR_POOL"
    return "MINOR_POOL"


# === CORE DETECTION ===

def find_liquidity_pools(candles, lookback):
    """Find HH/LL of last `lookback` candles = liquidity pool levels."""
    window = candles[-lookback:]
    pool_up = max(c["high"] for c in window)
    pool_down = min(c["low"] for c in window)
    mid = (pool_up + pool_down) / 2
    range_pct = ((pool_up - pool_down) / mid * 100) if mid > 0 else 0
    return {
        "pool_up": pool_up,
        "pool_down": pool_down,
        "pool_range_pct": round(range_pct, 2),
    }


def calc_volume_ma(candles, period=VOLUME_MA_PERIOD):
    """SMA of volume over last `period` candles."""
    if len(candles) < period:
        return None
    vols = [c["vol"] for c in candles[-period:]]
    return sum(vols) / len(vols)


def _find_nearest_level(price, swing_points, fallback):
    """Find the nearest swing point to a price, or use fallback."""
    best = fallback
    best_dist = abs(price - fallback) if fallback else float('inf')
    for sp in swing_points[-10:]:
        d = abs(price - sp["price"])
        if d < best_dist:
            best_dist = d
            best = sp["price"]
    return best


def detect_sweeps(candles, pool_up, pool_down, vol_ma, swing_highs=None, swing_lows=None):
    """Detect wick rejection signals in recent candles.

    v3: Pure wick-based detection. NO pool breakthrough required.
    A long lower wick (>30% of candle range) = BUY signal.
    A long upper wick (>30% of candle range) = SELL signal.
    """
    if swing_highs is None:
        swing_highs = []
    if swing_lows is None:
        swing_lows = []

    sweeps = []
    check_range = min(5, len(candles) - 1)
    vol_ma_safe = vol_ma if vol_ma and vol_ma > 0 else 1

    for bars_ago in range(check_range):
        idx = -(bars_ago + 1)
        c = candles[idx]
        candle_range = c["high"] - c["low"]
        if candle_range <= 0:
            continue

        vol_ratio = c["vol"] / vol_ma_safe
        lower_wick = min(c["open"], c["close"]) - c["low"]
        upper_wick = c["high"] - max(c["open"], c["close"])
        lower_pct = lower_wick / candle_range
        upper_pct = upper_wick / candle_range

        # LONG WICK DOWN → BUY signal (lower wick > 30% of candle)
        if lower_pct >= 0.30:
            nearest = _find_nearest_level(c["low"], swing_lows, pool_down)
            confidence = _calc_sweep_confidence(
                lower_pct, vol_ratio, c, nearest, "DOWN"
            )
            sweeps.append({
                "direction": "DOWN",
                "suggested_side": "buy",
                "sweep_price": round(c["low"], 6),
                "close_price": round(c["close"], 6),
                "pool_level": round(nearest, 6) if nearest else round(c["low"], 6),
                "volume": round(c["vol"], 2),
                "vol_ratio": round(vol_ratio, 2),
                "wick_ratio": round(lower_pct, 3),
                "confidence": round(confidence, 2),
                "timestamp": c["ts"],
                "bars_ago": bars_ago,
                "sweep_candle_high": round(c["high"], 6),
                "sweep_candle_low": round(c["low"], 6),
            })

        # LONG WICK UP → SELL signal (upper wick > 30% of candle)
        if upper_pct >= 0.30:
            nearest = _find_nearest_level(c["high"], swing_highs, pool_up)
            confidence = _calc_sweep_confidence(
                upper_pct, vol_ratio, c, nearest, "UP"
            )
            sweeps.append({
                "direction": "UP",
                "suggested_side": "sell",
                "sweep_price": round(c["high"], 6),
                "close_price": round(c["close"], 6),
                "pool_level": round(nearest, 6) if nearest else round(c["high"], 6),
                "volume": round(c["vol"], 2),
                "vol_ratio": round(vol_ratio, 2),
                "wick_ratio": round(upper_pct, 3),
                "confidence": round(confidence, 2),
                "timestamp": c["ts"],
                "bars_ago": bars_ago,
                "sweep_candle_high": round(c["high"], 6),
                "sweep_candle_low": round(c["low"], 6),
            })

    return sweeps


def _calc_sweep_confidence(wick_ratio, vol_ratio, candle, pool_level, direction):
    """Calculate sweep confidence score 0.0 - 1.0."""
    conf = 0.0
    conf += min(0.35, wick_ratio * 0.5)
    if vol_ratio >= 2.0:
        conf += 0.30
    elif vol_ratio >= 1.5:
        conf += 0.20
    elif vol_ratio >= 1.0:
        conf += 0.10
    candle_range = candle["high"] - candle["low"]
    if candle_range > 0:
        if direction == "DOWN":
            body_pos = (candle["close"] - candle["low"]) / candle_range
        else:
            body_pos = (candle["high"] - candle["close"]) / candle_range
        conf += min(0.20, body_pos * 0.25)
    conf += 0.15
    return min(1.0, conf)


def append_jsonl(path, record):
    try:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
    except Exception:
        pass


def analyze_timeframe(client, symbol, tf, pool_lookback):
    """Run full analysis pipeline for ONE symbol + ONE timeframe.
    Returns a dict with all structure data, or None on error.
    """
    try:
        raw = client.get_candles(symbol, tf, CANDLE_LIMIT)
        candles = clean_candles(raw)

        if len(candles) < pool_lookback:
            return {
                "status": "NO_DATA", "price": None,
                "pool_up": None, "pool_down": None,
                "pool_range_pct": None, "pool_up_type": None,
                "pool_down_type": None, "trend": "SIDEWAYS",
                "swing_high": None, "swing_low": None,
                "sweeps": [], "active_sweep": None,
            }

        # 1. Pools
        pools = find_liquidity_pools(candles, pool_lookback)
        vol_ma = calc_volume_ma(candles, VOLUME_MA_PERIOD)

        # 2. Fractals + Trend
        swing_highs, swing_lows = detect_fractal_swing_points(candles)
        trend, swing_high_val, swing_low_val = determine_market_trend(swing_highs, swing_lows)

        # 3. Pool classification
        pool_up_type = classify_pool_type(pools["pool_up"], swing_highs, swing_lows)
        pool_down_type = classify_pool_type(pools["pool_down"], swing_highs, swing_lows)

        # 4. Sweeps
        sweeps = detect_sweeps(candles, pools["pool_up"], pools["pool_down"], vol_ma, swing_highs, swing_lows)

        # 5. Best active sweep
        active_sweep = None
        if sweeps:
            best = max(sweeps, key=lambda s: s["confidence"])
            active_sweep = {
                "direction": best["direction"],
                "suggested_side": best["suggested_side"],
                "sweep_price": best["sweep_price"],
                "confidence": best["confidence"],
                "vol_ratio": best["vol_ratio"],
                "wick_ratio": best["wick_ratio"],
                "timestamp": best["timestamp"],
                "sweep_candle_high": best["sweep_candle_high"],
                "sweep_candle_low": best["sweep_candle_low"],
            }

        last_price = candles[-1]["close"]
        has_sweep = active_sweep is not None

        return {
            "status": "SWEEP_DETECTED" if has_sweep else "MONITORING",
            "price": round(last_price, 6),
            "pool_up": round(pools["pool_up"], 6),
            "pool_down": round(pools["pool_down"], 6),
            "pool_range_pct": pools["pool_range_pct"],
            "pool_up_type": pool_up_type,
            "pool_down_type": pool_down_type,
            "trend": trend,
            "swing_high": round(swing_high_val, 6) if swing_high_val else None,
            "swing_low": round(swing_low_val, 6) if swing_low_val else None,
            "sweeps": sweeps,
            "active_sweep": active_sweep,
        }
    except Exception as e:
        return {
            "status": "ERROR", "price": None,
            "pool_up": None, "pool_down": None,
            "pool_range_pct": None, "pool_up_type": None,
            "pool_down_type": None, "trend": "SIDEWAYS",
            "swing_high": None, "swing_low": None,
            "sweeps": [], "active_sweep": None,
            "error": str(e),
        }


# === Main Loop ===

def main():
    safe_print("=" * 70)
    safe_print("  LIQUIDITY LAB v3 -- Multi-TF Structure Radar")
    safe_print(f"  Symbols:    {', '.join(SYMBOLS)}")
    safe_print(f"  Timeframes: {', '.join(TIMEFRAMES)}")
    safe_print(f"  Fractal:    {FRACTAL_LEFT+FRACTAL_RIGHT+1}-bar | Wick > Body x {WICK_BODY_RATIO}")
    safe_print(f"  Volume:     >= {VOLUME_SPIKE_RATIO}x MA | Cycle: {CYCLE_INTERVAL}s")
    safe_print("=" * 70)

    client = BitgetClient()

    while True:
        try:
            status = {
                "last_update": datetime.now().strftime("%H:%M:%S"),
                "last_update_iso": datetime.now().isoformat(),
                "symbols": {},
                "sweep_alerts": [],
            }

            for symbol in SYMBOLS:
                sym_data = {"timeframes": {}, "price": None}

                for tf in TIMEFRAMES:
                    pool_lookback = POOL_LOOKBACK_MAP.get(tf, 50)
                    tf_result = analyze_timeframe(client, symbol, tf, pool_lookback)
                    sym_data["timeframes"][tf] = tf_result

                    # Use 15m price as canonical price
                    if tf == "15m" and tf_result.get("price"):
                        sym_data["price"] = tf_result["price"]

                    # Log sweep alerts per TF
                    if tf_result.get("active_sweep"):
                        sweep = tf_result["active_sweep"]
                        alert = {
                            "time": datetime.now().isoformat(),
                            "symbol": symbol,
                            "timeframe": tf,
                            "direction": sweep["direction"],
                            "suggested_side": sweep["suggested_side"],
                            "sweep_price": sweep["sweep_price"],
                            "confidence": sweep["confidence"],
                            "vol_ratio": sweep["vol_ratio"],
                            "wick_ratio": sweep["wick_ratio"],
                            "sweep_candle_high": sweep["sweep_candle_high"],
                            "sweep_candle_low": sweep["sweep_candle_low"],
                            "trend": tf_result.get("trend", "SIDEWAYS"),
                            "pool_type": tf_result.get("pool_up_type") if sweep["direction"] == "UP" else tf_result.get("pool_down_type"),
                            "price": tf_result.get("price"),
                        }
                        status["sweep_alerts"].append(alert)
                        append_jsonl(HISTORY_FILE, alert)

                # Determine best active sweep across ALL timeframes
                # Priority: higher TF signals are more reliable
                best_sweep = None
                best_tf = None
                best_trend = "SIDEWAYS"
                tf_priority = {"4h": 3, "15m": 2, "5m": 1}

                for tf in TIMEFRAMES:
                    tf_data = sym_data["timeframes"].get(tf, {})
                    sweep = tf_data.get("active_sweep")
                    if sweep:
                        # Pick highest priority TF with a sweep; if same priority, highest confidence
                        if best_sweep is None:
                            best_sweep = sweep
                            best_tf = tf
                            best_trend = tf_data.get("trend", "SIDEWAYS")
                        else:
                            cur_prio = tf_priority.get(tf, 0)
                            best_prio = tf_priority.get(best_tf, 0)
                            if cur_prio > best_prio or (cur_prio == best_prio and sweep["confidence"] > best_sweep["confidence"]):
                                best_sweep = sweep
                                best_tf = tf
                                best_trend = tf_data.get("trend", "SIDEWAYS")

                # === LIQUIDATION ZONE ESTIMATION ===
                # Use swing points across TFs to estimate where stop-losses cluster
                liq_zones = {"long_liq_levels": [], "short_liq_levels": [], "high_density_zone": None}
                try:
                    for lz_tf in ["15m", "4H", "1H"]:
                        lz_data = sym_data["timeframes"].get(lz_tf, {})
                        sw_low = lz_data.get("swing_low")
                        sw_high = lz_data.get("swing_high")
                        if sw_low:
                            # Long liquidation: below recent swing lows (where long SLs cluster)
                            for pct in [0.005, 0.01, 0.02]:
                                liq_zones["long_liq_levels"].append(round(sw_low * (1 - pct), 6))
                        if sw_high:
                            # Short liquidation: above recent swing highs (where short SLs cluster)
                            for pct in [0.005, 0.01, 0.02]:
                                liq_zones["short_liq_levels"].append(round(sw_high * (1 + pct), 6))

                    # Deduplicate and sort
                    liq_zones["long_liq_levels"] = sorted(set(liq_zones["long_liq_levels"]), reverse=True)[:5]
                    liq_zones["short_liq_levels"] = sorted(set(liq_zones["short_liq_levels"]))[:5]

                    # High density zone: where multiple liq levels cluster
                    all_levels = liq_zones["long_liq_levels"] + liq_zones["short_liq_levels"]
                    if len(all_levels) >= 2:
                        # Find the tightest pair of levels
                        sorted_levels = sorted(all_levels)
                        min_gap = float('inf')
                        best_pair = None
                        for i in range(len(sorted_levels) - 1):
                            gap = sorted_levels[i+1] - sorted_levels[i]
                            if gap < min_gap:
                                min_gap = gap
                                best_pair = (sorted_levels[i], sorted_levels[i+1])
                        if best_pair:
                            liq_zones["high_density_zone"] = {
                                "low": best_pair[0],
                                "high": best_pair[1],
                                "type": "long_liq" if best_pair[0] in liq_zones["long_liq_levels"] else "short_liq"
                            }
                except Exception:
                    pass

                # Build flat top-level fields for backward compatibility with trade_bot
                any_sweep = best_sweep is not None
                tf_15m = sym_data["timeframes"].get("15m", {})

                status["symbols"][symbol] = {
                    # Top-level flat fields (trade_bot reads these)
                    "status": "SWEEP_DETECTED" if any_sweep else "MONITORING",
                    "price": sym_data["price"] or tf_15m.get("price"),
                    "pool_up": tf_15m.get("pool_up"),
                    "pool_down": tf_15m.get("pool_down"),
                    "pool_range_pct": tf_15m.get("pool_range_pct"),
                    "pool_up_type": tf_15m.get("pool_up_type"),
                    "pool_down_type": tf_15m.get("pool_down_type"),
                    "trend": tf_15m.get("trend", "SIDEWAYS"),
                    "swing_high": tf_15m.get("swing_high"),
                    "swing_low": tf_15m.get("swing_low"),
                    "sweeps": tf_15m.get("sweeps", []),
                    "active_sweep": best_sweep,
                    # NEW: best sweep source TF
                    "active_sweep_tf": best_tf,
                    "active_sweep_trend": best_trend,
                    # NEW: per-TF detailed data
                    "timeframes": sym_data["timeframes"],
                    # NEW: liquidation zone estimates
                    "liquidation_zones": liq_zones,
                }

                # Console output
                sweep_tfs = [tf for tf in TIMEFRAMES if sym_data["timeframes"].get(tf, {}).get("active_sweep")]
                trends_str = "/".join(
                    sym_data["timeframes"].get(tf, {}).get("trend", "?")[:1]
                    for tf in TIMEFRAMES
                )
                icon = "***" if any_sweep else "   "
                sweep_info = f"SWEEP@{best_tf}" if any_sweep else ""
                safe_print(
                    f"  {icon} {symbol:10s} trend={trends_str} "
                    f"sweeps=[{','.join(sweep_tfs)}] {sweep_info}"
                )

            # Atomic write
            try:
                fd, tmp_path = tempfile.mkstemp(dir=LOG_DIR, suffix=".tmp", prefix="liq_")
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    json.dump(status, f, indent=2, ensure_ascii=False)
                if os.path.exists(MAP_FILE):
                    os.remove(MAP_FILE)
                os.rename(tmp_path, MAP_FILE)
            except Exception as e:
                safe_print(f"  Save error: {e}")

            sweep_count = sum(
                1 for s in status["symbols"].values() if s.get("status") == "SWEEP_DETECTED"
            )
            safe_print(
                f"  [{datetime.now().strftime('%H:%M:%S')}] "
                f"-> liquidity_map.json | sweeps: {sweep_count}/{len(SYMBOLS)} | "
                f"TFs: {'/'.join(TIMEFRAMES)}"
            )
            safe_print("-" * 70)

        except Exception as loop_err:
            safe_print(f"  LOOP ERROR: {loop_err}")

        time.sleep(CYCLE_INTERVAL)


if __name__ == "__main__":
    main()
