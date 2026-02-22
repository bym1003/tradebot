import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from workspace.scripts.utils.bitget_client import BitgetClient
from workspace.scripts.utils.load_env import load_dotenv
from workspace.scripts.core.virtual_broker import VirtualBroker

load_dotenv()

client = BitgetClient()

_CACHE = {}
_CACHE_TTL = 3

LOG_DIR = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\logs"
BOT_STATE_PATH = os.path.join(LOG_DIR, "bot_state.json")
BROKER_PATH = os.path.join(LOG_DIR, "virtual_broker.json")
SNAPSHOT_HISTORY_PATH = os.path.join(LOG_DIR, "snapshot_history.jsonl")
PAPER_TRADES_PATH = os.path.join(LOG_DIR, "paper_trades.jsonl")
TRAINING_FILE_PATH = os.path.join(LOG_DIR, "sft_training_data.jsonl")
CLOSE_LOGIC_TRAINING_PATH = os.path.join(LOG_DIR, "close_logic_training.jsonl")
LAB_STATE_PATH = os.path.join(LOG_DIR, "lab_state.json")
LAB_HISTORY_PATH = os.path.join(LOG_DIR, "lab_history.jsonl")
LIQUIDITY_MAP_PATH = os.path.join(LOG_DIR, "liquidity_map.json")
LIQUIDITY_HISTORY_PATH = os.path.join(LOG_DIR, "liquidity_history.jsonl")
OPTIMIZER_STATE_PATH = os.path.join(LOG_DIR, "optimizer_state.json")
MAJOR_EVENTS_PATH = os.path.join(LOG_DIR, "major_events.jsonl")
REGIME_STATUS_PATH = os.path.join(LOG_DIR, "regime_lab_status.json")
_LAST_HISTORY_TS = 0
_LAST_HISTORY_SIG = ""


def cached_call(key, func, ttl=None):
    ttl = ttl or _CACHE_TTL
    now = time.time()
    if key in _CACHE and now - _CACHE[key]["t"] < ttl:
        return _CACHE[key]["data"]
    try:
        data = func()
        _CACHE[key] = {"data": data, "t": now}
        return data
    except Exception as e:
        print(f"[monitor] {key} error: {e}")
        return _CACHE.get(key, {}).get("data", {"error": str(e)})


def get_bot_state():
    try:
        if os.path.exists(BOT_STATE_PATH):
            with open(BOT_STATE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"[monitor] bot_state error: {e}")
    return {}


def _safe_float(v, d=0.0):
    try:
        if v is None or v == "":
            return d
        return float(v)
    except Exception:
        return d


def _normalize_side_in(side):
    s = (side or "").strip().lower()
    if s in ("buy", "long"):
        return "buy"
    if s in ("sell", "short"):
        return "sell"
    raise ValueError("side must be buy/sell or long/short")


def _normalize_side_out(side):
    s = (side or "").strip().lower()
    if s in ("buy", "long"):
        return "LONG"
    if s in ("sell", "short"):
        return "SHORT"
    return (side or "").upper()


def _history_signature(snapshot):
    strategy = snapshot.get("strategy", {})
    account = snapshot.get("account", {})
    return "|".join(
        [
            str(snapshot.get("mode", "")),
            str(strategy.get("action", "")),
            str(strategy.get("bias", "")),
            str(len(snapshot.get("positions", []) or [])),
            f"{_safe_float(account.get('equity', 0)):.2f}",
            f"{_safe_float(snapshot.get('btc_price', 0)):.2f}",
        ]
    )


def save_snapshot_history(snapshot):
    global _LAST_HISTORY_TS, _LAST_HISTORY_SIG
    now = int(time.time() * 1000)
    sig = _history_signature(snapshot)

    if sig == _LAST_HISTORY_SIG and now - _LAST_HISTORY_TS < 10000:
        return

    _LAST_HISTORY_TS = now
    _LAST_HISTORY_SIG = sig

    item = {
        "timestamp": snapshot.get("timestamp", now),
        "mode": snapshot.get("mode", ""),
        "btc_price": _safe_float(snapshot.get("btc_price", 0)),
        "account": snapshot.get("account", {}),
        "positions_count": len(snapshot.get("positions", []) or []),
        "strategy": {
            "action": (snapshot.get("strategy", {}) or {}).get("action", ""),
            "reason": (snapshot.get("strategy", {}) or {}).get("reason", ""),
            "bias": (snapshot.get("strategy", {}) or {}).get("bias", ""),
            "killzone": (snapshot.get("strategy", {}) or {}).get("killzone", ""),
        },
    }

    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with open(SNAPSHOT_HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[monitor] history write error: {e}")


def read_snapshot_history(limit=200):
    limit = max(1, min(int(limit), 2000))
    if not os.path.exists(SNAPSHOT_HISTORY_PATH):
        return []
    try:
        with open(SNAPSHOT_HISTORY_PATH, "r", encoding="utf-8") as f:
            lines = f.readlines()
        data = []
        for line in lines[-limit:]:
            line = line.strip()
            if not line:
                continue
            try:
                data.append(json.loads(line))
            except Exception:
                continue
        return data
    except Exception as e:
        print(f"[monitor] history read error: {e}")
        return []


def read_paper_trades(limit=500):
    limit = max(1, min(int(limit), 5000))
    if not os.path.exists(PAPER_TRADES_PATH):
        return []
    try:
        with open(PAPER_TRADES_PATH, "r", encoding="utf-8") as f:
            lines = f.readlines()
        data = []
        for line in lines[-limit:]:
            line = line.strip()
            if not line:
                continue
            try:
                data.append(json.loads(line))
            except Exception:
                continue
        return data
    except Exception as e:
        print(f"[monitor] paper_trades read error: {e}")
        return []


def read_jsonl(path, limit=500):
    limit = max(1, min(int(limit), 5000))
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        data = []
        for line in lines[-limit:]:
            line = line.strip()
            if not line:
                continue
            try:
                data.append(json.loads(line))
            except Exception:
                continue
        return data
    except Exception as e:
        print(f"[monitor] read_jsonl error: {e}")
        return []


def _file_age_sec(path):
    try:
        if not os.path.exists(path):
            return None
        return round(max(0.0, time.time() - os.path.getmtime(path)), 2)
    except Exception:
        return None


def _safe_int(v, d=0):
    try:
        if v is None or v == "":
            return d
        return int(float(v))
    except Exception:
        return d


def _calc_trade_roi(rec):
    roi = _safe_float(rec.get("roi_pct"), None)
    if roi is not None:
        return roi
    size = _safe_float(rec.get("size"), 0)
    entry = _safe_float(rec.get("entry_price"), 0)
    lev = _safe_float(rec.get("leverage"), 1) or 1
    pnl = _safe_float(rec.get("pnl"), 0)
    margin = (size * entry / lev) if size and entry else 0
    if margin:
        return round(pnl / margin * 100, 2)
    return 0.0


def _enrich_close(rec):
    rec = dict(rec)
    rec["roi_pct"] = _calc_trade_roi(rec)
    size = _safe_float(rec.get("size"), 0)
    entry = _safe_float(rec.get("entry_price"), 0)
    lev = _safe_float(rec.get("leverage"), 1) or 1
    rec["margin"] = round((size * entry / lev), 4) if size and entry else 0
    return rec


def get_broker_history():
    if not os.path.exists(BROKER_PATH):
        return []
    try:
        with open(BROKER_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        history = data.get("history", [])
        enriched = []
        for rec in history:
            rec = dict(rec)
            rec["roi_pct"] = _calc_trade_roi(rec)
            size = _safe_float(rec.get("size"), 0)
            entry = _safe_float(rec.get("entry_price"), 0)
            lev = _safe_float(rec.get("leverage"), 1) or 1
            rec["margin"] = round((size * entry / lev), 4) if size and entry else 0
            enriched.append(rec)
        return enriched
    except Exception as e:
        print(f"[monitor] broker_history error: {e}")
        return []


def get_trade_history(limit=500):
    """Get unified open/close trade history timeline."""
    limit = max(1, min(int(limit), 5000))
    events = []

    # 1. Read broker history (closed trades - richest data source)
    broker_closes = get_broker_history()
    for rec in broker_closes:
        # Open event
        open_ts = rec.get("open_time", "")
        if open_ts:
            try:
                from datetime import datetime
                if isinstance(open_ts, str):
                    dt = datetime.fromisoformat(open_ts)
                    open_ms = int(dt.timestamp() * 1000)
                else:
                    open_ms = int(open_ts)
            except Exception:
                open_ms = 0
        else:
            open_ms = 0

        close_ts = rec.get("close_time", "")
        if close_ts:
            try:
                from datetime import datetime
                if isinstance(close_ts, str):
                    dt = datetime.fromisoformat(close_ts)
                    close_ms = int(dt.timestamp() * 1000)
                else:
                    close_ms = int(close_ts)
            except Exception:
                close_ms = 0
        else:
            close_ms = 0

        # Compute duration
        duration_sec = (close_ms - open_ms) / 1000 if open_ms and close_ms else 0

        events.append({
            "event": "OPEN",
            "timestamp": open_ms,
            "id": rec.get("id", ""),
            "symbol": rec.get("symbol", ""),
            "side": rec.get("side", ""),
            "entry_price": _safe_float(rec.get("entry_price"), 0),
            "leverage": int(_safe_float(rec.get("leverage"), 1)),
            "sl": _safe_float(rec.get("sl"), 0),
            "tp": _safe_float(rec.get("tp"), 0),
            "tag": rec.get("tag", ""),
            "exit_mode": rec.get("exit_mode", ""),
            "margin": _safe_float(rec.get("margin"), 0),
        })

        # Close event
        pnl = _safe_float(rec.get("pnl"), 0)
        roi = _safe_float(rec.get("roi_pct"), 0)
        events.append({
            "event": "CLOSE",
            "timestamp": close_ms,
            "id": rec.get("id", ""),
            "symbol": rec.get("symbol", ""),
            "side": rec.get("side", ""),
            "entry_price": _safe_float(rec.get("entry_price"), 0),
            "close_price": _safe_float(rec.get("close_price"), 0),
            "pnl": pnl,
            "roi_pct": roi,
            "close_reason": rec.get("close_reason", ""),
            "leverage": int(_safe_float(rec.get("leverage"), 1)),
            "margin": _safe_float(rec.get("margin"), 0),
            "mfe": _safe_float(rec.get("max_favorable_excursion"), 0),
            "mae": _safe_float(rec.get("max_adverse_excursion"), 0),
            "max_rr": _safe_float(rec.get("max_rr_achieved"), 0),
            "duration_sec": round(duration_sec, 1),
            "tag": rec.get("tag", ""),
            "exit_mode": rec.get("exit_mode", ""),
            "smc_signals": rec.get("last_smc_signals", []),
            "pyramid_count": int(_safe_float(rec.get("pyramid_count"), 0)),
        })

    # Sort by timestamp descending (newest first)
    events.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
    return events[:limit]


def get_model_status():
    bot = get_bot_state()
    active = bot.get("active_model", "unknown")
    supported = bot.get("supported_models", [])
    market_data_source = bot.get("market_data_source", "bitget_api_real")
    mandatory_wick_entry = bool(bot.get("mandatory_wick_entry", False))
    mandatory_wick_ratio = _safe_float(bot.get("mandatory_wick_ratio", 0))
    model_min_market_fit = _safe_float(bot.get("model_min_market_fit", 0))

    positions = []
    if os.path.exists(BROKER_PATH):
        try:
            with open(BROKER_PATH, "r", encoding="utf-8") as f:
                positions = (json.load(f) or {}).get("positions", []) or []
        except Exception:
            positions = []
    by_model = {}
    for p in positions:
        if str(p.get("status", "open")).lower() != "open":
            continue
        if p.get("close_time") or p.get("closed_at") or p.get("closed"):
            continue
        if _safe_float(p.get("size", p.get("original_size", 0)), 0) <= 0:
            continue
        model_name = p.get("model_name", "unknown")
        by_model[model_name] = by_model.get(model_name, 0) + 1

    return {
        "active_model": active,
        "supported_models": supported,
        "market_data_source": market_data_source,
        "mandatory_wick_entry": mandatory_wick_entry,
        "mandatory_wick_ratio": mandatory_wick_ratio,
        "model_min_market_fit": model_min_market_fit,
        "open_positions_by_model": by_model,
    }


def get_close_logic_samples(limit=500):
    rows = read_jsonl(CLOSE_LOGIC_TRAINING_PATH, limit=limit)
    rows.sort(key=lambda x: x.get("ts", 0), reverse=True)
    return rows


def get_exit_reasons(limit=1000):
    broker_rows = get_broker_history()[-limit:]
    sample_rows = get_close_logic_samples(limit=limit)
    reason_map = {}
    model_map = {}

    for row in broker_rows:
        reason = row.get("close_reason", "unknown")
        pnl = _safe_float(row.get("pnl"), 0.0)
        model_name = row.get("model_name", "unknown")
        if reason not in reason_map:
            reason_map[reason] = {"count": 0, "pnl": 0.0}
        reason_map[reason]["count"] += 1
        reason_map[reason]["pnl"] += pnl
        if model_name not in model_map:
            model_map[model_name] = {"count": 0, "pnl": 0.0}
        model_map[model_name]["count"] += 1
        model_map[model_name]["pnl"] += pnl

    for row in sample_rows:
        reason = row.get("close_reason")
        if not reason:
            continue
        if reason not in reason_map:
            reason_map[reason] = {"count": 0, "pnl": 0.0}
        if "threat_sum" not in reason_map[reason]:
            reason_map[reason]["threat_sum"] = 0.0
            reason_map[reason]["threat_count"] = 0
        reason_map[reason]["threat_sum"] += _safe_float(row.get("threat_score"), 0.0)
        reason_map[reason]["threat_count"] += 1

    for reason, data in reason_map.items():
        tc = int(data.get("threat_count", 0))
        data["avg_threat_score"] = round(data.get("threat_sum", 0.0) / tc, 2) if tc else 0.0
        data["pnl"] = round(data["pnl"], 4)
        data.pop("threat_sum", None)
        data.pop("threat_count", None)
    for model_name, data in model_map.items():
        data["pnl"] = round(data["pnl"], 4)

    return {
        "reasons": reason_map,
        "by_model": model_map,
        "total_records": len(broker_rows),
    }


def get_liquidation_heatmap(symbol="BTCUSDT"):
    symbol = (symbol or "BTCUSDT").upper()
    if not os.path.exists(LIQUIDITY_MAP_PATH):
        return {"symbol": symbol, "exists": False, "zones": []}
    try:
        with open(LIQUIDITY_MAP_PATH, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
        s = (data.get("symbols", {}) or {}).get(symbol, {}) or {}
        zones = s.get("liquidation_zones", {})
        return {
            "symbol": symbol,
            "exists": bool(s),
            "active_sweep": s.get("active_sweep"),
            "active_sweep_tf": s.get("active_sweep_tf"),
            "active_sweep_trend": s.get("active_sweep_trend"),
            "pool_up": s.get("pool_up"),
            "pool_down": s.get("pool_down"),
            "liquidation_zones": zones,
        }
    except Exception as e:
        return {"symbol": symbol, "exists": False, "error": str(e)}


def get_optimizer_status():
    if not os.path.exists(OPTIMIZER_STATE_PATH):
        return {"exists": False, "symbol_stats": {}}
    try:
        with open(OPTIMIZER_STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
    except Exception as e:
        return {"exists": False, "error": str(e), "symbol_stats": {}}

    raw_stats = data.get("symbol_stats", {}) if isinstance(data, dict) else {}
    symbol_stats = {}
    if isinstance(raw_stats, dict):
        for symbol, row in raw_stats.items():
            row = row if isinstance(row, dict) else {}
            wins = _safe_int(row.get("wins"), 0)
            losses = _safe_int(row.get("losses"), 0)
            total = wins + losses
            symbol_stats[symbol] = {
                "wins": wins,
                "losses": losses,
                "win_rate": round((wins / total * 100.0), 2) if total else 0.0,
                "total_pnl": round(_safe_float(row.get("total_pnl"), 0.0), 4),
            }

    return {
        "exists": True,
        "file_age_sec": _file_age_sec(OPTIMIZER_STATE_PATH),
        "total_trades": _safe_int(data.get("total_trades"), 0),
        "consecutive_wins": _safe_int(data.get("consecutive_wins"), 0),
        "consecutive_losses": _safe_int(data.get("consecutive_losses"), 0),
        "circuit_breaker_active": bool(data.get("circuit_breaker_active", False)),
        "leverage_adjustment": round(_safe_float(data.get("leverage_adjustment"), 1.0), 4),
        "risk_adjustment": round(_safe_float(data.get("risk_adjustment"), 1.0), 4),
        "symbol_stats": symbol_stats,
    }


def get_regime_lab_status():
    if not os.path.exists(REGIME_STATUS_PATH):
        return {"exists": False, "status_counts": {}, "symbols": {}}
    try:
        with open(REGIME_STATUS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f) or {}
    except Exception as e:
        return {"exists": False, "error": str(e), "status_counts": {}, "symbols": {}}

    symbols = data.get("symbols")
    if not isinstance(symbols, dict):
        symbols = {}
        for key, value in data.items():
            if not isinstance(value, dict):
                continue
            if key.upper().endswith("USDT"):
                symbols[key] = value

    status_counts = {}
    out_symbols = {}
    for symbol, row in symbols.items():
        row = row if isinstance(row, dict) else {}
        status = str(row.get("status", "UNKNOWN")).upper()
        status_counts[status] = status_counts.get(status, 0) + 1
        out_symbols[symbol] = {
            "status": status,
            "regime": row.get("regime", status),
            "price": _safe_float(row.get("price"), 0.0),
            "chop": _safe_float(row.get("chop"), None),
            "er": _safe_float(row.get("er"), None),
            "adx": _safe_float(row.get("adx"), None),
            "manipulation_count": len(row.get("manipulation", []) or []),
        }

    danger_signals = data.get("danger_signals", [])
    if not isinstance(danger_signals, list):
        danger_signals = []

    return {
        "exists": True,
        "file_age_sec": _file_age_sec(REGIME_STATUS_PATH),
        "last_update": data.get("last_update"),
        "last_update_iso": data.get("last_update_iso"),
        "status_counts": status_counts,
        "danger_signals_count": len(danger_signals),
        "symbols": out_symbols,
    }


def get_major_events(limit=20):
    limit = max(1, min(int(limit), 200))
    rows = read_jsonl(MAJOR_EVENTS_PATH, limit=limit)
    out = []
    for row in reversed(rows):
        if not isinstance(row, dict):
            continue
        dropped = row.get("dropped_open_positions", [])
        out.append(
            {
                "time": row.get("time"),
                "event": row.get("event"),
                "reason": row.get("reason"),
                "new_balance": _safe_float(row.get("new_balance"), 0.0),
                "dropped_count": len(dropped) if isinstance(dropped, list) else 0,
            }
        )
    return out


def get_python_monitors(events_limit=20):
    events_limit = max(1, min(int(events_limit), 200))
    bot = get_bot_state()
    virtual_account = bot.get("virtual_account", {}) if isinstance(bot, dict) else {}
    bot_positions = bot.get("virtual_positions", []) if isinstance(bot, dict) else []
    bot_positions = bot_positions if isinstance(bot_positions, list) else []

    lab_state = get_lab_state()
    lab_symbols = lab_state.get("symbols", {}) if isinstance(lab_state, dict) else {}
    lab_counts = {}
    if isinstance(lab_symbols, dict):
        for _, row in lab_symbols.items():
            row = row if isinstance(row, dict) else {}
            st = str(row.get("status", "UNKNOWN")).upper()
            lab_counts[st] = lab_counts.get(st, 0) + 1

    freshness = {
        "bot_state": _file_age_sec(BOT_STATE_PATH),
        "liquidity_map": _file_age_sec(LIQUIDITY_MAP_PATH),
        "regime_lab_status": _file_age_sec(REGIME_STATUS_PATH),
        "optimizer_state": _file_age_sec(OPTIMIZER_STATE_PATH),
        "major_events": _file_age_sec(MAJOR_EVENTS_PATH),
    }
    known_ages = [v for v in freshness.values() if isinstance(v, (int, float))]
    max_age = max(known_ages) if known_ages else None

    return {
        "bot": {
            "cycle": _safe_int(bot.get("cycle"), 0),
            "generation": _safe_int(bot.get("generation"), 1),
            "net_profit_usd": round(_safe_float(bot.get("net_profit_usd"), 0.0), 2),
            "roi_pct": round(_safe_float(bot.get("roi_pct"), 0.0), 2),
            "open_positions": len(bot_positions),
            "equity": round(_safe_float(virtual_account.get("equity"), 0.0), 4),
            "unrealized_pnl": round(_safe_float(virtual_account.get("unrealized_pnl"), 0.0), 4),
            "trades_last_15m": _safe_int(bot.get("trades_last_15m"), 0),
            "target_trades_per_15m": _safe_int(bot.get("target_trades_per_15m"), 0),
            "opened_this_cycle": _safe_int(bot.get("opened_this_cycle"), 0),
        },
        "optimizer": get_optimizer_status(),
        "regime_lab": get_regime_lab_status(),
        "liquidity_lab": {
            "last_update": lab_state.get("last_update") if isinstance(lab_state, dict) else None,
            "status_counts": lab_counts,
        },
        "major_events": get_major_events(events_limit),
        "freshness_sec": freshness,
        "is_data_fresh": (max_age is None or max_age <= 120.0),
        "max_age_sec": round(max_age, 2) if max_age is not None else None,
    }


def get_training_stats():
    if not os.path.exists(TRAINING_FILE_PATH):
        return {"total": 0, "opens": 0, "closes": 0}
    try:
        opens = []
        closes = []
        with open(TRAINING_FILE_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    rtype = rec.get("type", "open")
                    if rtype == "close":
                        closes.append(rec)
                    else:
                        opens.append(rec)
                except Exception:
                    continue

        closes = [_enrich_close(c) for c in closes]
        total_pnl = sum(_safe_float(c.get("pnl"), 0) for c in closes)
        wins = [c for c in closes if _safe_float(c.get("pnl"), 0) > 0]
        losses = [c for c in closes if _safe_float(c.get("pnl"), 0) < 0]
        breakevens = [c for c in closes if _safe_float(c.get("pnl"), 0) == 0]
        denominator = len(wins) + len(losses)
        win_rate = (len(wins) / denominator * 100) if denominator else 0

        broker_closes = get_broker_history()
        bc_rois = [_safe_float(c.get("roi_pct"), 0) for c in broker_closes]
        avg_roi = round(sum(bc_rois) / len(bc_rois), 2) if bc_rois else 0
        best_roi = round(max(bc_rois), 2) if bc_rois else 0
        worst_roi = round(min(bc_rois), 2) if bc_rois else 0
        total_margin = sum(_safe_float(c.get("margin"), 0) for c in broker_closes)
        bc_pnl = sum(_safe_float(c.get("pnl"), 0) for c in broker_closes)
        overall_roi = round(bc_pnl / total_margin * 100, 2) if total_margin else 0

        by_symbol = {}
        for c in broker_closes:
            sym = c.get("symbol", "UNKNOWN")
            if sym not in by_symbol:
                by_symbol[sym] = {"wins": 0, "losses": 0, "breakevens": 0, "pnl": 0, "roi_sum": 0, "count": 0}
            cpnl = _safe_float(c.get("pnl"), 0)
            if cpnl > 0:
                by_symbol[sym]["wins"] += 1
            elif cpnl < 0:
                by_symbol[sym]["losses"] += 1
            else:
                by_symbol[sym]["breakevens"] += 1
            by_symbol[sym]["pnl"] += _safe_float(c.get("pnl"), 0)
            by_symbol[sym]["roi_sum"] += _safe_float(c.get("roi_pct"), 0)
            by_symbol[sym]["count"] += 1
        for sym in by_symbol:
            cnt = by_symbol[sym]["count"]
            by_symbol[sym]["avg_roi"] = round(by_symbol[sym]["roi_sum"] / cnt, 2) if cnt else 0

        by_reason = {}
        for c in closes:
            reason = c.get("close_reason", "unknown")
            if reason not in by_reason:
                by_reason[reason] = {"count": 0, "pnl": 0}
            by_reason[reason]["count"] += 1
            by_reason[reason]["pnl"] += _safe_float(c.get("pnl"), 0)

        by_poi = {}
        for o in opens:
            sig = o.get("signal", {})
            poi = sig.get("poi_type") or "unknown"
            if poi not in by_poi:
                by_poi[poi] = 0
            by_poi[poi] += 1

        forced_count = sum(1 for o in opens if o.get("forced"))
        signal_count = sum(1 for o in opens if not o.get("forced"))
        recent_closes = closes[-30:]

        return {
            "total": len(opens) + len(closes),
            "opens": len(opens),
            "closes": len(closes),
            "wins": len(wins),
            "losses": len(losses),
            "breakevens": len(breakevens),
            "win_rate": round(win_rate, 1),
            "total_pnl": round(total_pnl, 2),
            "avg_pnl": round(total_pnl / len(closes), 2) if closes else 0,
            "avg_win": round(sum(_safe_float(c.get("pnl"), 0) for c in wins) / len(wins), 2) if wins else 0,
            "avg_loss": round(sum(_safe_float(c.get("pnl"), 0) for c in losses) / len(losses), 2) if losses else 0,
            "avg_roi": avg_roi,
            "best_roi": best_roi,
            "worst_roi": worst_roi,
            "overall_roi": overall_roi,
            "total_margin": round(total_margin, 2),
            "by_symbol": by_symbol,
            "by_reason": by_reason,
            "by_poi": by_poi,
            "forced_count": forced_count,
            "signal_count": signal_count,
            "recent_closes": recent_closes,
            "broker_closes": broker_closes,
        }
    except Exception as e:
        print(f"[monitor] training_stats error: {e}")
        return {"total": 0, "opens": 0, "closes": 0, "error": str(e)}


def get_lab_state():
    if os.path.exists(LIQUIDITY_MAP_PATH):
        try:
            with open(LIQUIDITY_MAP_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    if os.path.exists(LAB_STATE_PATH):
        try:
            with open(LAB_STATE_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"error": "No lab data found", "symbols": {}}


def get_lab_history(limit=100):
    limit = max(1, min(int(limit), 1000))
    history_path = LIQUIDITY_HISTORY_PATH if os.path.exists(LIQUIDITY_HISTORY_PATH) else LAB_HISTORY_PATH
    if not os.path.exists(history_path):
        return []
    try:
        with open(history_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        data = []
        for line in lines[-limit:]:
            line = line.strip()
            if not line:
                continue
            try:
                data.append(json.loads(line))
            except Exception:
                continue
        return data
    except Exception as e:
        print(f"[monitor] lab_history error: {e}")
        return []


def get_real_status():
    price = cached_call("price", client.get_btc_price)
    account = cached_call("account", client.get_account_summary, ttl=5)
    positions = []
    try:
        pos_result = cached_call("positions", lambda: client.get_positions(), ttl=5)
        if isinstance(pos_result, dict) and pos_result.get("code") == "00000":
            for p in pos_result.get("data", []):
                positions.append(
                    {
                        "symbol": p.get("symbol", ""),
                        "side": _normalize_side_out(p.get("holdSide", "")),
                        "size": _safe_float(p.get("total", 0)),
                        "entry_price": _safe_float(p.get("openPriceAvg", 0)),
                        "mark_price": _safe_float(p.get("markPrice", 0)),
                        "pnl": _safe_float(p.get("unrealizedPL", 0)),
                        "leverage": int(_safe_float(p.get("leverage", 1), 1)),
                        "margin": _safe_float(p.get("margin", 0)),
                        "liq_price": _safe_float(p.get("liquidationPrice", 0)),
                        "source": "real",
                    }
                )
    except Exception:
        pass
    account = account if isinstance(account, dict) else {}
    return {
        "btc_price": _safe_float(price, 0),
        "account": {
            "equity": _safe_float(account.get("equity", 0)),
            "available": _safe_float(account.get("available", 0)),
            "unrealized_pnl": _safe_float(account.get("unrealized_pnl", 0)),
            "used_margin": _safe_float(account.get("used_margin", 0)),
        },
        "positions": positions,
        "status": "connected",
    }


def get_unified_snapshot():
    real = get_real_status()
    bot = get_bot_state()

    broker_positions = []
    broker_loaded = False
    broker_exists = os.path.exists(BROKER_PATH)
    if broker_exists:
        # Retry quickly to avoid reading while broker file is being replaced.
        for _ in range(3):
            try:
                with open(BROKER_PATH, "r", encoding="utf-8") as f:
                    broker_data = json.load(f)
                broker_positions = broker_data.get("positions", []) or []
                broker_loaded = True
                break
            except Exception:
                time.sleep(0.05)

    has_sim = bool(bot.get("virtual_account"))
    if has_sim:
        v = bot.get("virtual_account") or {}
        account = {
            "equity": _safe_float(v.get("equity", 0)),
            "available": _safe_float(v.get("available", 0)),
            "unrealized_pnl": _safe_float(v.get("unrealized_pnl", 0)),
            "used_margin": _safe_float(v.get("used_margin", 0)),
        }
        positions = []
        # Never fallback to stale bot_state positions when broker file exists but read fails.
        if broker_loaded:
            position_rows = broker_positions
        elif not broker_exists:
            position_rows = (bot.get("virtual_positions", []) or [])
        else:
            position_rows = []
        for p in position_rows:
            status = str(p.get("status", "open")).lower()
            if status != "open":
                continue
            if p.get("close_time") or p.get("closed_at") or p.get("closed"):
                continue
            size = _safe_float(p.get("size", p.get("original_size", 0)))
            if size <= 0:
                continue
            entry = _safe_float(p.get("entry_price", p.get("entryPrice", 0)))
            lev = int(_safe_float(p.get("leverage", 1), 1)) or 1
            pnl = _safe_float(p.get("pnl", p.get("unrealizedPL", 0)))
            margin = round(size * entry / lev, 4) if size and entry and lev else 0
            original_size = _safe_float(p.get("original_size", size))
            cost_usd = round(original_size * entry / lev, 2) if original_size and entry and lev else margin
            roi_pct = round(pnl / margin * 100, 2) if margin else 0
            
            # Simulate Mark Price based on PnL
            # PnL = (Mark - Entry) * Size [Long]
            # Mark = (PnL / Size) + Entry
            mark_price = entry
            if size > 0:
                side_mul = 1 if "buy" in str(p.get("side")).lower() else -1
                mark_price = (pnl / (size * side_mul)) + entry
            
            # Simulate Liq Price (Approx)
            # Long: Entry * (1 - 1/Lev)
            # Short: Entry * (1 + 1/Lev)
            liq_price = 0
            if "buy" in str(p.get("side")).lower():
                liq_price = entry * (1 - 1.0/lev + 0.005) # +0.5% safety buffer
            else:
                liq_price = entry * (1 + 1.0/lev - 0.005)

            positions.append(
                {
                    "symbol": p.get("symbol", ""),
                    "side": _normalize_side_out(p.get("side", "")),
                    "size": size,
                    "entry_price": entry,
                    "mark_price": mark_price,
                    "pnl": pnl,
                    "leverage": lev,
                    "margin": margin,
                    "cost_usd": cost_usd,
                    "roi_pct": roi_pct,
                    "exit_mode": p.get("exit_mode", ""),
                    "tag": p.get("tag", "normal"),
                    "pyramid_count": p.get("pyramid_count", 0),
                    "liq_price": liq_price,
                    "max_rr_achieved": _safe_float(p.get("max_rr_achieved"), 0),
                    "max_favorable_excursion": _safe_float(p.get("max_favorable_excursion"), 0),
                    "max_adverse_excursion": _safe_float(p.get("max_adverse_excursion"), 0),
                    "source": "sim",
                }
            )
        mode = "sim"
    else:
        account = real["account"]
        positions = real["positions"]
        mode = "real"

    sig = bot.get("last_signal") or {}
    logs = sig.get("logs") if isinstance(sig.get("logs"), list) else []

    snapshot = {
        "timestamp": int(time.time() * 1000),
        "mode": mode,
        "btc_price": real.get("btc_price", 0),
        "account": account,
        "positions": positions,
        "strategy": {
            "action": (sig.get("action") or "hold").lower(),
            "reason": sig.get("reason") or "",
            "bias": sig.get("bias") or "",
            "killzone": sig.get("killzone") or "",
            "model_active": bot.get("active_model", ""),
            "supported_models": bot.get("supported_models", []),
            "market_data_source": bot.get("market_data_source", "bitget_api_real"),
            "logs": logs,
        },
        "session": {
            "principal": _safe_float(bot.get("session_principal_usd"), 500),
            "net_profit": _safe_float(bot.get("net_profit_usd"), 0),
            "roi_pct": _safe_float(bot.get("roi_pct"), 0),
            "cycle": bot.get("cycle", 0),
            "trades_15m": bot.get("trades_last_15m", 0),
            "target_15m": bot.get("target_trades_per_15m", 0),
            "opened_this_cycle": bot.get("opened_this_cycle", 0),
            "vault_balance": _safe_float(bot.get("vault_balance"), 0),
            "bullet_number": bot.get("bullet_number", 1),
            "max_bullets": bot.get("max_bullets", 2),
            "bullets_remaining": bot.get("bullets_remaining", 0),
            "bullet_equity": _safe_float(bot.get("bullet_equity"), 0),
            "game_over": bot.get("game_over", False),
            "generation": bot.get("generation", 1),
            "cumulative_trades": bot.get("cumulative_trades", 0),
            "cumulative_pnl": _safe_float(bot.get("cumulative_pnl"), 0),
        },
        "raw": {
            "bot_state": bot,
            "real_status": real,
            "python_monitors": cached_call(
                "python_monitors",
                lambda: get_python_monitors(events_limit=5),
                ttl=5,
            ),
        },
    }
    save_snapshot_history(snapshot)
    return snapshot


def get_candles(symbol="BTCUSDT", granularity="15m", limit=100):
    try:
        result = cached_call(
            f"candles_{symbol}_{granularity}",
            lambda: client.get_candles(symbol, granularity, limit),
            ttl=10,
        )
        if isinstance(result, dict) and result.get("code") == "00000":
            return result.get("data", [])
    except Exception as e:
        print(f"[monitor] candles error: {e}")
    return []


def open_sim_position(payload):
    symbol = (payload.get("symbol") or "BTCUSDT").upper()
    side = _normalize_side_in(payload.get("side"))
    leverage = int(payload.get("leverage") or 10)
    cost_usd = _safe_float(payload.get("cost_usd"), 100.0)
    sl = payload.get("sl")
    tp = payload.get("tp")

    order_type = (payload.get("order_type") or "market").lower()
    price = payload.get("price")
    if order_type == "market" or not price:
        if symbol == "BTCUSDT":
            price = get_real_status().get("btc_price")
    price = _safe_float(price, 0)

    if price <= 0:
        raise ValueError("price is required and must be > 0")
    if cost_usd <= 0:
        raise ValueError("cost_usd must be > 0")
    if leverage <= 0:
        raise ValueError("leverage must be > 0")

    broker = VirtualBroker(file_path=BROKER_PATH)
    pos = broker.open_position(
        symbol=symbol,
        side=side,
        price=price,
        cost_usd=cost_usd,
        leverage=leverage,
        sl=_safe_float(sl, None) if sl not in (None, "") else None,
        tp=_safe_float(tp, None) if tp not in (None, "") else None,
    )
    return {
        "ok": True,
        "mode": "sim",
        "position_id": pos.id,
        "symbol": symbol,
        "side": side,
        "entry_price": price,
    }


def open_real_position(payload):
    symbol = (payload.get("symbol") or "BTCUSDT").upper()
    side = _normalize_side_in(payload.get("side"))
    order_type = (payload.get("order_type") or "market").lower()
    size = str(payload.get("size") or "").strip()
    price = payload.get("price")
    margin_mode = (payload.get("margin_mode") or "crossed").lower()

    if order_type not in ("market", "limit"):
        raise ValueError("order_type must be market or limit")
    if not size:
        raise ValueError("size is required in real mode")
    if order_type == "limit" and (price is None or str(price).strip() == ""):
        raise ValueError("price is required for limit orders")

    result = client.place_order(
        symbol=symbol,
        side=side,
        order_type=order_type,
        size=size,
        price=str(price) if order_type == "limit" else None,
        margin_mode=margin_mode,
        trade_side="open",
    )
    return {"ok": True, "mode": "real", "exchange": result}


# ============================================================================
# DASHBOARD HTML
# ============================================================================
DASHBOARD_HTML = r"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>OPENCLAW Command Center</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js"></script>
<style>
:root{
  --bg:#0a0e1a;--surface:#111827;--card:#1a2332;--border:#2d3a4f;
  --text:#e5e7eb;--muted:#6b7280;--accent:#3b82f6;--accent2:#6366f1;
  --green:#10b981;--red:#ef4444;--yellow:#f59e0b;--cyan:#06b6d4;
  --orange:#f97316;--purple:#a855f7;
  --radius:12px;--shadow:0 4px 24px rgba(0,0,0,.4);
}
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Segoe UI','Inter',system-ui,sans-serif;background:var(--bg);color:var(--text);line-height:1.5;overflow-x:hidden}
.mono{font-family:'JetBrains Mono','Fira Code',Consolas,monospace}
.app{max-width:1440px;margin:0 auto;padding:12px 16px}
.header{display:flex;justify-content:space-between;align-items:center;padding:12px 20px;background:var(--surface);border:1px solid var(--border);border-radius:var(--radius);margin-bottom:12px}
.header-left{display:flex;align-items:center;gap:12px}
.logo{font-size:18px;font-weight:800;background:linear-gradient(135deg,var(--accent),var(--accent2));-webkit-background-clip:text;-webkit-text-fill-color:transparent}
.badge{padding:3px 10px;border-radius:20px;font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.5px}
.badge-sim{background:rgba(99,102,241,.2);color:#a5b4fc;border:1px solid rgba(99,102,241,.3)}
.badge-real{background:rgba(239,68,68,.2);color:#fca5a5;border:1px solid rgba(239,68,68,.3)}
.badge-exec{background:rgba(249,115,22,.2);color:#fdba74;border:1px solid rgba(249,115,22,.4);animation:glow-exec 2s infinite}
@keyframes glow-exec{0%,100%{box-shadow:0 0 4px rgba(249,115,22,.3)}50%{box-shadow:0 0 12px rgba(249,115,22,.6)}}
.header-right{display:flex;align-items:center;gap:16px;color:var(--muted);font-size:13px}
.dot{width:8px;height:8px;border-radius:50%;background:var(--green);display:inline-block;animation:pulse 2s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.4}}

.kpi-grid{display:grid;grid-template-columns:repeat(6,1fr);gap:10px;margin-bottom:12px}
.kpi{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:14px 16px;position:relative;overflow:hidden}
.kpi::before{content:'';position:absolute;top:0;left:0;right:0;height:3px;border-radius:var(--radius) var(--radius) 0 0}
.kpi-btc::before{background:var(--yellow)}.kpi-eq::before{background:var(--accent)}.kpi-profit::before{background:var(--green)}
.kpi-roi::before{background:var(--accent2)}.kpi-pnl::before{background:var(--cyan)}.kpi-pos::before{background:var(--muted)}
.kpi-label{font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;margin-bottom:4px}
.kpi-value{font-size:22px;font-weight:700}
.kpi-sub{font-size:11px;color:var(--muted);margin-top:2px}
.up{color:var(--green)}.dn{color:var(--red)}

.main-tabs{display:flex;gap:0;margin-bottom:12px;background:var(--surface);padding:4px;border-radius:var(--radius);border:1px solid var(--border)}
.main-tab{flex:1;padding:10px 0;text-align:center;border-radius:8px;cursor:pointer;font-size:14px;font-weight:600;color:var(--muted);transition:all .2s;border:none;background:none;letter-spacing:.3px}
.main-tab:hover{color:var(--text);background:rgba(255,255,255,.04)}
.main-tab.on{color:#fff}
.main-tab[data-mtab="trading"].on{background:linear-gradient(135deg,var(--accent),var(--accent2))}
.main-tab[data-mtab="lab"].on{background:linear-gradient(135deg,var(--purple),var(--orange))}
.main-tab[data-mtab="charts"].on{background:linear-gradient(135deg,var(--cyan),var(--green))}
.main-section{display:none}.main-section.on{display:block}

.tabs{display:flex;gap:4px;margin-bottom:12px;background:var(--surface);padding:4px;border-radius:var(--radius);border:1px solid var(--border)}
.tab{flex:1;padding:8px 0;text-align:center;border-radius:8px;cursor:pointer;font-size:13px;font-weight:500;color:var(--muted);transition:all .2s;border:none;background:none}
.tab:hover{color:var(--text);background:rgba(255,255,255,.04)}
.tab.on{background:var(--accent);color:#fff}
.panel{display:none}.panel.on{display:block}

.card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:16px;box-shadow:var(--shadow)}
.card-title{font-size:14px;font-weight:600;margin-bottom:12px;display:flex;align-items:center;gap:8px}
.card-title .dot-ind{width:6px;height:6px;border-radius:50%;background:var(--accent)}
.row2{display:grid;grid-template-columns:1.4fr 1fr;gap:12px;margin-bottom:12px}
.row-equal{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:12px}
.full{margin-bottom:12px}

.chart-box{position:relative;height:320px;background:var(--bg);border-radius:8px;padding:8px}
.chart-box canvas{width:100%!important;height:100%!important}

/* BITGET STYLE POSITION CARD */
.pos-container {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(350px, 1fr));
  gap: 12px;
}
.pos-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 16px;
  position: relative;
  transition: all 0.2s;
}
.pos-card:hover { border-color: var(--accent); transform: translateY(-2px); }
.pos-card.long { border-left: 4px solid var(--green); }
.pos-card.short { border-left: 4px solid var(--red); }
.pos-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12px;
  border-bottom: 1px solid rgba(255,255,255,0.05);
  padding-bottom: 8px;
}
.pos-sym { font-size: 16px; font-weight: 700; display: flex; align-items: center; gap: 8px; }
.pos-badge { font-size: 11px; padding: 2px 6px; border-radius: 4px; font-weight: 600; }
.pos-badge.long { background: rgba(16,185,129,0.2); color: var(--green); }
.pos-badge.short { background: rgba(239,68,68,0.2); color: var(--red); }
.pos-lev { color: var(--muted); font-size: 12px; background: rgba(255,255,255,0.05); padding: 2px 6px; border-radius: 4px; }
.pos-pnl-sec { margin-bottom: 12px; }
.pos-label { font-size: 11px; color: var(--muted); margin-bottom: 2px; }
.pos-big-pnl { font-size: 24px; font-weight: 800; letter-spacing: 0.5px; }
.pos-roi { font-size: 14px; font-weight: 600; margin-left: 8px; }

.pos-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 16px;
  font-size: 13px;
}
.pos-val { font-weight: 600; font-family: 'JetBrains Mono', monospace; }
.pos-pyr {
  position: absolute; top: 16px; right: 16px;
  font-size: 11px; font-weight: 700; color: var(--cyan);
  background: rgba(6,182,212,0.1); padding: 2px 8px; border-radius: 10px;
}

table{width:100%;border-collapse:collapse}
th{text-align:left;font-size:11px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;padding:8px 10px;border-bottom:2px solid var(--border)}
td{padding:8px 10px;font-size:12px;border-bottom:1px solid rgba(45,58,79,.5)}
tr:hover{background:rgba(59,130,246,.04)}
.pos-long{color:var(--green);font-weight:600}.pos-short{color:var(--red);font-weight:600}

.pipe-step{display:flex;align-items:center;gap:8px;padding:6px 10px;border-radius:6px;margin-bottom:4px;font-size:12px;background:rgba(255,255,255,.02)}
.pipe-step .num{width:22px;height:22px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:10px;font-weight:700}
.pipe-pass .num{background:rgba(16,185,129,.2);color:var(--green)}
.pipe-fail .num{background:rgba(239,68,68,.2);color:var(--red)}
.pipe-detail{color:var(--muted);margin-left:auto;font-size:11px}

.session-bar{display:flex;gap:20px;padding:10px 16px;background:var(--surface);border:1px solid var(--border);border-radius:8px;margin-bottom:12px;font-size:12px;color:var(--muted);flex-wrap:wrap}
.session-bar span{color:var(--text);font-weight:600}

.stats-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:16px}
.stat-card{background:var(--bg);border:1px solid var(--border);border-radius:8px;padding:12px;text-align:center}
.stat-val{font-size:20px;font-weight:700;margin:4px 0}
.stat-label{font-size:11px;color:var(--muted)}

.btn{padding:7px 16px;border-radius:8px;cursor:pointer;font-size:12px;font-weight:500;border:1px solid var(--border);background:var(--surface);color:var(--text);transition:all .15s}
.btn:hover{background:var(--card);border-color:var(--accent)}
.btn-primary{background:var(--accent);border-color:var(--accent);color:#fff}
.btn-primary:hover{background:#2563eb}

.form-grid{display:grid;grid-template-columns:1fr 1fr 1fr;gap:10px}
.field{display:flex;flex-direction:column;gap:4px}
.field label{font-size:11px;color:var(--muted);text-transform:uppercase}
.field input,.field select{height:36px;background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:0 10px;font-size:13px}
.field input:focus,.field select:focus{outline:none;border-color:var(--accent)}

.log-box{max-height:400px;overflow-y:auto;background:var(--bg);border-radius:8px;padding:12px;font-size:11px;line-height:1.8}
.log-box::-webkit-scrollbar{width:6px}.log-box::-webkit-scrollbar-thumb{background:var(--border);border-radius:3px}
.log-entry{padding:2px 0;border-bottom:1px solid rgba(45,58,79,.3)}
.log-ok{color:var(--green)}.log-err{color:var(--red)}.log-info{color:var(--muted)}

/* ─── Liquidity Lab Styles ─── */
.lab-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));gap:12px;margin-bottom:12px}
.lab-card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:16px;position:relative;overflow:hidden;transition:border-color .3s}
.lab-card::before{content:'';position:absolute;top:0;left:0;right:0;height:3px}
.lab-card.status-SWEEP_DETECTED::before{background:var(--cyan)}
.lab-card.status-SWEEP_DETECTED{border-color:rgba(6,182,212,.5);animation:sweep-pulse 1.5s infinite}
.lab-card.status-MONITORING::before{background:var(--green)}
.lab-card.status-MONITORING{border-color:rgba(16,185,129,.3)}
.lab-card.status-UNKNOWN::before,.lab-card.status-NO_DATA::before,.lab-card.status-ERROR::before{background:var(--muted)}
@keyframes sweep-pulse{0%,100%{box-shadow:0 0 0 transparent}50%{box-shadow:0 0 20px rgba(6,182,212,.2)}}
@keyframes danger-pulse{0%,100%{box-shadow:0 0 0 transparent}50%{box-shadow:0 0 20px rgba(239,68,68,.15)}}

.lab-symbol{font-size:16px;font-weight:700;margin-bottom:8px;display:flex;align-items:center;gap:8px}
.lab-status-badge{font-size:10px;padding:2px 8px;border-radius:10px;font-weight:600;text-transform:uppercase}
.lab-status-SWEEP_DETECTED{background:rgba(6,182,212,.15);color:var(--cyan)}
.lab-status-MONITORING{background:rgba(16,185,129,.15);color:var(--green)}
.lab-status-UNKNOWN,.lab-status-NO_DATA,.lab-status-ERROR{background:rgba(107,114,128,.15);color:var(--muted)}
.lab-pos-pill{font-size:10px;padding:2px 8px;border-radius:10px;font-weight:700;text-transform:uppercase;letter-spacing:.2px}
.lab-pos-open{background:rgba(16,185,129,.15);color:var(--green);border:1px solid rgba(16,185,129,.35)}
.lab-pos-flat{background:rgba(107,114,128,.15);color:var(--muted);border:1px solid rgba(107,114,128,.35)}
.lab-monitor-note{margin-top:4px;margin-bottom:10px}
.lab-sweep-alert{margin-top:8px;padding:10px 12px;border-radius:6px;font-size:11px;display:flex;align-items:center;gap:6px;background:rgba(6,182,212,.08);border:1px solid rgba(6,182,212,.25);color:var(--cyan);animation:sweep-pulse 1.5s infinite}
.lab-sweep-down{color:#10b981;background:rgba(16,185,129,.08);border-color:rgba(16,185,129,.25)}
.lab-sweep-up{color:#ef4444;background:rgba(239,68,68,.08);border-color:rgba(239,68,68,.25)}
.lab-trend-badge{font-size:12px;font-weight:700;padding:3px 12px;border-radius:8px;margin-bottom:6px;display:inline-block;letter-spacing:.5px}
.lab-trend-BULLISH{background:rgba(16,185,129,.15);color:var(--green);border:1px solid rgba(16,185,129,.3)}
.lab-trend-BEARISH{background:rgba(239,68,68,.15);color:var(--red);border:1px solid rgba(239,68,68,.3)}
.lab-trend-SIDEWAYS{background:rgba(107,114,128,.15);color:var(--muted);border:1px solid rgba(107,114,128,.3)}
.lab-pool-type{font-size:8px;font-weight:700;padding:1px 5px;border-radius:4px;margin-left:4px;vertical-align:middle}
.lab-pool-type.MAJOR{background:rgba(249,115,22,.2);color:var(--orange)}
.lab-pool-type.MINOR{background:rgba(107,114,128,.1);color:var(--muted)}
.lab-swing-row{display:flex;gap:12px;margin-bottom:6px;font-size:11px}
.lab-indicators{display:grid;grid-template-columns:1fr 1fr 1fr;gap:6px;margin-top:10px}
.lab-ind{background:var(--bg);border-radius:6px;padding:8px;text-align:center}
.lab-ind-label{font-size:9px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}
.lab-ind-value{font-size:16px;font-weight:700;margin-top:2px}
.lab-pool-bar{margin-top:10px;position:relative;height:8px;background:rgba(45,58,79,.5);border-radius:4px;overflow:hidden}
.lab-pool-marker{position:absolute;width:3px;height:100%;border-radius:2px}
.lab-pool-marker.price{background:var(--yellow)}
.lab-pool-marker.pool-up{background:var(--red);right:0}
.lab-pool-marker.pool-down{background:var(--green);left:0}
.lab-price{font-size:12px;color:var(--muted);margin-top:6px}

.lab-history-box{max-height:350px;overflow-y:auto;background:var(--bg);border-radius:8px;padding:12px}
.lab-hist-entry{padding:6px 10px;border-bottom:1px solid rgba(45,58,79,.3);font-size:12px;display:flex;gap:12px;align-items:center}
.lab-hist-time{color:var(--muted);font-size:11px;min-width:70px}
.lab-hist-sym{font-weight:600;min-width:80px}
.lab-hist-type{font-size:10px;padding:2px 6px;border-radius:8px;font-weight:600}
.lab-hist-down{background:rgba(16,185,129,.15);color:var(--green)}
.lab-hist-up{background:rgba(239,68,68,.15);color:var(--red)}
.lab-hist-detail{color:var(--muted);flex:1}

.lab-update-time{font-size:12px;color:var(--muted);text-align:right;margin-bottom:8px}

/* ─── Trade History Styles ─── */
.th-row{display:flex;align-items:center;gap:10px;padding:8px 12px;border-bottom:1px solid rgba(45,58,79,.4);font-size:12px;transition:background .15s}
.th-row:hover{background:rgba(59,130,246,.04)}
.th-row.th-open{border-left:3px solid var(--green)}
.th-row.th-close{border-left:3px solid var(--red)}
.th-row.th-close.th-win{border-left-color:var(--green)}
.th-row.th-close.th-loss{border-left-color:var(--red)}
.th-event{font-size:10px;font-weight:700;padding:2px 8px;border-radius:10px;min-width:40px;text-align:center}
.th-event.ev-open{background:rgba(16,185,129,.15);color:var(--green)}
.th-event.ev-close{background:rgba(239,68,68,.15);color:var(--red)}
.th-event.ev-close.ev-win{background:rgba(16,185,129,.15);color:var(--green)}
.th-time{color:var(--muted);font-size:11px;min-width:140px;font-family:'JetBrains Mono',monospace}
.th-sym{font-weight:700;min-width:80px}
.th-side{font-weight:600;font-size:11px;min-width:45px}
.th-side.side-buy{color:var(--green)}.th-side.side-sell{color:var(--red)}
.th-price{font-family:'JetBrains Mono',monospace;min-width:80px;font-size:11px}
.th-pnl{font-family:'JetBrains Mono',monospace;font-weight:700;min-width:70px}
.th-reason{font-size:10px;padding:2px 6px;border-radius:4px;background:rgba(255,255,255,.05);color:var(--muted);max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.th-reason.reason-tp{background:rgba(16,185,129,.1);color:var(--green)}
.th-reason.reason-sl{background:rgba(239,68,68,.1);color:var(--red)}
.th-reason.reason-smc{background:rgba(99,102,241,.1);color:var(--accent)}
.th-detail{font-size:10px;color:var(--muted);display:flex;gap:8px;flex-wrap:wrap}
.th-detail span{background:rgba(255,255,255,.03);padding:1px 5px;border-radius:3px}
.th-tag{font-size:9px;padding:1px 5px;border-radius:3px;background:rgba(6,182,212,.1);color:var(--cyan)}
.th-header{display:flex;gap:10px;padding:6px 12px;font-size:10px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;border-bottom:2px solid var(--border);font-weight:600;background:rgba(255,255,255,.02)}

@media(max-width:1100px){.kpi-grid{grid-template-columns:repeat(3,1fr)}.row2,.row-equal{grid-template-columns:1fr}.stats-grid{grid-template-columns:repeat(2,1fr)}}
@media(max-width:700px){.kpi-grid{grid-template-columns:repeat(2,1fr)}.form-grid{grid-template-columns:1fr}.lab-grid{grid-template-columns:1fr}}
</style>
</head>
<body>
<div class="app">
<div class="header">
  <div class="header-left">
    <div class="logo">OPENCLAW</div>
    <div id="modeBadge" class="badge badge-sim">SIM</div>
    <div class="badge badge-exec">MARKET EXEC</div>
  </div>
  <div class="header-right">
    <span><span class="dot"></span> <span id="conn">連線中</span></span>
    <span>Gen <span id="gen" class="mono" style="color:var(--cyan)">1</span></span>
    <span>週期 <span id="cycle" class="mono">0</span></span>
    <span id="clock" class="mono">--:--:--</span>
  </div>
</div>

<div class="main-tabs">
  <button class="main-tab on" data-mtab="trading">Live Trading</button>
  <button class="main-tab" data-mtab="lab">Liquidity Lab</button>
  <button class="main-tab" data-mtab="charts">K線圖</button>
</div>

<div id="sec-trading" class="main-section on">

<div class="session-bar">
  <div>Vault: <span id="sVault">$1000</span></div>
  <div>Bullet: <span id="sBullet">#1</span>/<span id="sMaxB">2</span></div>
  <div>Ammo: <span id="sAmmo"></span></div>
  <div>執行模式: <span style="color:var(--orange)">MARKET EXEC</span></div>
  <div>風控: <span style="color:var(--red)">啟用</span></div>
</div>

<div class="kpi-grid">
  <div class="kpi kpi-btc"><div class="kpi-label">BTC 價格</div><div id="kBtc" class="kpi-value mono">--</div><div id="kBtcCh" class="kpi-sub"></div></div>
  <div class="kpi kpi-eq"><div class="kpi-label">權益</div><div id="kEq" class="kpi-value mono">--</div><div id="kAvail" class="kpi-sub">可用資金: --</div></div>
  <div class="kpi kpi-profit"><div class="kpi-label">淨利</div><div id="kProfit" class="kpi-value mono">--</div><div class="kpi-sub">相對本金變化</div></div>
  <div class="kpi kpi-roi"><div class="kpi-label">ROI</div><div id="kRoi" class="kpi-value mono">--</div><div class="kpi-sub">本輪報酬率</div></div>
  <div class="kpi kpi-pnl"><div class="kpi-label">未實現 PnL</div><div id="kPnl" class="kpi-value mono">--</div><div id="kMargin" class="kpi-sub">保證金: --</div></div>
  <div class="kpi kpi-pos"><div class="kpi-label">持倉數</div><div id="kPos" class="kpi-value mono">0</div><div id="kAction" class="kpi-sub">訊號: HOLD</div></div>
</div>

<div class="tabs">
  <button class="tab on" data-tab="positions">持倉</button>
  <button class="tab" data-tab="overview">總覽</button>
  <button class="tab" data-tab="training">訓練</button>
  <button class="tab" data-tab="history">歷史</button>
  <button class="tab" data-tab="trade">交易</button>
  <button class="tab" data-tab="logs">日誌</button>
</div>

<section id="positions" class="panel on">
  <div class="card full">
    <div class="card-title" style="justify-content:space-between">
      <div style="display:flex;align-items:center;gap:8px"><div class="dot-ind"></div>目前持倉（僅開倉）</div>
      <button class="btn" onclick="fetchSnapshot()">刷新</button>
    </div>
    <div id="posSummary" class="session-bar" style="margin-bottom:12px"></div>
    <div id="posContainer" class="pos-container"></div>
  </div>
</section>

<section id="overview" class="panel">
  <div class="row2">
    <div class="card">
      <div class="card-title"><div class="dot-ind"></div>權益曲線</div>
      <div class="chart-box"><canvas id="eqChart"></canvas></div>
    </div>
    <div class="card">
      <div class="card-title"><div class="dot-ind"></div>SMC 流程</div>
      <div id="pipeline"></div>
      <div style="margin-top:12px;display:grid;grid-template-columns:1fr 1fr;gap:8px;font-size:12px">
        <div style="padding:8px 12px;background:var(--bg);border-radius:6px">Bias <span id="pBias" style="float:right;font-weight:700">--</span></div>
        <div style="padding:8px 12px;background:var(--bg);border-radius:6px">Killzone <span id="pKz" style="float:right;font-weight:700">--</span></div>
        <div style="padding:8px 12px;background:var(--bg);border-radius:6px">動作 <span id="pAct" style="float:right;font-weight:700">--</span></div>
        <div style="padding:8px 12px;background:var(--bg);border-radius:6px">原因 <span id="pReason" style="float:right;font-weight:700;color:var(--muted)">--</span></div>
      </div>
      <div style="margin-top:12px;display:flex;gap:8px">
        <button class="btn btn-primary" onclick="refreshAll()">重新整理</button>
        <button class="btn" onclick="fetchCandles()">更新 K 線</button>
      </div>
      <div id="modelSummary" style="margin-top:12px;padding:10px 12px;background:var(--bg);border-radius:8px;font-size:12px;color:var(--muted)"></div>
      <div id="exitReasonSummary" style="margin-top:8px;padding:10px 12px;background:var(--bg);border-radius:8px;font-size:12px;color:var(--muted)"></div>
      <div id="pythonMonitorSummary" style="margin-top:8px;padding:10px 12px;background:var(--bg);border-radius:8px;font-size:12px;color:var(--muted)"></div>
    </div>
  </div>
  <div class="row-equal">
    <div class="card"><div class="card-title"><div class="dot-ind"></div>BTC/USDT 15m</div><div class="chart-box"><canvas id="btcChart"></canvas></div></div>
    <div class="card"><div class="card-title"><div class="dot-ind"></div>持倉 PnL</div><div class="chart-box"><canvas id="pnlChart"></canvas></div></div>
  </div>
</section>

<section id="training" class="panel">
  <div id="trainStats"></div>
  <div class="row-equal" style="margin-top:12px">
    <div class="card"><div class="card-title"><div class="dot-ind"></div>分幣種 PnL</div><div class="chart-box" style="height:260px"><canvas id="symChart"></canvas></div></div>
    <div class="card"><div class="card-title"><div class="dot-ind"></div>勝率分布</div><div class="chart-box" style="height:260px"><canvas id="wlChart"></canvas></div></div>
  </div>
  <div class="card full" style="margin-top:12px">
    <div class="card-title"><div class="dot-ind"></div>最近平倉紀錄（訓練資料）</div>
    <div id="recentCloses"></div>
  </div>
  <div class="card full" style="margin-top:12px">
    <div class="card-title" style="justify-content:space-between">
      <div style="display:flex;align-items:center;gap:8px"><div class="dot-ind"></div>平倉邏輯資料集（Close Logic）</div>
      <button class="btn" onclick="fetchCloseLogic()">刷新</button>
    </div>
    <div id="closeLogicBox"></div>
  </div>
  <div class="card full" style="margin-top:12px">
    <div class="card-title" style="justify-content:space-between">
      <div style="display:flex;align-items:center;gap:8px"><div class="dot-ind"></div>完整交易紀錄（Broker History）</div>
      <button class="btn" onclick="fetchTraining()">刷新</button>
    </div>
    <div id="brokerHistory"></div>
  </div>
</section>

<section id="history" class="panel">
  <div class="card full">
    <div class="card-title" style="justify-content:space-between">
      <div style="display:flex;align-items:center;gap:8px"><div class="dot-ind"></div>開單 / 關單歷史</div>
      <div style="display:flex;gap:8px;align-items:center">
        <select id="thFilter" onchange="fetchTradeHistory()" style="background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:4px 8px;font-size:12px">
          <option value="all">全部</option>
          <option value="OPEN">僅開單</option>
          <option value="CLOSE">僅關單</option>
        </select>
        <select id="thSymFilter" onchange="renderTradeHistoryFiltered()" style="background:var(--bg);color:var(--text);border:1px solid var(--border);border-radius:6px;padding:4px 8px;font-size:12px">
          <option value="all">全部幣種</option>
        </select>
        <button class="btn" onclick="fetchTradeHistory()">刷新</button>
      </div>
    </div>
    <div id="thSummary" class="session-bar" style="margin-bottom:8px"></div>
    <div id="tradeHistBox" style="max-height:600px;overflow-y:auto"></div>
  </div>
</section>

<section id="trade" class="panel">
  <div class="card">
    <div class="card-title"><div class="dot-ind"></div>手動開倉</div>
    <form id="tradeForm" class="form-grid" style="margin-bottom:12px">
      <div class="field"><label>模式</label><select name="mode"><option value="auto">auto</option><option value="sim">sim</option><option value="real">real</option></select></div>
      <div class="field"><label>交易對</label><input name="symbol" value="BTCUSDT"/></div>
      <div class="field"><label>方向</label><select name="side"><option value="buy">買入/做多</option><option value="sell">賣出/做空</option></select></div>
      <div class="field"><label>訂單類型</label><select name="order_type"><option value="market">市價</option><option value="limit">限價</option></select></div>
      <div class="field"><label>限價價格</label><input name="price"/></div>
      <div class="field"><label>下單數量</label><input name="size"/></div>
      <div class="field"><label>固定 USD 倉位</label><input name="cost_usd" value="100"/></div>
      <div class="field"><label>槓桿倍數</label><input name="leverage" value="50"/></div>
      <div class="field"><label>停損</label><input name="sl"/></div>
      <div class="field"><label>停利</label><input name="tp"/></div>
    </form>
    <button class="btn btn-primary" onclick="submitOpen()">送出開倉</button>
    <pre id="openRes" style="margin-top:10px;font-size:12px;color:var(--muted);white-space:pre-wrap"></pre>
  </div>
</section>

<section id="logs" class="panel">
  <div class="card">
    <div class="card-title" style="justify-content:space-between">
      <div style="display:flex;align-items:center;gap:8px"><div class="dot-ind"></div>即時日誌</div>
      <button class="btn" onclick="document.getElementById('logBox').innerHTML=''">清除</button>
    </div>
    <div id="logBox" class="log-box mono"></div>
  </div>
</section>

</div><div id="sec-lab" class="main-section">

<div class="session-bar">
  <div>模式: <span style="color:var(--cyan)">MULTI-TF HYPER SNIPER</span></div>
  <div>Structure: <span>3-Bar Fractal | 9 TFs (1m~1D) | Wick &gt; Body x0.6</span></div>
  <div>Capital: <span style="color:var(--orange)">$1000 ONE LIFE | Margin: $250 Fixed</span></div>
  <div>更新間隔: <span>15s</span></div>
</div>

<div id="labUpdateTime" class="lab-update-time">最後更新: --</div>
<div class="kpi-sub lab-monitor-note">Lab 圖卡是市場監控，不代表持倉；只有標示「持倉中」才是實際開倉。</div>

<div id="labCards" class="lab-grid">
  <div class="lab-card status-UNKNOWN"><div class="lab-symbol">載入中...</div></div>
</div>

<div class="row-equal" style="margin-top:12px">
  <div class="card">
    <div class="card-title" style="justify-content:space-between">
      <div style="display:flex;align-items:center;gap:8px"><div class="dot-ind" style="background:var(--cyan)"></div>Sweep 事件紀錄</div>
      <button class="btn" onclick="fetchLabHistory()">刷新</button>
    </div>
    <div id="labHistBox" class="lab-history-box">
      <div class="kpi-sub">載入中...</div>
    </div>
  </div>
  <div class="card">
    <div class="card-title"><div class="dot-ind" style="background:var(--purple)"></div>Liquidity Status</div>
    <div class="chart-box" style="height:260px"><canvas id="labStatusChart"></canvas></div>
  </div>
</div>

</div><div id="sec-charts" class="main-section">
  <div class="session-bar">
    <span style="font-weight:600">Multi-TF Charts</span>
    <select id="chartSymSelect" onchange="loadMultiTFCharts()" style="background:#1e1e2e;color:#cdd6f4;border:1px solid #45475a;border-radius:6px;padding:4px 8px;margin-left:12px">
      <option value="BTCUSDT">BTC/USDT</option>
      <option value="ETHUSDT">ETH/USDT</option>
      <option value="SOLUSDT">SOL/USDT</option>
      <option value="SUIUSDT">SUI/USDT</option>
      <option value="XRPUSDT">XRP/USDT</option>
    </select>
    <button onclick="loadMultiTFCharts()" style="background:var(--accent);color:#000;border:none;border-radius:6px;padding:4px 12px;margin-left:8px;cursor:pointer">Refresh</button>
  </div>
  <div style="display:grid;grid-template-columns:1fr 1fr 1fr;gap:12px;margin-top:12px">
    <div class="card"><div class="card-title"><span style="color:var(--green)">● </span>5m Micro</div><div class="chart-box" style="height:350px"><canvas id="chart5m"></canvas></div></div>
    <div class="card"><div class="card-title"><span style="color:var(--accent)">● </span>15m Execution</div><div class="chart-box" style="height:350px"><canvas id="chart15m"></canvas></div></div>
    <div class="card"><div class="card-title"><span style="color:var(--orange)">● </span>4H Macro</div><div class="chart-box" style="height:350px"><canvas id="chart4h"></canvas></div></div>
  </div>
</div></div><script>
/* ═══════════════════════════════════════════════
   SHARED UTILS
   ═══════════════════════════════════════════════ */
let prevBtc=0,candlesData=[],eqChartInst=null,btcChartInst=null,pnlChartInst=null,symChartInst=null,wlChartInst=null,labStatusChartInst=null;
let openPositionSymbols=new Set();
const n=(v,d=0)=>{const x=Number(v);return Number.isFinite(x)?x:d};
const fmt=(v,dp=2)=>n(v).toLocaleString('en-US',{minimumFractionDigits:dp,maximumFractionDigits:dp});
const fmtUsd=(v)=>'$'+fmt(v);
const isOpenPositionRow=(p)=>{
  if(!p||typeof p!=='object')return false;
  const status=String(p.status||'open').toLowerCase();
  if(status!=='open')return false;
  if(p.close_time||p.closed_at||p.closed===true)return false;
  if(n(p.size,0)<=0)return false;
  if(!String(p.symbol||'').trim())return false;
  return true;
};

function lg(type,msg){
  const el=document.getElementById('logBox');
  if(!el)return;
  const tm=new Date().toTimeString().slice(0,8);
  const cls=type==='ok'?'log-ok':type==='err'?'log-err':'log-info';
  el.innerHTML+=`<div class="log-entry ${cls}">[${tm}] ${type.toUpperCase()} ${msg}</div>`;
  el.scrollTop=el.scrollHeight;
  if(el.children.length>500)el.removeChild(el.firstChild);
}

/* ═══════════════════════════════════════════════
   MAIN TABS
   ═══════════════════════════════════════════════ */
document.querySelectorAll('.main-tab').forEach(b=>b.onclick=()=>{
  document.querySelectorAll('.main-tab').forEach(t=>t.classList.toggle('on',t===b));
  document.querySelectorAll('.main-section').forEach(s=>s.classList.toggle('on',s.id==='sec-'+b.dataset.mtab));
  if(b.dataset.mtab==='lab'){fetchLabState();fetchLabHistory();}
  if(b.dataset.mtab==='trading')setTimeout(()=>{eqChartInst&&eqChartInst.resize();btcChartInst&&btcChartInst.resize()},50);
  if(b.dataset.mtab==='charts') loadMultiTFCharts();
});

/* ═══════════════════════════════════════════════
   SUB-TABS
   ═══════════════════════════════════════════════ */
document.querySelectorAll('.tab').forEach(b=>b.onclick=()=>{
  document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('on',t===b));
  document.querySelectorAll('.panel').forEach(p=>p.classList.toggle('on',p.id===b.dataset.tab));
  if(b.dataset.tab==='training')fetchTraining();
  if(b.dataset.tab==='history')fetchHistory();
  if(b.dataset.tab==='overview')setTimeout(()=>{eqChartInst&&eqChartInst.resize();btcChartInst&&btcChartInst.resize()},50);
});

const chartColors={grid:'rgba(45,58,79,.4)',text:'#6b7280'};
Chart.defaults.color=chartColors.text;
Chart.defaults.borderColor=chartColors.grid;

/* ═══════════════════════════════════════════════
   TRADING: Snapshot / KPIs
   ═══════════════════════════════════════════════ */
async function fetchSnapshot(){
  try{
    const s=await(await fetch('/api/snapshot')).json();
    const badge=document.getElementById('modeBadge');
    badge.textContent=s.mode.toUpperCase();
    badge.className=`badge badge-${s.mode}`;

    const ss=s.session||{};
    document.getElementById('cycle').textContent=ss.cycle||0;
    document.getElementById('gen').textContent=ss.generation||1;
    document.getElementById('sVault').textContent=fmtUsd(ss.vault_balance||0);
    const bn=ss.bullet_number||1;
    const maxB=ss.max_bullets||2;
    document.getElementById('sBullet').textContent='#'+bn;
    document.getElementById('sMaxB').textContent=maxB;
    let ammo='';
    for(let i=1;i<=maxB;i++){
      if(i<bn) ammo+='<span style="color:var(--red)">&#10006;</span> ';
      else if(i===bn) ammo+='<span style="color:var(--green)">&#9679;</span> ';
      else ammo+='<span style="color:var(--muted)">&#9675;</span> ';
    }
    document.getElementById('sAmmo').innerHTML=ammo;
    
    // KPI Updates
    const p=n(s.btc_price,0);
    document.getElementById('kBtc').textContent=p?fmtUsd(p):'--';
    if(prevBtc&&p){
      const d=p-prevBtc;const pct=(d/prevBtc)*100;
      const el=document.getElementById('kBtcCh');
      el.textContent=`${d>=0?'+':''}${fmt(d)} (${fmt(pct,3)}%)`;
      el.className=`kpi-sub ${d>=0?'up':'dn'}`;
    }
    if(p)prevBtc=p;

    const a=s.account||{};
    document.getElementById('kEq').textContent=fmtUsd(a.equity);
    document.getElementById('kAvail').textContent=`可用資金: ${fmtUsd(a.available)}`;

    const np=n(ss.net_profit,0);
    document.getElementById('kProfit').textContent=`${np>=0?'+':''}${fmtUsd(np)}`;
    document.getElementById('kProfit').className=`kpi-value mono ${np>=0?'up':'dn'}`;

    const roi=n(ss.roi_pct,0);
    document.getElementById('kRoi').textContent=`${fmt(roi,2)}%`;
    document.getElementById('kRoi').className=`kpi-value mono ${roi>=0?'up':'dn'}`;

    const upnl=n(a.unrealized_pnl,0);
    document.getElementById('kPnl').textContent=`${upnl>=0?'+':''}${fmtUsd(upnl)}`;
    document.getElementById('kPnl').className=`kpi-value mono ${upnl>=0?'up':'dn'}`;
    document.getElementById('kMargin').textContent=`保證金: ${fmtUsd(a.used_margin)}`;

    const pos=(s.positions||[]).filter(isOpenPositionRow);
    openPositionSymbols = new Set(pos.map(x=>String(x.symbol||'').toUpperCase()).filter(Boolean));
    document.getElementById('kPos').textContent=pos.length;
    const st=s.strategy||{};
    document.getElementById('kAction').textContent=`訊號: ${(st.action||'hold').toUpperCase()}`;

    // Render Cards
    renderPositions(pos);
    renderPnlChart(pos);
    document.getElementById('conn').textContent='連線中';
  }catch(e){
    document.getElementById('conn').textContent='斷線';
    lg('err',`snapshot: ${e.message}`);
  }
}

function renderPositions(arr){
  const sum=document.getElementById('posSummary');
  const pnlSum=arr.reduce((a,p)=>a+n(p.pnl,0),0);
  const marginSum=arr.reduce((a,p)=>a+n(p.margin||p.cost_usd,0),0);
  const openSymbols=[...new Set(arr.map(p=>String(p.symbol||'').toUpperCase()).filter(Boolean))];
  sum.innerHTML=`<div>持倉筆數 <span>${arr.length}</span></div><div>未實現 PnL <span class="${pnlSum>=0?'up':'dn'}">${fmtUsd(pnlSum)}</span></div><div>使用保證金 <span>${fmtUsd(marginSum)}</span></div><div>開倉幣種 <span>${openSymbols.length?openSymbols.join(', '):'無'}</span></div>`;

  const container=document.getElementById('posContainer');
  if(!arr.length){container.innerHTML='<div class="kpi-sub">目前沒有開倉</div>';return;}
  
  let html='';
  arr.forEach(p=>{
    const isLong = (p.side||'').includes('LONG');
    const pnl = n(p.pnl,0);
    const roi = n(p.roi_pct,0);
    const margin = n(p.margin,0);
    const size = n(p.size,0);
    const entry = n(p.entry_price,0);
    const mark = n(p.mark_price, entry); // Use simulated mark price if avail
    const liq = n(p.liq_price, 0);
    const pyr = n(p.pyramid_count,0);
    
    const colorClass = isLong ? 'long' : 'short';
    const pnlClass = pnl >= 0 ? 'up' : 'dn';
    
    html += `
    <div class="pos-card ${colorClass}">
      <div class="pos-pyr">PYR ${pyr}/3</div>
      <div class="pos-header">
        <div class="pos-sym">${p.symbol} <span class="pos-badge ${colorClass}">${p.side}</span> <span class="pos-lev">${n(p.leverage,1)}x</span></div>
      </div>
      <div class="pos-pnl-sec">
        <div class="pos-label">未實現盈虧 (USDT)</div>
        <div class="pos-big-pnl ${pnlClass}">
          ${pnl>=0?'+':''}${fmt(pnl)} <span class="pos-roi ${pnlClass}">${roi>=0?'+':''}${fmt(roi,2)}%</span>
        </div>
      </div>
      <div class="pos-grid">
         <div><div class="pos-label">持倉量</div><div class="pos-val">${fmt(size,4)}</div></div>
         <div><div class="pos-label">保證金 (USDT)</div><div class="pos-val">${fmt(margin)}</div></div>
         <div><div class="pos-label">開倉均價</div><div class="pos-val">${fmt(entry, entry>100?2:4)}</div></div>
         <div><div class="pos-label">標記價格</div><div class="pos-val">${fmt(mark, mark>100?2:4)}</div></div>
         <div><div class="pos-label">強平價格 (預估)</div><div class="pos-val" style="color:var(--orange)">${liq>0?fmt(liq, liq>100?2:4):'--'}</div></div>
         <div><div class="pos-label">保證金率</div><div class="pos-val">--%</div></div>
         <div><div class="pos-label">Max R:R</div><div class="pos-val">${(p.max_rr_achieved||0).toFixed(2)}x</div></div>
         <div><div class="pos-label">MFE</div><div class="pos-val up">+$${(p.max_favorable_excursion||0).toFixed(2)}</div></div>
         <div><div class="pos-label">MAE</div><div class="pos-val dn">-$${(p.max_adverse_excursion||0).toFixed(2)}</div></div>
      </div>
    </div>`;
  });
  container.innerHTML = html;
}

function renderPnlChart(positions){
  const ctx=document.getElementById('pnlChart');if(!ctx)return;
  const labels=positions.map(p=>`${p.symbol} ${(p.side||'').charAt(0)}`);
  const data=positions.map(p=>n(p.pnl,0));
  const colors=data.map(v=>v>=0?'rgba(16,185,129,.8)':'rgba(239,68,68,.8)');
  if(pnlChartInst){pnlChartInst.data.labels=labels;pnlChartInst.data.datasets[0].data=data;pnlChartInst.data.datasets[0].backgroundColor=colors;pnlChartInst.update();return;}
  pnlChartInst=new Chart(ctx,{type:'bar',data:{labels,datasets:[{label:'PnL',data,backgroundColor:colors,borderRadius:4,borderWidth:0}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{grid:{display:false},ticks:{maxRotation:0,font:{size:10}}},y:{grid:{color:chartColors.grid},ticks:{callback:v=>'$'+v}}}}});
}

async function fetchModelSummary(){
  try{
    const [m, ex] = await Promise.all([
      fetch('/api/models').then(r=>r.json()),
      fetch('/api/exit_reasons?limit=1200').then(r=>r.json())
    ]);
    const box=document.getElementById('modelSummary');
    if(box){
      const active=m.active_model||'--';
      const source=m.market_data_source||'--';
      const wickTxt=m.mandatory_wick_entry?`ON (>=${fmt(m.mandatory_wick_ratio||0,2)}x)`:'OFF';
      const fitTxt=fmt(m.model_min_market_fit||0,2);
      const openByModel=Object.entries(m.open_positions_by_model||{}).map(([k,v])=>`${k}:${v}`).join(' | ')||'none';
      box.innerHTML=`Model: <b style="color:var(--cyan)">${active}</b> | Source: <b>${source}</b> | Long Wick: <b>${wickTxt}</b> | Market Fit>=<b>${fitTxt}</b><br/>Open By Model: ${openByModel}`;
    }
    const exBox=document.getElementById('exitReasonSummary');
    if(exBox){
      const reasons=Object.entries(ex.reasons||{}).sort((a,b)=>((b[1]||{}).count||0)-((a[1]||{}).count||0)).slice(0,4);
      const rs=reasons.map(([k,v])=>`${k}: ${v.count} (PnL ${fmtUsd(v.pnl||0)})`).join(' | ') || 'no close data';
      const bm=Object.entries(ex.by_model||{}).map(([k,v])=>`${k}: ${v.count} / ${fmtUsd(v.pnl||0)}`).join(' | ') || 'no model pnl';
      exBox.innerHTML=`Exit Reasons: ${rs}<br/>Model PnL: ${bm}`;
    }
  }catch(e){
    lg('err',`model_summary: ${e.message}`);
  }
}

async function fetchPythonMonitors(){
  try{
    const data = await (await fetch('/api/python_monitors?events_limit=8')).json();
    const box = document.getElementById('pythonMonitorSummary');
    if(!box) return;

    const bot = data.bot || {};
    const opt = data.optimizer || {};
    const reg = data.regime_lab || {};
    const liq = data.liquidity_lab || {};
    const fresh = data.freshness_sec || {};
    const events = Array.isArray(data.major_events) ? data.major_events : [];

    const ageTxt = (v)=> Number.isFinite(Number(v)) ? `${fmt(v,1)}s` : 'n/a';
    const fmtCounts = (obj)=>{
      const parts = Object.entries(obj || {}).map(([k,v])=>`${k}:${v}`);
      return parts.length ? parts.join(' | ') : 'none';
    };

    const statusText = data.is_data_fresh === false
      ? '<span style="color:var(--red);font-weight:700">STALE</span>'
      : '<span style="color:var(--green);font-weight:700">FRESH</span>';

    const symStats = Object.entries(opt.symbol_stats || {})
      .sort((a,b)=>(n((b[1]||{}).total_pnl,0)-n((a[1]||{}).total_pnl,0)))
      .slice(0,3)
      .map(([sym,row])=>`${sym}: WR ${fmt((row||{}).win_rate||0,1)}% | PnL ${fmtUsd((row||{}).total_pnl||0)}`)
      .join(' || ') || 'none';

    const eventText = events.slice(0,3).map(e=>{
      const t = e.time || '--';
      const ev = e.event || 'event';
      const rs = (e.reason || '').toString().slice(0,72);
      return `${t} | ${ev}${rs ? ` | ${rs}` : ''}`;
    }).join('<br/>') || 'no events';

    box.innerHTML =
      `Python Monitors: ${statusText} (max age ${ageTxt(data.max_age_sec)})<br/>`
      + `Freshness: bot=${ageTxt(fresh.bot_state)} | liq=${ageTxt(fresh.liquidity_map)} | regime=${ageTxt(fresh.regime_lab_status)} | opt=${ageTxt(fresh.optimizer_state)}<br/>`
      + `Bot: cycle=${bot.cycle||0} | trades15m=${bot.trades_last_15m||0}/${bot.target_trades_per_15m||0} | open=${bot.open_positions||0} | ROI=${fmt(bot.roi_pct||0,2)}% | PnL=${fmtUsd(bot.net_profit_usd||0)}<br/>`
      + `Optimizer: trades=${opt.total_trades||0} | levAdj=${fmt(opt.leverage_adjustment||0,3)} | riskAdj=${fmt(opt.risk_adjustment||0,3)} | CB=${opt.circuit_breaker_active?'ON':'OFF'}<br/>`
      + `Regime: ${fmtCounts(reg.status_counts)} | danger=${reg.danger_signals_count||0} || Liquidity: ${fmtCounts(liq.status_counts)}<br/>`
      + `Top Symbols: ${symStats}<br/>`
      + `Recent Events:<br/>${eventText}`;
  }catch(e){
    lg('err',`python_monitors: ${e.message}`);
  }
}

async function fetchCloseLogic(){
  try{
    const rows=await(await fetch('/api/close_logic_samples?limit=80')).json();
    const box=document.getElementById('closeLogicBox');
    if(!box)return;
    if(!rows.length){box.innerHTML='<div class="kpi-sub">尚無平倉邏輯資料</div>';return;}
    let h='<table><thead><tr><th>時間</th><th>幣種</th><th>方向</th><th>模型</th><th>Threat</th><th>MFE</th><th>MAE</th><th>RR</th><th>Close</th><th>ROI%</th></tr></thead><tbody>';
    rows.slice().reverse().forEach(r=>{
      const ts=n(r.ts,0)?new Date(n(r.ts,0)*1000).toLocaleString():'';
      const roi=n(r.roi_pct,0);
      h+=`<tr><td class="mono">${ts}</td><td class="mono">${r.symbol||''}</td><td>${(r.side||'').toUpperCase()}</td><td>${r.model_name||''}</td><td class="mono">${fmt(r.threat_score||0,0)}</td><td class="mono up">${fmt(r.mfe||0,2)}</td><td class="mono dn">${fmt(r.mae||0,2)}</td><td class="mono">${fmt(r.max_rr||0,2)}x</td><td>${r.close_reason||'--'}</td><td class="mono ${roi>=0?'up':'dn'}">${fmt(roi,2)}%</td></tr>`;
    });
    h+='</tbody></table>';
    box.innerHTML=h;
  }catch(e){
    lg('err',`close_logic: ${e.message}`);
  }
}

// ... (Rest of charts functions similar to previous code) ...
async function fetchEquityChart(){
  try{
    const items=await(await fetch('/api/history?limit=500')).json();
    const labels=items.map(i=>new Date(n(i.timestamp,0)).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}));
    const eqData=items.map(i=>n((i.account||{}).equity,0));
    const ctx=document.getElementById('eqChart');if(!ctx)return;
    if(eqChartInst){eqChartInst.data.labels=labels;eqChartInst.data.datasets[0].data=eqData;eqChartInst.update();return;}
    eqChartInst=new Chart(ctx,{type:'line',data:{labels,datasets:[{label:'權益 (USDT)',data:eqData,borderColor:'#6366f1',backgroundColor:'rgba(99,102,241,.1)',fill:true,tension:.3,pointRadius:0,borderWidth:2}]},options:{responsive:true,maintainAspectRatio:false,interaction:{intersect:false,mode:'index'},plugins:{legend:{display:true,labels:{boxWidth:12}}},scales:{x:{display:true,grid:{display:false},ticks:{maxTicksLimit:8,font:{size:10}}},y:{grid:{color:chartColors.grid},ticks:{callback:v=>'$'+v}}}}});
  }catch(e){lg('err',`equity chart: ${e.message}`)}
}

async function fetchCandles(){
  try{
    const r=await(await fetch('/api/candles?symbol=BTCUSDT&granularity=15m&limit=80')).json();
    const arr=(r||[]).map(c=>({t:n(c[0]),o:n(c[1]),h:n(c[2]),l:n(c[3]),c:n(c[4])})).sort((a,b)=>a.t-b.t);
    candlesData=arr;
    renderBtcChart(arr);
  }catch(e){lg('err',`candles: ${e.message}`)}
}

function renderBtcChart(arr){
  const ctx=document.getElementById('btcChart');if(!ctx)return;
  const labels=arr.map(x=>new Date(x.t).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'}));
  const close=arr.map(x=>x.c);
  if(btcChartInst){btcChartInst.data.labels=labels;btcChartInst.data.datasets[0].data=close;btcChartInst.update();return;}
  btcChartInst=new Chart(ctx,{type:'line',data:{labels,datasets:[{label:'BTC/USDT',data:close,borderColor:'#f59e0b',backgroundColor:'rgba(245,158,11,.12)',fill:true,tension:.25,pointRadius:0,borderWidth:2}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:true,labels:{boxWidth:12}}},scales:{x:{grid:{display:false},ticks:{maxTicksLimit:8,font:{size:10}}},y:{grid:{color:chartColors.grid},ticks:{callback:v=>'$'+v}}}}});
}

// ... (Training stats functions similar to previous code) ...
async function fetchTraining(){
  try{
    const s=await(await fetch('/api/training_stats')).json();
    document.getElementById('trainStats').innerHTML=`
      <div class="stats-grid">
        <div class="stat-card"><div class="stat-label">開倉筆數</div><div class="stat-val">${s.opens||0}</div></div>
        <div class="stat-card"><div class="stat-label">平倉筆數</div><div class="stat-val">${s.closes||0}</div></div>
        <div class="stat-card"><div class="stat-label">勝率</div><div class="stat-val ${n(s.win_rate)>=50?'up':'dn'}">${fmt(s.win_rate||0,1)}%</div></div>
        <div class="stat-card"><div class="stat-label">總 PnL</div><div class="stat-val ${n(s.total_pnl)>=0?'up':'dn'}">${fmtUsd(s.total_pnl||0)}</div></div>
      </div>`;
    renderSymChart(s.by_symbol||{});
    renderWlChart(s.wins||0,s.losses||0);
    const rc=document.getElementById('recentCloses');
    if(rc)rc.innerHTML=renderRecentCloses(s.recent_closes||[]);
    const bh=document.getElementById('brokerHistory');
    if(bh)bh.innerHTML=renderBrokerHistory(s.broker_closes||[]);
    fetchCloseLogic();
  }catch(e){lg('err',`training: ${e.message}`)}
}

// ... (Other functions: renderSymChart, renderWlChart, renderRecentCloses, renderBrokerHistory, fetchHistory, submitOpen, refreshAll, fetchLabState, renderLabStatusChart, fetchLabHistory) ...
// These remain identical to the previous version but ensure fetchTraining and others are defined. 
// I will include the critical missing definitions to ensure it runs out of box.

function renderSymChart(bySymbol){
  const ctx=document.getElementById('symChart');if(!ctx)return;
  const labels=Object.keys(bySymbol);
  const data=labels.map(k=>n((bySymbol[k]||{}).pnl,0));
  const colors=data.map(v=>v>=0?'rgba(16,185,129,.8)':'rgba(239,68,68,.8)');
  if(symChartInst){symChartInst.data.labels=labels;symChartInst.data.datasets[0].data=data;symChartInst.data.datasets[0].backgroundColor=colors;symChartInst.update();return;}
  symChartInst=new Chart(ctx,{type:'bar',data:{labels,datasets:[{label:'PnL',data,backgroundColor:colors,borderRadius:4,borderWidth:0}]},options:{responsive:true,maintainAspectRatio:false,plugins:{legend:{display:false}},scales:{x:{grid:{display:false},ticks:{font:{size:10}}},y:{grid:{color:chartColors.grid},ticks:{callback:v=>'$'+v}}}}});
}

function renderWlChart(wins,losses){
  const ctx=document.getElementById('wlChart');if(!ctx)return;
  if(wlChartInst){wlChartInst.data.datasets[0].data=[wins,losses];wlChartInst.update();return;}
  wlChartInst=new Chart(ctx,{type:'doughnut',data:{labels:['勝','敗'],datasets:[{data:[wins,losses],backgroundColor:['rgba(16,185,129,.8)','rgba(239,68,68,.8)'],borderWidth:0,hoverOffset:8}]},options:{responsive:true,maintainAspectRatio:false,cutout:'65%',plugins:{legend:{position:'bottom',labels:{padding:16,boxWidth:12}}}}});
}

function renderRecentCloses(rows){
  if(!rows.length) return '<div class="kpi-sub">暫無資料</div>';
  let h='<table><thead><tr><th>時間</th><th>交易對</th><th>方向</th><th>進場</th><th>平倉</th><th>PnL</th><th>ROI%</th><th>保證金</th><th>原因</th><th>槓桿</th></tr></thead><tbody>';
  rows.slice().reverse().forEach(c=>{
    const roi=n(c.roi_pct,0);
    h+=`<tr><td class="mono">${c.timestamp?new Date(c.timestamp).toLocaleString():''}</td><td class="mono" style="font-weight:600">${c.symbol||''}</td><td class="${(c.side||'').includes('buy')?'pos-long':'pos-short'}">${(c.side||'').toUpperCase()}</td><td class="mono">${fmt(c.entry_price||0)}</td><td class="mono">${fmt(c.close_price||0)}</td><td class="mono ${n(c.pnl)>=0?'up':'dn'}">${fmt(c.pnl||0)}</td><td class="mono ${roi>=0?'up':'dn'}">${fmt(roi,2)}%</td><td class="mono">${fmtUsd(c.margin||0)}</td><td>${c.close_reason||''}</td><td class="mono">${n(c.leverage,1)}x</td></tr>`;
  });
  h+='</tbody></table>';
  return h;
}

function renderBrokerHistory(rows){
  if(!rows.length) return '<div class="kpi-sub">暫無資料</div>';
  let h='<table><thead><tr><th>開倉時間</th><th>平倉時間</th><th>交易對</th><th>方向</th><th>進場</th><th>平倉</th><th>數量</th><th>PnL</th><th>ROI%</th><th>保證金</th><th>原因</th><th>槓桿</th></tr></thead><tbody>';
  rows.slice().reverse().forEach(c=>{
    const roi=n(c.roi_pct,0);
    const ot=c.open_time||'';
    const ct=c.close_time||'';
    h+=`<tr><td class="mono">${ot?new Date(ot).toLocaleString():''}</td><td class="mono">${ct?new Date(ct).toLocaleString():''}</td><td class="mono" style="font-weight:600">${c.symbol||''}</td><td class="${(c.side||'').includes('buy')?'pos-long':'pos-short'}">${(c.side||'').toUpperCase()}</td><td class="mono">${fmt(c.entry_price||0)}</td><td class="mono">${fmt(c.close_price||0)}</td><td class="mono">${fmt(c.size||0,4)}</td><td class="mono ${n(c.pnl)>=0?'up':'dn'}">${fmt(c.pnl||0)}</td><td class="mono ${roi>=0?'up':'dn'}">${fmt(roi,2)}%</td><td class="mono">${fmtUsd(c.margin||0)}</td><td>${c.close_reason||''}</td><td class="mono">${n(c.leverage,1)}x</td></tr>`;
  });
  h+='</tbody></table>';
  return h;
}

let _tradeHistoryData=[];
function _fmtDuration(sec){
  if(!sec||sec<=0)return '--';
  if(sec<60)return Math.round(sec)+'s';
  if(sec<3600)return Math.round(sec/60)+'m';
  return (sec/3600).toFixed(1)+'h';
}
function _reasonClass(r){
  if(!r)return '';
  const rl=r.toUpperCase();
  if(rl==='TP')return 'reason-tp';
  if(rl==='SL')return 'reason-sl';
  if(rl.startsWith('THREAT')||rl.startsWith('SMC')||rl.startsWith('IMPATIENT')||rl.startsWith('ZOMBIE'))return 'reason-smc';
  return '';
}
async function fetchTradeHistory(){
  try{
    const filter=document.getElementById('thFilter')?.value||'all';
    const items=await(await fetch('/api/trade_history?limit=1000')).json();
    _tradeHistoryData=items;
    // Populate symbol filter
    const syms=new Set();
    items.forEach(x=>syms.add(x.symbol));
    const symSel=document.getElementById('thSymFilter');
    const curVal=symSel?.value||'all';
    if(symSel){
      let opts='<option value="all">全部幣種</option>';
      [...syms].sort().forEach(s=>{opts+=`<option value="${s}">${s}</option>`;});
      symSel.innerHTML=opts;
      symSel.value=curVal;
    }
    renderTradeHistoryFiltered();
  }catch(e){lg('err',`trade_history: ${e.message}`)}
}
function renderTradeHistoryFiltered(){
  const filter=document.getElementById('thFilter')?.value||'all';
  const symFilter=document.getElementById('thSymFilter')?.value||'all';
  let items=_tradeHistoryData;
  if(filter!=='all')items=items.filter(x=>x.event===filter);
  if(symFilter!=='all')items=items.filter(x=>x.symbol===symFilter);
  const box=document.getElementById('tradeHistBox');
  const sumBox=document.getElementById('thSummary');
  if(!items.length){box.innerHTML='<div class="kpi-sub">暫無資料</div>';sumBox.innerHTML='';return;}
  // Summary stats
  const closes=items.filter(x=>x.event==='CLOSE');
  const opens=items.filter(x=>x.event==='OPEN');
  const totalPnl=closes.reduce((s,c)=>s+n(c.pnl,0),0);
  const wins=closes.filter(c=>n(c.pnl,0)>0).length;
  const losses=closes.filter(c=>n(c.pnl,0)<0).length;
  const wr=(wins+losses)>0?(wins/(wins+losses)*100):0;
  const avgDur=closes.length?closes.reduce((s,c)=>s+n(c.duration_sec,0),0)/closes.length:0;
  sumBox.innerHTML=`<div>開單: <span style="color:var(--green)">${opens.length}</span></div>`
    +`<div>關單: <span style="color:var(--red)">${closes.length}</span></div>`
    +`<div>勝率: <span style="color:${wr>=50?'var(--green)':'var(--red)'}"><b>${fmt(wr,1)}%</b></span> (${wins}W/${losses}L)</div>`
    +`<div>總 PnL: <span class="${totalPnl>=0?'up':'dn'}"><b>${fmtUsd(totalPnl)}</b></span></div>`
    +`<div>平均持倉: <span>${_fmtDuration(avgDur)}</span></div>`;
  // Render rows
  let h='<div class="th-header"><span style="min-width:40px">事件</span><span style="min-width:140px">時間</span><span style="min-width:80px">交易對</span><span style="min-width:45px">方向</span><span style="min-width:80px">進場價</span><span style="min-width:80px">平倉價</span><span style="min-width:70px">PnL</span><span style="min-width:50px">ROI%</span><span>詳細</span></div>';
  items.forEach(x=>{
    const isOpen=x.event==='OPEN';
    const isWin=n(x.pnl,0)>0;
    const rowCls=isOpen?'th-open':('th-close'+(isWin?' th-win':' th-loss'));
    const evCls=isOpen?'ev-open':('ev-close'+(isWin?' ev-win':''));
    const ts=x.timestamp?new Date(x.timestamp).toLocaleString():'--';
    const sideCls=x.side==='buy'?'side-buy':'side-sell';
    const sideLabel=x.side==='buy'?'LONG':'SHORT';
    const ep=x.entry_price?fmt(x.entry_price,x.entry_price>100?2:4):'--';
    h+=`<div class="th-row ${rowCls}">`;
    h+=`<span class="th-event ${evCls}">${isOpen?'開單':'關單'}</span>`;
    h+=`<span class="th-time">${ts}</span>`;
    h+=`<span class="th-sym">${x.symbol||''}</span>`;
    h+=`<span class="th-side ${sideCls}">${sideLabel}</span>`;
    h+=`<span class="th-price">${ep}</span>`;
    if(isOpen){
      h+=`<span class="th-price" style="color:var(--muted)">--</span>`;
      h+=`<span class="th-pnl" style="color:var(--muted)">--</span>`;
      h+=`<span style="min-width:50px;color:var(--muted)">--</span>`;
      h+=`<span class="th-detail">`;
      if(x.leverage)h+=`<span>${x.leverage}x</span>`;
      if(x.sl)h+=`<span>SL:${fmt(x.sl,x.sl>100?2:4)}</span>`;
      if(x.tp)h+=`<span>TP:${fmt(x.tp,x.tp>100?2:4)}</span>`;
      if(x.margin)h+=`<span>$${fmt(x.margin,1)}</span>`;
      if(x.tag)h+=`<span class="th-tag">${x.tag}</span>`;
      if(x.exit_mode)h+=`<span class="th-tag">${x.exit_mode}</span>`;
      h+=`</span>`;
    }else{
      const cp=x.close_price?fmt(x.close_price,x.close_price>100?2:4):'--';
      const pnl=n(x.pnl,0);
      const roi=n(x.roi_pct,0);
      h+=`<span class="th-price">${cp}</span>`;
      h+=`<span class="th-pnl ${pnl>=0?'up':'dn'}">${pnl>=0?'+':''}${fmt(pnl,2)}</span>`;
      h+=`<span class="mono" style="min-width:50px;font-size:11px;font-weight:600;${roi>=0?'color:var(--green)':'color:var(--red)'}">${roi>=0?'+':''}${fmt(roi,1)}%</span>`;
      h+=`<span class="th-detail">`;
      if(x.close_reason){h+=`<span class="th-reason ${_reasonClass(x.close_reason)}">${x.close_reason}</span>`;}
      if(x.duration_sec)h+=`<span>${_fmtDuration(x.duration_sec)}</span>`;
      if(x.leverage)h+=`<span>${x.leverage}x</span>`;
      if(x.mfe)h+=`<span style="color:var(--green)">MFE:+$${fmt(x.mfe,2)}</span>`;
      if(x.mae)h+=`<span style="color:var(--red)">MAE:-$${fmt(x.mae,2)}</span>`;
      if(x.max_rr)h+=`<span>RR:${fmt(x.max_rr,2)}x</span>`;
      if(x.pyramid_count)h+=`<span style="color:var(--cyan)">Pyr:${x.pyramid_count}</span>`;
      if(x.smc_signals&&x.smc_signals.length)h+=`<span style="color:var(--accent)">${x.smc_signals.join(',')}</span>`;
      h+=`</span>`;
    }
    h+=`</div>`;
  });
  box.innerHTML=h;
}
async function fetchHistory(){
  // Legacy function - now calls fetchTradeHistory
  await fetchTradeHistory();
}

async function submitOpen(){
  const fd=new FormData(document.getElementById('tradeForm'));
  const p=Object.fromEntries(fd.entries());
  ['price','size','cost_usd','leverage','sl','tp'].forEach(k=>{if(p[k]==='')delete p[k]});
  const out=document.getElementById('openRes');
  out.textContent='送出中...';
  try{
    const r=await fetch('/api/open_position',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)});
    const d=await r.json();
    out.textContent=JSON.stringify(d,null,2);
    if(r.ok){lg('ok','開倉成功');fetchSnapshot();fetchHistory();}
    else{lg('err','開倉失敗')}
  }catch(e){out.textContent=e.message;lg('err',`open: ${e.message}`)}
}

function refreshAll(){fetchSnapshot();fetchCandles();fetchEquityChart();fetchHistory();fetchTraining();fetchModelSummary();fetchPythonMonitors();fetchCloseLogic();}

async function fetchLabState(){
  try{
    const s=await(await fetch('/api/lab_state')).json();
    document.getElementById('labUpdateTime').textContent=`最後更新: ${s.last_update||'--'}`;
    const symbols=s.symbols||{};
    const box=document.getElementById('labCards');
    let html='';
    const statusCounts={SWEEP_DETECTED:0,MONITORING:0};
    const trendCounts={BULLISH:0,BEARISH:0,SIDEWAYS:0};
    for(const[sym,d]of Object.entries(symbols)){
      const st=d.status||'UNKNOWN';
      const isOpen=openPositionSymbols.has(String(sym||'').toUpperCase());
      const posCls=isOpen?'lab-pos-open':'lab-pos-flat';
      const posTxt=isOpen?'持倉中':'監控中(無倉)';
      if(statusCounts.hasOwnProperty(st))statusCounts[st]++;
      const trend=d.trend||'SIDEWAYS';
      if(trendCounts.hasOwnProperty(trend))trendCounts[trend]++;
      const poolUp=d.pool_up;
      const poolDn=d.pool_down;
      const rangePct=d.pool_range_pct;
      const poolUpType=d.pool_up_type||'';
      const poolDnType=d.pool_down_type||'';
      const swHigh=d.swing_high;
      const swLow=d.swing_low;
      const price=d.price;
      const sweep=d.active_sweep;
      const sweepTf=d.active_sweep_tf||'';
      const tfs=d.timeframes||{};
      html+=`<div class="lab-card status-${st}">`;
      html+=`<div class="lab-symbol">${sym} <span class="lab-status-badge lab-status-${st}">${st==='SWEEP_DETECTED'?'SWEEP':'MONITOR'}</span> <span class="lab-pos-pill ${posCls}">${posTxt}</span></div>`;
      const tfTrends=['1m','5m','15m','1H','4H','1D'].map(t=>{const td=tfs[t]||{};if(!td.price)return '';const tr=td.trend||'?';const hasSw=td.active_sweep?'*':'';return `<span class="lab-trend-badge lab-trend-${tr}" style="font-size:9px;padding:1px 4px;margin:0 1px;">${t}:${tr.slice(0,1)}${hasSw}</span>`}).join('');
      html+=`<div style="margin-bottom:4px">${tfTrends}</div>`;
      html+=`<div class="lab-price mono">Price: ${price?fmt(price,price>100?2:4):'--'}</div>`;
      if(swHigh||swLow){
        const fmtSH=swHigh?fmt(swHigh,swHigh>100?2:4):'--';
        const fmtSL=swLow?fmt(swLow,swLow>100?2:4):'--';
        html+=`<div class="lab-swing-row"><span style="color:var(--red)">Swing H: ${fmtSH}</span> <span style="color:var(--green)">Swing L: ${fmtSL}</span></div>`;
      }
      html+=`<div class="lab-indicators">`;
      html+=`<div class="lab-ind"><div class="lab-ind-label" style="color:var(--red)">POOL HIGH ${poolUpType?'<span class="lab-pool-type '+poolUpType+'">'+poolUpType.replace('_',' ')+'</span>':''}</div><div class="lab-ind-value mono" style="color:var(--red)">${poolUp?fmt(poolUp,poolUp>100?2:4):'--'}</div></div>`;
      html+=`<div class="lab-ind"><div class="lab-ind-label" style="color:var(--green)">POOL LOW ${poolDnType?'<span class="lab-pool-type '+poolDnType+'">'+poolDnType.replace('_',' ')+'</span>':''}</div><div class="lab-ind-value mono" style="color:var(--green)">${poolDn?fmt(poolDn,poolDn>100?2:4):'--'}</div></div>`;
      html+=`<div class="lab-ind"><div class="lab-ind-label" style="color:var(--cyan)">RANGE %</div><div class="lab-ind-value mono" style="color:var(--cyan)">${rangePct!==null&&rangePct!==undefined?fmt(rangePct,2)+'%':'--'}</div></div>`;
      html+=`</div>`;
      if(poolUp&&poolDn&&price){
        const range=poolUp-poolDn;
        const pricePct=range>0?((price-poolDn)/range*100):50;
        html+=`<div class="lab-pool-bar"><div class="lab-pool-marker pool-down"></div><div class="lab-pool-marker price" style="left:${Math.min(100,Math.max(0,pricePct))}%"></div><div class="lab-pool-marker pool-up"></div></div>`;
      }
      if(sweep){
        const dir=sweep.direction||'';
        const side=sweep.suggested_side||'';
        const conf=sweep.confidence?Math.round(sweep.confidence*100)+'%':'--';
        const vol=sweep.vol_ratio?fmt(sweep.vol_ratio,1)+'x':'--';
        const wick=sweep.wick_ratio?fmt(sweep.wick_ratio,1)+'x':'--';
        const sweepP=sweep.sweep_price?fmt(sweep.sweep_price,sweep.sweep_price>100?2:4):'--';
        const cls=dir==='DOWN'?'lab-sweep-down':'lab-sweep-up';
        const signal=side==='buy'?'LONG Signal':'SHORT Signal';
        const invLvl=dir==='DOWN'?(sweep.sweep_candle_low?fmt(sweep.sweep_candle_low,sweep.sweep_candle_low>100?2:4):'--'):(sweep.sweep_candle_high?fmt(sweep.sweep_candle_high,sweep.sweep_candle_high>100?2:4):'--');
        html+=`<div class="lab-sweep-alert ${cls}">&#127754; [${sweepTf.toUpperCase()}] SWEEP ${dir} @ ${sweepP} | Wick: ${wick} | Vol: ${vol} | Conf: ${conf} | ${signal}</div>`;
        html+=`<div style="font-size:11px;color:var(--orange);padding:2px 8px;">&#128274; Invalidation: ${invLvl}</div>`;
      }
      html+=`</div>`;
    }
    if(!html)html='<div class="kpi-sub">Liquidity Lab 尚未產出資料。確認 liquidity_lab.py 正在執行。</div>';
    box.innerHTML=html;
    renderLabStatusChart(trendCounts);
  }catch(e){
    document.getElementById('labCards').innerHTML=`<div class="kpi-sub" style="color:var(--red)">Lab 資料載入失敗: ${e.message}</div>`;
  }
}

function renderLabStatusChart(counts){
  const ctx=document.getElementById('labStatusChart');if(!ctx)return;
  const labels=['BULLISH','BEARISH','SIDEWAYS'];
  const data=[counts.BULLISH||0,counts.BEARISH||0,counts.SIDEWAYS||0];
  const colors=['rgba(16,185,129,.8)','rgba(239,68,68,.8)','rgba(107,114,128,.8)'];
  if(labStatusChartInst){labStatusChartInst.data.labels=labels;labStatusChartInst.data.datasets[0].data=data;labStatusChartInst.data.datasets[0].backgroundColor=colors;labStatusChartInst.update();return;}
  labStatusChartInst=new Chart(ctx,{type:'doughnut',data:{labels,datasets:[{data,backgroundColor:colors,borderWidth:0,hoverOffset:8}]},options:{responsive:true,maintainAspectRatio:false,cutout:'60%',plugins:{legend:{position:'bottom',labels:{padding:12,boxWidth:12,font:{size:11}}}}}});
}

async function fetchLabHistory(){
  try{
    const items=await(await fetch('/api/lab_history?limit=100')).json();
    const box=document.getElementById('labHistBox');
    if(!items.length){box.innerHTML='<div class="kpi-sub">尚無 Sweep 事件紀錄</div>';return;}
    let html='';
    items.slice().reverse().forEach(x=>{
      const dir=x.direction||'';
      const typeCls=dir==='DOWN'?'lab-hist-down':'lab-hist-up';
      const signal=x.suggested_side==='buy'?'LONG':'SHORT';
      const conf=x.confidence?Math.round(x.confidence*100)+'%':'--';
      const vol=x.vol_ratio?fmt(x.vol_ratio,1)+'x':'';
      const time=x.time?x.time.split('T')[1]?.slice(0,8)||x.time:'--';
      html+=`<div class="lab-hist-entry">`;
      html+=`<div class="lab-hist-time mono">${time}</div>`;
      html+=`<div class="lab-hist-sym">${x.symbol||'?'}</div>`;
      html+=`<div class="lab-hist-type ${typeCls}">&#127754; SWEEP ${dir}</div>`;
      const wick=x.wick_ratio?'Wick: '+fmt(x.wick_ratio,1)+'x':'';
      const histTrend=x.trend||'';
      const poolType=x.pool_type||'';
      html+=`<div class="lab-hist-detail">${signal} | Conf: ${conf} | Vol: ${vol}${wick?' | '+wick:''}</div>`;
      html+=`<div class="mono" style="color:var(--muted);font-size:11px">${x.price?fmt(x.price,x.price>100?2:4):''} ${x.sweep_price?'(sweep: '+fmt(x.sweep_price,x.sweep_price>100?2:4)+')':''} ${histTrend?'<span class="lab-trend-badge lab-trend-'+histTrend+'" style="font-size:9px;padding:1px 6px;">'+histTrend+'</span>':''} ${poolType?'<span class="lab-pool-type '+poolType+'" style="font-size:9px;">'+poolType.replace('_',' ')+'</span>':''}</div>`;
      html+=`</div>`;
    });
    box.innerHTML=html;
  }catch(e){
    document.getElementById('labHistBox').innerHTML=`<div class="kpi-sub" style="color:var(--red)">載入失敗: ${e.message}</div>`;
  }
}

/* ═══════════════════════════════════════════════
   INIT & INTERVALS
   ═══════════════════════════════════════════════ */
setInterval(()=>{document.getElementById('clock').textContent=new Date().toTimeString().slice(0,8)},1000);
fetchSnapshot();fetchCandles();fetchEquityChart();fetchHistory();fetchModelSummary();
setTimeout(fetchPythonMonitors,900);
setTimeout(fetchTraining,500);
setTimeout(fetchCloseLogic,700);
setTimeout(()=>{fetchLabState();fetchLabHistory()},1000);
setInterval(fetchSnapshot,3000);
setInterval(()=>{fetchCandles();fetchEquityChart()},30000);
setInterval(fetchHistory,15000);
setInterval(fetchModelSummary,15000);
setInterval(fetchPythonMonitors,15000);
setInterval(fetchCloseLogic,30000);
setInterval(fetchLabState,15000);
setInterval(fetchLabHistory,30000);

// ── MULTI-TF OHLC CHARTS ──
let chart5mInst=null, chart15mInst=null, chart4hInst=null;

function renderOHLC(canvasId, existing, data, tfLabel) {
    const ctx = document.getElementById(canvasId);
    if (!ctx || !data || !data.length) return existing;

    const labels = data.map(x => {
        const d = new Date(x.t);
        return d.getHours().toString().padStart(2,'0') + ':' + d.getMinutes().toString().padStart(2,'0');
    });

    const wickData = data.map(x => [x.l, x.h]);
    const bodyData = data.map(x => [Math.min(x.o, x.c), Math.max(x.o, x.c)]);
    const wickColors = data.map(x => x.c >= x.o ? 'rgba(16,185,129,0.4)' : 'rgba(239,68,68,0.4)');
    const bodyColors = data.map(x => x.c >= x.o ? 'rgba(16,185,129,0.9)' : 'rgba(239,68,68,0.9)');

    if (existing) existing.destroy();
    return new Chart(ctx, {
        type: 'bar',
        data: {
            labels,
            datasets: [
                { label:'Wick', data:wickData, backgroundColor:wickColors, barPercentage:0.15, categoryPercentage:1.0 },
                { label:'Body', data:bodyData, backgroundColor:bodyColors, barPercentage:0.7, categoryPercentage:1.0 }
            ]
        },
        options: {
            responsive:true, maintainAspectRatio:false,
            plugins: { legend:{display:false}, title:{display:true, text:tfLabel, color:'#cdd6f4'} },
            scales: {
                x: { grid:{display:false}, ticks:{maxTicksLimit:10, font:{size:9}, maxRotation:0, color:'#6c7086'}, stacked:true },
                y: { grid:{color:'rgba(108,112,134,0.2)'}, ticks:{font:{size:9}, color:'#6c7086'}, stacked:false }
            }
        }
    });
}

async function loadMultiTFCharts() {
    const sym = document.getElementById('chartSymSelect')?.value || 'BTCUSDT';
    try {
        const [r5, r15, r4] = await Promise.all([
            fetch('/api/candles?symbol='+sym+'&granularity=5m&limit=80').then(r=>r.json()),
            fetch('/api/candles?symbol='+sym+'&granularity=15m&limit=80').then(r=>r.json()),
            fetch('/api/candles?symbol='+sym+'&granularity=4H&limit=80').then(r=>r.json()),
        ]);
        const parse = arr => (arr||[]).map(c=>({t:Number(c[0]),o:Number(c[1]),h:Number(c[2]),l:Number(c[3]),c:Number(c[4])})).sort((a,b)=>a.t-b.t);
        chart5mInst = renderOHLC('chart5m', chart5mInst, parse(r5), sym+' 5m');
        chart15mInst = renderOHLC('chart15m', chart15mInst, parse(r15), sym+' 15m');
        chart4hInst = renderOHLC('chart4h', chart4hInst, parse(r4), sym+' 4H');
    } catch(e) { console.error('Chart load error:', e); }
}

setInterval(() => {
    const chartTab = document.querySelector('.main-tab[data-mtab="charts"]');
    if (chartTab && chartTab.classList.contains('on')) loadMultiTFCharts();
}, 30000);
</script>
</body>
</html>"""


class MonitorHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._respond(200, "text/html", DASHBOARD_HTML)
            return

        if path == "/api/snapshot":
            self._respond(200, "application/json", json.dumps(get_unified_snapshot(), ensure_ascii=False))
            return

        if path == "/api/status":
            self._respond(200, "application/json", json.dumps(get_real_status(), ensure_ascii=False))
            return

        if path == "/api/bot_state":
            self._respond(200, "application/json", json.dumps(get_bot_state(), ensure_ascii=False))
            return

        if path == "/api/candles":
            params = parse_qs(parsed.query)
            symbol = params.get("symbol", ["BTCUSDT"])[0]
            granularity = params.get("granularity", ["15m"])[0]
            limit = int(params.get("limit", ["80"])[0])
            self._respond(200, "application/json", json.dumps(get_candles(symbol, granularity, limit), ensure_ascii=False))
            return

        if path == "/api/history":
            params = parse_qs(parsed.query)
            limit = int(params.get("limit", ["200"])[0])
            self._respond(200, "application/json", json.dumps(read_snapshot_history(limit), ensure_ascii=False))
            return

        if path == "/api/paper_trades":
            params = parse_qs(parsed.query)
            limit = int(params.get("limit", ["500"])[0])
            self._respond(200, "application/json", json.dumps(read_paper_trades(limit), ensure_ascii=False))
            return

        if path == "/api/training_stats":
            self._respond(200, "application/json", json.dumps(get_training_stats(), ensure_ascii=False))
            return

        if path == "/api/models":
            self._respond(200, "application/json", json.dumps(get_model_status(), ensure_ascii=False))
            return

        if path == "/api/python_monitors":
            params = parse_qs(parsed.query)
            events_limit = int(params.get("events_limit", ["20"])[0])
            self._respond(200, "application/json", json.dumps(get_python_monitors(events_limit), ensure_ascii=False))
            return

        if path == "/api/close_logic_samples":
            params = parse_qs(parsed.query)
            limit = int(params.get("limit", ["200"])[0])
            self._respond(200, "application/json", json.dumps(get_close_logic_samples(limit), ensure_ascii=False))
            return

        if path == "/api/exit_reasons":
            params = parse_qs(parsed.query)
            limit = int(params.get("limit", ["1000"])[0])
            self._respond(200, "application/json", json.dumps(get_exit_reasons(limit), ensure_ascii=False))
            return

        if path == "/api/liquidation_heatmap":
            params = parse_qs(parsed.query)
            symbol = params.get("symbol", ["BTCUSDT"])[0]
            self._respond(200, "application/json", json.dumps(get_liquidation_heatmap(symbol), ensure_ascii=False))
            return

        if path == "/api/lab_state":
            self._respond(200, "application/json", json.dumps(get_lab_state(), ensure_ascii=False))
            return

        if path == "/api/lab_history":
            params = parse_qs(parsed.query)
            limit = int(params.get("limit", ["100"])[0])
            self._respond(200, "application/json", json.dumps(get_lab_history(limit), ensure_ascii=False))
            return

        if path == "/api/trade_history":
            params = parse_qs(parsed.query)
            limit = int(params.get("limit", ["500"])[0])
            self._respond(200, "application/json", json.dumps(get_trade_history(limit), ensure_ascii=False))
            return

        self._respond(404, "application/json", json.dumps({"ok": False, "error": "Not Found"}))

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/open_position":
            self._respond(404, "application/json", json.dumps({"ok": False, "error": "Not Found"}))
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            payload = json.loads(raw.decode("utf-8") or "{}")

            req_mode = (payload.get("mode") or "auto").lower()
            has_virtual = bool(get_bot_state().get("virtual_account"))
            if req_mode == "auto":
                mode = "sim" if has_virtual else "real"
            elif req_mode in ("sim", "real"):
                mode = req_mode
            else:
                raise ValueError("mode must be auto/sim/real")

            if mode == "sim":
                result = open_sim_position(payload)
            else:
                result = open_real_position(payload)
            self._respond(200, "application/json", json.dumps(result, ensure_ascii=False))
        except Exception as e:
            self._respond(400, "application/json", json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))

    def _respond(self, code, content_type, body):
        self.send_response(code)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


def main():
    port = int(os.environ.get("MONITOR_PORT", "8899"))
    server = HTTPServer(("0.0.0.0", port), MonitorHandler)
    print("=" * 56)
    print("OPENCLAW Live Monitor v2")
    print(f"http://localhost:{port}")
    print("API: /api/snapshot /api/history /api/training_stats")
    print("     /api/models /api/python_monitors /api/close_logic_samples /api/exit_reasons")
    print("     /api/liquidation_heatmap /api/lab_state /api/lab_history /api/candles")
    print("     /api/paper_trades /api/open_position /api/trade_history")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.server_close()


if __name__ == "__main__":
    main()
