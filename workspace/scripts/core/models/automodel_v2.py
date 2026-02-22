from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass
class EntryDecision:
    should_open: bool
    side: Optional[str] = None
    trade_type: str = "NONE"
    confidence: float = 0.0
    reason: str = ""
    model_name: str = "liquidity_smc_v1"
    metadata: Dict[str, Any] = field(default_factory=dict)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except Exception:
        return default


def _norm_side(side: str) -> Optional[str]:
    s = (side or "").strip().lower()
    if s in ("buy", "long"):
        return "buy"
    if s in ("sell", "short"):
        return "sell"
    return None


def _norm_expectancy(value: Any) -> float:
    raw = _as_float(value, 0.0)
    # Keep expectancy impact bounded to avoid runaway scoring.
    return max(-1.0, min(1.0, raw / 50.0))


def decide_entry_liquidity_smc_v1(sym_liq: dict, min_confidence: float) -> EntryDecision:
    active_sweep = (sym_liq or {}).get("active_sweep") or {}
    if not active_sweep:
        return EntryDecision(False, reason="no_active_sweep", model_name="liquidity_smc_v1")

    sweep_conf = _as_float(active_sweep.get("confidence"), 0.0)
    if sweep_conf < min_confidence:
        return EntryDecision(False, reason="sweep_conf_too_low", model_name="liquidity_smc_v1")

    trend = (sym_liq.get("active_sweep_trend") or "SIDEWAYS").upper()
    sweep_dir = (active_sweep.get("direction") or "").upper()
    suggested_side = _norm_side(active_sweep.get("suggested_side"))
    tf = sym_liq.get("active_sweep_tf", "15m")
    tf_data = sym_liq.get("timeframes", {}).get(tf, {})
    pool_up_type = tf_data.get("pool_up_type", sym_liq.get("pool_up_type", "MINOR_POOL"))
    pool_down_type = tf_data.get("pool_down_type", sym_liq.get("pool_down_type", "MINOR_POOL"))

    side = None
    trade_type = "WICK_SCALP"
    if trend == "BULLISH" and sweep_dir == "DOWN":
        side = "buy"
        trade_type = "TREND_FOLLOW"
    elif trend == "BEARISH" and sweep_dir == "UP":
        side = "sell"
        trade_type = "TREND_FOLLOW"
    elif trend == "BULLISH" and sweep_dir == "UP" and pool_up_type == "MAJOR_POOL":
        side = "sell"
        trade_type = "REVERSAL"
    elif trend == "BEARISH" and sweep_dir == "DOWN" and pool_down_type == "MAJOR_POOL":
        side = "buy"
        trade_type = "REVERSAL"
    elif trend == "SIDEWAYS":
        side = suggested_side
        trade_type = "SIDEWAYS"
    else:
        side = suggested_side
        trade_type = "WICK_SCALP"

    if side not in ("buy", "sell"):
        return EntryDecision(False, reason="no_side_from_model", model_name="liquidity_smc_v1")

    return EntryDecision(
        should_open=True,
        side=side,
        trade_type=trade_type,
        confidence=sweep_conf,
        reason=f"v1:{trend}:{sweep_dir}",
        model_name="liquidity_smc_v1",
        metadata={
            "sweep_conf": sweep_conf,
            "sweep_tf": tf,
            "wick_ratio": _as_float(active_sweep.get("wick_ratio"), 0.0),
            "trend": trend,
            "pool_up_type": pool_up_type,
            "pool_down_type": pool_down_type,
        },
    )


def decide_entry_wick_liquidity_v2(
    sym_liq: dict,
    min_confidence: float,
    mandatory_wick_entry: bool,
    mandatory_wick_ratio: float,
    side_backtest: Optional[dict] = None,
    min_market_fit: float = 0.85,
) -> EntryDecision:
    side_backtest = side_backtest or {}
    active_sweep = (sym_liq or {}).get("active_sweep") or {}
    if not active_sweep:
        return EntryDecision(False, reason="no_active_sweep", model_name="wick_liquidity_exit_v2")

    trend = (sym_liq.get("active_sweep_trend") or "SIDEWAYS").upper()
    sweep_dir = (active_sweep.get("direction") or "").upper()
    suggested_side = _norm_side(active_sweep.get("suggested_side"))
    sweep_conf = _as_float(active_sweep.get("confidence"), 0.0)
    wick_ratio = _as_float(active_sweep.get("wick_ratio"), 0.0)
    vol_ratio = _as_float(active_sweep.get("vol_ratio"), 1.0)
    tf = sym_liq.get("active_sweep_tf", "15m")
    tf_data = sym_liq.get("timeframes", {}).get(tf, {})
    pool_up_type = str(tf_data.get("pool_up_type", sym_liq.get("pool_up_type", "MINOR_POOL")))
    pool_down_type = str(tf_data.get("pool_down_type", sym_liq.get("pool_down_type", "MINOR_POOL")))

    # ── GUARD: Block SIDEWAYS + DOWN sweep only ──────────────────────────
    # Data analysis (494 trades):
    #   BEARISH:DOWN  299x WR=51% totalPnL=+$42   ← BEST combo, must allow
    #   SIDEWAYS:UP    23x WR=52% totalPnL=-$10   ← marginal, allow
    #   SIDEWAYS:DOWN   3x WR= 0% totalPnL=-$110  ← catastrophic, block!
    #   BULLISH:DOWN   20x WR=40% totalPnL=-$18   ← weak, allow (liquidity lab knows best)
    #
    # Only block: SIDEWAYS + DOWN (no trend + sweep against suggested buy = chop)
    if trend == "SIDEWAYS" and sweep_dir == "DOWN" and suggested_side == "buy":
        return EntryDecision(
            False,
            reason="sideways_down_blocked",
            model_name="wick_liquidity_exit_v2",
            metadata={"trend": trend, "sweep_dir": sweep_dir, "sweep_conf": round(sweep_conf, 4)},
        )
    # ────────────────────────────────────────────────────────────────────

    # For scoring alignment awareness (used later for force_on_wick)
    trend_sweep_aligned = (
        (trend == "BULLISH" and sweep_dir == "DOWN") or
        (trend == "BEARISH" and sweep_dir == "UP")
    )

    # ── Scoring: score the SUGGESTED side from liquidity_lab ─────────────
    # The lab already did the work of picking buy/sell from wick direction.
    # We score based on confirming signals, not second-guessing the lab.
    #
    # Key insight from 494-trade analysis:
    #   BEARISH:DOWN + buy (lab says buy the wick) = 51% WR, best combo
    #   The lab's suggested_side is the primary signal; trend/sweep are context.
    #
    # Scoring approach: score for the LAB's suggested side, not for trend.
    buy_score = 0.0
    sell_score = 0.0

    # Primary: lab's suggested_side (heaviest weight)
    if suggested_side == "buy":
        buy_score += 0.40
    elif suggested_side == "sell":
        sell_score += 0.40

    # Sweep direction confirms the entry direction (DOWN sweep = buyers came in)
    if sweep_dir == "DOWN":
        buy_score += 0.20
    elif sweep_dir == "UP":
        sell_score += 0.20

    # Pool type bonus (MAJOR pool = stronger liquidity magnet)
    if "MAJOR" in pool_down_type:
        buy_score += 0.10
    if "MAJOR" in pool_up_type:
        sell_score += 0.10

    # Wick quality (same for both — wick strength = overall signal quality)
    wick_bonus = min(0.20, wick_ratio * 0.05)
    buy_score += wick_bonus
    sell_score += wick_bonus

    # Volume confirmation (same for both)
    vol_bonus = min(0.10, max(0.0, vol_ratio - 1.0) * 0.03)
    buy_score += vol_bonus
    sell_score += vol_bonus

    # Historical performance adjustment — only apply if we have real data
    # (skip if win_rate not set, to avoid penalizing fresh starts)
    buy_perf = side_backtest.get("buy", {})
    sell_perf = side_backtest.get("sell", {})
    if buy_perf.get("win_rate") is not None:
        buy_score += _norm_expectancy(buy_perf.get("expectancy")) * 0.20
        buy_score += (_as_float(buy_perf.get("win_rate"), 0.5) - 0.5) * 0.30
    if sell_perf.get("win_rate") is not None:
        sell_score += _norm_expectancy(sell_perf.get("expectancy")) * 0.20
        sell_score += (_as_float(sell_perf.get("win_rate"), 0.5) - 0.5) * 0.30

    side = "buy" if buy_score >= sell_score else "sell"
    score_gap = abs(buy_score - sell_score)
    market_fit_score = max(buy_score, sell_score)
    model_conf = min(0.99, max(sweep_conf, 0.45 + 0.35 * market_fit_score + 0.15 * score_gap))

    # Force on wick: enter immediately when wick quality is high enough.
    # Remove trend_sweep_aligned requirement — BEARISH:DOWN is our #1 combo.
    force_on_wick = (
        mandatory_wick_entry
        and wick_ratio >= mandatory_wick_ratio
        and suggested_side in ("buy", "sell")
        and trend in ("BULLISH", "BEARISH")
        and market_fit_score >= max(0.55, min_market_fit - 0.15)
    )
    quality_open = sweep_conf >= min_confidence and market_fit_score >= min_market_fit
    should_open = force_on_wick or quality_open
    if not should_open:
        return EntryDecision(
            False,
            reason="below_market_fit_or_confidence",
            model_name="wick_liquidity_exit_v2",
            metadata={
                "buy_score": round(buy_score, 4),
                "sell_score": round(sell_score, 4),
                "market_fit_score": round(market_fit_score, 4),
                "sweep_conf": round(sweep_conf, 4),
                "wick_ratio": round(wick_ratio, 4),
            },
        )

    trade_type = "WICK_MANDATORY" if force_on_wick else "LIQ_MODEL_V2"
    return EntryDecision(
        should_open=True,
        side=side,
        trade_type=trade_type,
        confidence=model_conf,
        reason=f"v2:{trend}:{sweep_dir}:{'force' if force_on_wick else 'normal'}",
        model_name="wick_liquidity_exit_v2",
        metadata={
            "buy_score": round(buy_score, 4),
            "sell_score": round(sell_score, 4),
            "market_fit_score": round(market_fit_score, 4),
            "sweep_conf": round(sweep_conf, 4),
            "wick_ratio": round(wick_ratio, 4),
            "vol_ratio": round(vol_ratio, 4),
            "sweep_tf": tf,
            "trend": trend,
            "sweep_dir": sweep_dir,
            "pool_up_type": pool_up_type,
            "pool_down_type": pool_down_type,
            "force_on_wick": force_on_wick,
            "trend_sweep_aligned": trend_sweep_aligned,
        },
    )
