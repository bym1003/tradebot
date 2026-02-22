"""Strategy Archiver — snapshot strategy files + trade stats before modifications."""

import json
import os
import re
import shutil
from datetime import datetime

WORKSPACE_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ARCHIVE_DIR = os.path.join(WORKSPACE_ROOT, "strategy_archives")
SCRIPTS_DIR = os.path.join(WORKSPACE_ROOT, "scripts")
LOG_DIR = os.path.join(
    WORKSPACE_ROOT, "runs", "2026-02-12T15-43-57Z-train01", "logs"
)

# Files to copy into every archive
STRATEGY_FILES = [
    os.path.join(SCRIPTS_DIR, "openclaw_strategy.py"),
    os.path.join(SCRIPTS_DIR, "trade_bot.py"),
    os.path.join(SCRIPTS_DIR, "virtual_broker.py"),
]

OPTIMIZER_STATE_PATH = os.path.join(LOG_DIR, "optimizer_state.json")
BROKER_STATE_PATH = os.path.join(LOG_DIR, "virtual_broker.json")


def _read_json(path):
    """Read a JSON file, return {} on failure."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _extract_constants(trade_bot_path):
    """Regex-extract key constants from trade_bot.py."""
    constants = {}
    patterns = {
        "SESSION_PRINCIPAL_USD": r"SESSION_PRINCIPAL_USD\s*=\s*([\d.]+)",
        "FIXED_ORDER_COST_USD": r"FIXED_ORDER_COST_USD\s*=\s*([\d.]+)",
        "BASE_LEVERAGE": r"BASE_LEVERAGE\s*=\s*(\d+)",
        "MAX_OPEN_PER_SYMBOL": r"MAX_OPEN_PER_SYMBOL\s*=\s*(\d+)",
        "MAX_OPEN_TOTAL": r"MAX_OPEN_TOTAL\s*=\s*(\d+)",
        "PROBE_CONFIDENCE_THRESHOLD": r"PROBE_CONFIDENCE_THRESHOLD\s*=\s*([\d.]+)",
        "PROBE_MARGIN_USD": r"PROBE_MARGIN_USD\s*=\s*([\d.]+)",
        "PROBE_LEVERAGE": r"PROBE_LEVERAGE\s*=\s*(\d+)",
        "PROBE_SL_PCT": r"PROBE_SL_PCT\s*=\s*([\d.]+)",
        "CONVICTION_ROI_THRESHOLD": r"CONVICTION_ROI_THRESHOLD\s*=\s*([\d.]+)",
        "CONVICTION_MARGIN_USD": r"CONVICTION_MARGIN_USD\s*=\s*([\d.]+)",
        "CONVICTION_LEVERAGE_FLOOR": r"CONVICTION_LEVERAGE_FLOOR\s*=\s*(\d+)",
        "CONTRARIAN_LOOKBACK": r"CONTRARIAN_LOOKBACK\s*=\s*(\d+)",
        "CONTRARIAN_MIN_LOSSES": r"CONTRARIAN_MIN_LOSSES\s*=\s*(\d+)",
        "CONTRARIAN_LOSS_THRESHOLD": r"CONTRARIAN_LOSS_THRESHOLD\s*=\s*([-\d.]+)",
        "CONTRARIAN_DECAY_CYCLES": r"CONTRARIAN_DECAY_CYCLES\s*=\s*(\d+)",
    }
    try:
        with open(trade_bot_path, "r", encoding="utf-8") as f:
            src = f.read()
        for name, pat in patterns.items():
            m = re.search(pat, src)
            if m:
                val = m.group(1)
                constants[name] = float(val) if "." in val or "-" in val else int(val)
    except Exception:
        pass
    return constants


def _detect_anomalies(history):
    """Detect anomalies in trade history."""
    anomalies = []
    max_leverage = 50

    # Group by symbol+side for consecutive loss detection
    by_symbol_side = {}
    for rec in history:
        sym = rec.get("symbol", "")
        side = rec.get("side", "")
        key = f"{sym}_{side}"
        by_symbol_side.setdefault(key, []).append(rec)

    for key, trades in by_symbol_side.items():
        consecutive_losses = 0
        for t in trades:
            if t.get("pnl", 0) < 0:
                consecutive_losses += 1
            else:
                consecutive_losses = 0
            if consecutive_losses >= 3:
                anomalies.append({
                    "type": "consecutive_same_direction_losses",
                    "key": key,
                    "count": consecutive_losses,
                    "last_trade_id": t.get("id", ""),
                })

    # Leverage anomalies
    for rec in history:
        lev = rec.get("leverage", 0)
        if lev and lev > max_leverage:
            anomalies.append({
                "type": "leverage_exceeded",
                "trade_id": rec.get("id", ""),
                "symbol": rec.get("symbol", ""),
                "leverage": lev,
                "max_allowed": max_leverage,
            })

    # ROI anomalies
    for rec in history:
        size = rec.get("size", 0)
        entry = rec.get("entry_price", 0)
        lev = rec.get("leverage", 1) or 1
        pnl = rec.get("pnl", 0)
        margin = (size * entry / lev) if size and entry and lev else 0
        roi_pct = (pnl / margin * 100) if margin else 0
        if roi_pct < -100:
            anomalies.append({
                "type": "roi_below_negative_100",
                "trade_id": rec.get("id", ""),
                "symbol": rec.get("symbol", ""),
                "roi_pct": round(roi_pct, 2),
            })

    return anomalies


def _build_trade_summary(broker_state):
    """Compute win/loss/PnL summary from broker history."""
    history = broker_state.get("history", [])
    if not history:
        return {"total": 0, "wins": 0, "losses": 0, "total_pnl": 0, "anomalies": []}

    wins = sum(1 for r in history if r.get("pnl", 0) > 0)
    losses = sum(1 for r in history if r.get("pnl", 0) <= 0)
    total_pnl = sum(r.get("pnl", 0) for r in history)

    # Per-symbol breakdown
    by_symbol = {}
    for r in history:
        sym = r.get("symbol", "unknown")
        d = by_symbol.setdefault(sym, {"wins": 0, "losses": 0, "pnl": 0})
        if r.get("pnl", 0) > 0:
            d["wins"] += 1
        else:
            d["losses"] += 1
        d["pnl"] += r.get("pnl", 0)

    anomalies = _detect_anomalies(history)

    return {
        "total": len(history),
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / len(history) * 100, 2) if history else 0,
        "total_pnl": round(total_pnl, 4),
        "by_symbol": {k: {kk: round(vv, 4) if isinstance(vv, float) else vv
                          for kk, vv in v.items()} for k, v in by_symbol.items()},
        "anomalies": anomalies,
    }


def create_strategy_archive(reason, modified_files=None, extra_notes=""):
    """Create a timestamped archive of current strategy state.

    Args:
        reason: Why this archive is being created (e.g. "Pre-contrarian baseline").
        modified_files: List of files about to be modified.
        extra_notes: Additional context.

    Returns:
        Path to the created archive directory.
    """
    ts = datetime.now().strftime("%Y%m%dT%H%M%S")
    archive_path = os.path.join(ARCHIVE_DIR, ts)
    os.makedirs(archive_path, exist_ok=True)

    # 1. Copy strategy files
    copied = []
    for src in STRATEGY_FILES:
        if os.path.isfile(src):
            dst = os.path.join(archive_path, os.path.basename(src))
            shutil.copy2(src, dst)
            copied.append(os.path.basename(src))

    # 2. Manifest
    manifest = {
        "timestamp": ts,
        "iso_time": datetime.now().isoformat(),
        "reason": reason,
        "modified_files": modified_files or [],
        "extra_notes": extra_notes,
        "archived_files": copied,
    }
    with open(os.path.join(archive_path, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)

    # 3. Parameters snapshot
    trade_bot_path = os.path.join(SCRIPTS_DIR, "trade_bot.py")
    params = {
        "trade_bot_constants": _extract_constants(trade_bot_path),
        "optimizer_state": _read_json(OPTIMIZER_STATE_PATH),
    }
    with open(os.path.join(archive_path, "parameters_snapshot.json"), "w", encoding="utf-8") as f:
        json.dump(params, f, indent=2, ensure_ascii=False)

    # 4. Trade summary
    broker_state = _read_json(BROKER_STATE_PATH)
    summary = _build_trade_summary(broker_state)
    with open(os.path.join(archive_path, "trade_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    print(f"[ARCHIVE] Created: {archive_path}")
    print(f"  reason: {reason}")
    print(f"  files:  {copied}")
    print(f"  trades: {summary.get('total', 0)} (W{summary.get('wins', 0)}/L{summary.get('losses', 0)})")
    if summary.get("anomalies"):
        print(f"  anomalies: {len(summary['anomalies'])} detected")

    return archive_path


if __name__ == "__main__":
    create_strategy_archive(reason="Manual archive snapshot")
