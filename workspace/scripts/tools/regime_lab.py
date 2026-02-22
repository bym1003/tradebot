"""
Market Regime Lab v2 — Noise Filter + Anti-Manipulation Sidecar
Standalone process: pure observation, NO trading.

Triple Filter:
  1. Choppiness Index (CHOP) — measures directionality
  2. Efficiency Ratio (ER)   — measures signal vs noise
  3. ADX                     — measures trend strength

Anti-Manipulation (Whale Defense):
  4. Stop Hunt Detection     — huge wicks near recent lows/highs
  5. Volume Anomaly          — big price move with low relative volume = FAKE_MOVE

Output:
  logs/lab_state.json       — atomic overwrite every 15s
  logs/lab_history.jsonl    — append danger signals
"""

import json
import math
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

# ─── Configuration ───
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "SUIUSDT", "XRPUSDT"]
TIMEFRAME = "15m"
CANDLE_LIMIT = 200
CYCLE_INTERVAL = 15  # seconds

# Triple Filter thresholds
CHOP_THRESHOLD = 61.8
ER_THRESHOLD = 0.25
ADX_THRESHOLD = 20

# Anti-Manipulation thresholds
WICK_RATIO_THRESHOLD = 0.60    # Wick > 60% of range = suspicious
VOLUME_ANOMALY_RATIO = 0.80    # Volume < 80% of avg = thin
PRICE_CHANGE_THRESHOLD = 0.01  # 1% price move threshold for fake move detection
LOOKBACK_BARS = 20             # Bars to look back for recent lows/highs

LOG_DIR = os.path.join(
    os.path.dirname(__file__), '..', '..', 'runs',
    '2026-02-12T15-43-57Z-train01', 'logs'
)
STATUS_FILE = os.path.join(LOG_DIR, "lab_state.json")
HISTORY_FILE = os.path.join(LOG_DIR, "lab_history.jsonl")
os.makedirs(LOG_DIR, exist_ok=True)


def safe_print(msg):
    try:
        print(msg)
    except Exception:
        pass


# ─── Indicator Math ───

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


def calc_choppiness_index(candles, period=14):
    if len(candles) < period + 1:
        return None
    window = candles[-(period + 1):]
    atr_sum = 0.0
    for i in range(1, len(window)):
        high = window[i]["high"]
        low = window[i]["low"]
        prev_close = window[i - 1]["close"]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        atr_sum += tr
    highs = [c["high"] for c in window[1:]]
    lows = [c["low"] for c in window[1:]]
    hh, ll = max(highs), min(lows)
    hl_range = hh - ll
    if hl_range <= 0 or atr_sum <= 0:
        return 50.0
    chop = 100.0 * math.log10(atr_sum / hl_range) / math.log10(period)
    return max(0.0, min(100.0, chop))


def calc_efficiency_ratio(candles, period=10):
    if len(candles) < period + 1:
        return None
    window = candles[-(period + 1):]
    direction = abs(window[-1]["close"] - window[0]["close"])
    volatility = sum(abs(window[i]["close"] - window[i - 1]["close"]) for i in range(1, len(window)))
    if volatility == 0:
        return 0.0
    return max(0.0, min(1.0, direction / volatility))


def calc_adx(candles, period=14):
    if len(candles) < period * 2 + 1:
        return None
    plus_dm_list, minus_dm_list, tr_list = [], [], []
    for i in range(1, len(candles)):
        h, l = candles[i]["high"], candles[i]["low"]
        ph, pl, pc = candles[i-1]["high"], candles[i-1]["low"], candles[i-1]["close"]
        tr_list.append(max(h - l, abs(h - pc), abs(l - pc)))
        up, dn = h - ph, pl - l
        plus_dm_list.append(up if (up > dn and up > 0) else 0.0)
        minus_dm_list.append(dn if (dn > up and dn > 0) else 0.0)
    if len(tr_list) < period * 2:
        return None
    s_tr = sum(tr_list[:period])
    s_p = sum(plus_dm_list[:period])
    s_m = sum(minus_dm_list[:period])
    dx_list = []
    for i in range(period, len(tr_list)):
        s_tr = s_tr - s_tr / period + tr_list[i]
        s_p = s_p - s_p / period + plus_dm_list[i]
        s_m = s_m - s_m / period + minus_dm_list[i]
        p_di = 100.0 * s_p / s_tr if s_tr else 0
        m_di = 100.0 * s_m / s_tr if s_tr else 0
        di_sum = p_di + m_di
        dx_list.append(100.0 * abs(p_di - m_di) / di_sum if di_sum else 0)
    if len(dx_list) < period:
        return None
    adx = sum(dx_list[:period]) / period
    for dx in dx_list[period:]:
        adx = (adx * (period - 1) + dx) / period
    return max(0.0, min(100.0, adx))


def decide_regime(chop, er, adx):
    if chop is None or er is None or adx is None:
        return "UNKNOWN"
    if chop < CHOP_THRESHOLD and er > ER_THRESHOLD and adx > ADX_THRESHOLD:
        return "CLEAN"
    return "NOISE"


# ─── Anti-Manipulation Detection ───

def detect_stop_hunt(candles, lookback=LOOKBACK_BARS):
    """Detect stop hunt: latest candle has huge lower/upper wick near recent extremes."""
    if len(candles) < lookback + 1:
        return None

    last = candles[-1]
    body_top = max(last["open"], last["close"])
    body_bot = min(last["open"], last["close"])
    full_range = last["high"] - last["low"]

    if full_range <= 0:
        return None

    lower_wick = body_bot - last["low"]
    upper_wick = last["high"] - body_top
    lower_wick_ratio = lower_wick / full_range
    upper_wick_ratio = upper_wick / full_range

    # Find recent low/high from lookback window (exclude last bar)
    window = candles[-(lookback + 1):-1]
    recent_low = min(c["low"] for c in window)
    recent_high = max(c["high"] for c in window)

    alerts = []

    # Bearish stop hunt: price dipped below recent low with huge lower wick then recovered
    if lower_wick_ratio > WICK_RATIO_THRESHOLD and last["low"] <= recent_low:
        alerts.append({
            "type": "STOP_HUNT",
            "direction": "BEAR_TRAP",
            "wick_ratio": round(lower_wick_ratio * 100, 1),
            "low": last["low"],
            "recent_low": recent_low,
            "detail": f"Lower wick {lower_wick_ratio*100:.0f}% swept low {recent_low:.4f}",
        })

    # Bullish stop hunt: price spiked above recent high with huge upper wick then reversed
    if upper_wick_ratio > WICK_RATIO_THRESHOLD and last["high"] >= recent_high:
        alerts.append({
            "type": "STOP_HUNT",
            "direction": "BULL_TRAP",
            "wick_ratio": round(upper_wick_ratio * 100, 1),
            "high": last["high"],
            "recent_high": recent_high,
            "detail": f"Upper wick {upper_wick_ratio*100:.0f}% swept high {recent_high:.4f}",
        })

    return alerts if alerts else None


def detect_volume_anomaly(candles, lookback=LOOKBACK_BARS):
    """Detect fake move: big price change but abnormally low volume."""
    if len(candles) < lookback + 1:
        return None

    last = candles[-1]
    price_change = abs(last["close"] - last["open"]) / last["open"] if last["open"] > 0 else 0

    # Average volume of lookback window (exclude last bar)
    window = candles[-(lookback + 1):-1]
    avg_vol = sum(c["vol"] for c in window) / len(window) if window else 0

    if avg_vol <= 0:
        return None

    vol_ratio = last["vol"] / avg_vol

    if price_change > PRICE_CHANGE_THRESHOLD and vol_ratio < VOLUME_ANOMALY_RATIO:
        return {
            "type": "FAKE_MOVE",
            "price_change_pct": round(price_change * 100, 2),
            "vol_ratio": round(vol_ratio, 3),
            "avg_vol": round(avg_vol, 0),
            "current_vol": round(last["vol"], 0),
            "detail": f"Price moved {price_change*100:.1f}% but vol only {vol_ratio:.1%} of avg",
        }
    return None


def append_jsonl(filepath, record):
    try:
        with open(filepath, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
    except Exception:
        pass


# ─── Main Loop ───

def main():
    safe_print("=" * 60)
    safe_print("  MARKET REGIME LAB v2 — Noise + Whale Defense")
    safe_print(f"  Symbols: {', '.join(SYMBOLS)}")
    safe_print(f"  Filter:  CHOP<{CHOP_THRESHOLD} | ER>{ER_THRESHOLD} | ADX>{ADX_THRESHOLD}")
    safe_print(f"  Whale:   Wick>{WICK_RATIO_THRESHOLD*100:.0f}% | FakeMove>{PRICE_CHANGE_THRESHOLD*100:.0f}%@Vol<{VOLUME_ANOMALY_RATIO*100:.0f}%")
    safe_print(f"  Cycle:   {CYCLE_INTERVAL}s")
    safe_print("=" * 60)

    client = BitgetClient()

    while True:
        try:
            status = {
                "last_update": datetime.now().strftime("%H:%M:%S"),
                "last_update_iso": datetime.now().isoformat(),
                "symbols": {},
                "danger_signals": [],
            }

            for symbol in SYMBOLS:
                try:
                    raw = client.get_candles(symbol, TIMEFRAME, CANDLE_LIMIT)
                    candles = clean_candles(raw)

                    if len(candles) < 50:
                        status["symbols"][symbol] = {
                            "status": "NO_DATA",
                            "chop": None, "er": None, "adx": None,
                            "manipulation": [],
                        }
                        continue

                    # Triple Filter
                    chop = calc_choppiness_index(candles, 14)
                    er = calc_efficiency_ratio(candles, 10)
                    adx = calc_adx(candles, 14)
                    regime = decide_regime(chop, er, adx)

                    # Anti-Manipulation
                    manip_alerts = []
                    stop_hunts = detect_stop_hunt(candles)
                    if stop_hunts:
                        manip_alerts.extend(stop_hunts)
                    fake_move = detect_volume_anomaly(candles)
                    if fake_move:
                        manip_alerts.append(fake_move)

                    # Decide final status
                    final_status = regime
                    if manip_alerts:
                        alert_types = [a["type"] for a in manip_alerts]
                        if "STOP_HUNT" in alert_types:
                            final_status = "STOP_HUNT_RISK"
                        elif "FAKE_MOVE" in alert_types:
                            final_status = "FAKE_MOVE"

                    sym_data = {
                        "status": final_status,
                        "regime": regime,
                        "chop": round(chop, 2) if chop is not None else None,
                        "er": round(er, 4) if er is not None else None,
                        "adx": round(adx, 2) if adx is not None else None,
                        "price": candles[-1]["close"],
                        "manipulation": manip_alerts,
                    }
                    status["symbols"][symbol] = sym_data

                    # Log danger signals to history
                    if manip_alerts:
                        for alert in manip_alerts:
                            danger_record = {
                                "time": datetime.now().isoformat(),
                                "symbol": symbol,
                                "price": candles[-1]["close"],
                                **alert,
                            }
                            status["danger_signals"].append(danger_record)
                            append_jsonl(HISTORY_FILE, danger_record)

                    # Console output
                    icons = {"CLEAN": "OK", "NOISE": "!!", "STOP_HUNT_RISK": "SH", "FAKE_MOVE": "FM", "UNKNOWN": "??"}
                    icon = icons.get(final_status, "??")
                    manip_str = ""
                    if manip_alerts:
                        manip_str = " | " + " ".join(f"[{a['type']}]" for a in manip_alerts)
                    safe_print(
                        f"  [{icon}] {symbol:10s} {final_status:16s} "
                        f"CHOP={chop:.1f}  ER={er:.3f}  ADX={adx:.1f}{manip_str}"
                    )

                except Exception as e:
                    status["symbols"][symbol] = {
                        "status": "ERROR",
                        "chop": None, "er": None, "adx": None,
                        "manipulation": [],
                        "error": str(e),
                    }
                    safe_print(f"  [ER] {symbol}: {e}")

            # Atomic write
            try:
                fd, tmp_path = tempfile.mkstemp(dir=LOG_DIR, suffix=".tmp", prefix="lab_")
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    json.dump(status, f, indent=2, ensure_ascii=False)
                if os.path.exists(STATUS_FILE):
                    os.remove(STATUS_FILE)
                os.rename(tmp_path, STATUS_FILE)
            except Exception as e:
                safe_print(f"  Save error: {e}")

            safe_print(f"  [{datetime.now().strftime('%H:%M:%S')}] -> lab_state.json")
            safe_print("-" * 55)

        except Exception as loop_err:
            safe_print(f"  LOOP ERROR: {loop_err}")

        time.sleep(CYCLE_INTERVAL)


if __name__ == "__main__":
    main()
