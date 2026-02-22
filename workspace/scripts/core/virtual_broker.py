"""
OPENCLAW ???鈭斗?? (Virtual Broker)

?嚗?
1. 璅⊥?祕??鈭斗??董?嗥頂蝯梧?擗???霅???????
2. ?舀撣??(Market) ????(Limit)??
3. ?單????寞嚗孛??SL/TP ?芸?撟喳?
4. ????摮? logs/virtual_account.json??
"""
import json
import os
import sys
import time
from typing import Dict, List, Optional
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))

from workspace.scripts.core.openclaw_strategy import (
    detect_swing_points, detect_structure, detect_order_blocks, detect_fvg,
    detect_equal_levels, Bias, StructureEvent, Direction,
)

# Exit training data file path (set by trade_bot at runtime)
EXIT_TRAINING_FILE = None
CLOSE_LOGIC_TRAINING_FILE = None


def set_exit_training_file(path: str):
    """Called by trade_bot to set the exit training log path."""
    global EXIT_TRAINING_FILE
    EXIT_TRAINING_FILE = path


def set_close_logic_training_file(path: str):
    """Called by trade_bot to set close-logic training log path."""
    global CLOSE_LOGIC_TRAINING_FILE
    CLOSE_LOGIC_TRAINING_FILE = path


def _append_jsonl(path: str, data: dict):
    """Append a single JSON line to a file."""
    if not path:
        return
    try:
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(data, ensure_ascii=False) + '\n')
    except Exception:
        pass


def _safe_float(v, d=0.0):
    try:
        if v is None or v == "":
            return d
        return float(v)
    except Exception:
        return d


# ═══════════════════════════════════════════════════════════════
# SMC THREAT SCORE SYSTEM (威脅指數)
# Each signal has a weight. Total score determines exit action.
# ═══════════════════════════════════════════════════════════════

THREAT_WEIGHTS = {
    "BEARISH_BOS":      50,   # M15 structure break — fatal, run
    "BULLISH_BOS":      50,
    "BEARISH_CHOCH":    32,   # Change of character — very dangerous
    "BULLISH_CHOCH":    32,
    "EQ_LEVEL_MAGNET":  18,   # Strict exit: react earlier to liquidity pullback
    "COUNTER_OB":       22,   # Strict exit: opposing OB should de-risk quickly
    "FVG_FILLED":       14,   # Strict exit: fading momentum gets higher weight
}

# Thresholds
THREAT_PANIC_CLOSE = 58     # Lower threshold: close faster on adverse structure
THREAT_DERISK = 34          # Lower threshold: de-risk earlier
IMPATIENT_MIN_HOLD_MIN = 25
IMPATIENT_MIN_ROI = 0.05
# < 45 hold, let it cook


def smc_exit_check(pos, current_price: float, candles_m5: list = None, candles_m15: list = None) -> dict:
    """
    SMC Threat Score exit advisor.
    Returns dict with:
      - signals: list of signal names detected
      - score: total weighted threat score
      - fvg_trail_sl: suggested FVG-based trailing SL (or None)
    """
    signals = []
    fvg_trail_sl = None

    # ── 1. M15 Structure Break (BOS/CHoCH against position) ──
    if candles_m15 and len(candles_m15) >= 10:
        try:
            highs, lows = detect_swing_points(candles_m15, left_bars=2, right_bars=2)
            struct = detect_structure(candles_m15, highs, lows)

            if pos.side == "buy":
                if struct.bias == Bias.BEARISH:
                    if struct.latest_event == StructureEvent.BOS:
                        signals.append("BEARISH_BOS")
                    elif struct.latest_event == StructureEvent.CHOCH:
                        signals.append("BEARISH_CHOCH")
            elif pos.side == "sell":
                if struct.bias == Bias.BULLISH:
                    if struct.latest_event == StructureEvent.BOS:
                        signals.append("BULLISH_BOS")
                    elif struct.latest_event == StructureEvent.CHOCH:
                        signals.append("BULLISH_CHOCH")
        except Exception:
            pass

    # ── 2. M5 Counter Order Block ──
    if candles_m5 and len(candles_m5) >= 10:
        try:
            obs = detect_order_blocks(candles_m5, min_impulse=1.5, lookback=30)
            for ob in obs:
                if ob.mitigated:
                    continue
                if pos.side == "buy" and ob.direction == Direction.BEARISH:
                    if ob.low <= current_price <= ob.high:
                        signals.append("COUNTER_OB")
                        break
                elif pos.side == "sell" and ob.direction == Direction.BULLISH:
                    if ob.low <= current_price <= ob.high:
                        signals.append("COUNTER_OB")
                        break
        except Exception:
            pass

    # ── 3. FVG Filled (momentum fading) — 2+ supporting FVGs filled ──
    if candles_m5 and len(candles_m5) >= 10:
        try:
            fvgs = detect_fvg(candles_m5, lookback=20)
            recent_filled = 0
            for fvg in fvgs:
                if pos.side == "buy" and fvg.direction == Direction.BULLISH and fvg.filled:
                    recent_filled += 1
                elif pos.side == "sell" and fvg.direction == Direction.BEARISH and fvg.filled:
                    recent_filled += 1
            if recent_filled >= 2:
                signals.append("FVG_FILLED")
        except Exception:
            pass

    # ── 4. Equal Level Magnet — 2+ equal levels within 0.15% ──
    if candles_m5 and len(candles_m5) >= 15:
        try:
            recent = candles_m5[-10:]
            if pos.side == "buy":
                low_prices = [c['low'] for c in recent]
                eq_levels = detect_equal_levels(low_prices, tol=0.0005)
                if len(eq_levels) >= 2:
                    for eq in eq_levels:
                        distance_pct = (current_price - eq) / current_price
                        if 0 < distance_pct < 0.0015:
                            signals.append("EQ_LEVEL_MAGNET")
                            break
            else:
                high_prices = [c['high'] for c in recent]
                eq_levels = detect_equal_levels(high_prices, tol=0.0005)
                if len(eq_levels) >= 2:
                    for eq in eq_levels:
                        distance_pct = (eq - current_price) / current_price
                        if 0 < distance_pct < 0.0015:
                            signals.append("EQ_LEVEL_MAGNET")
                            break
        except Exception:
            pass

    # ── 5. Defensive FVG Trail — find the best "bunker" behind price ──
    if candles_m5 and len(candles_m5) >= 10:
        try:
            all_fvgs = detect_fvg(candles_m5, lookback=40)
            buffer_pct = 0.001  # 0.1% buffer below FVG

            if pos.side == "buy":
                # Find unfilled bullish FVGs BELOW current price (our "bunker")
                supporting_fvgs = [
                    f for f in all_fvgs
                    if f.direction == Direction.BULLISH and not f.filled
                    and f.low < current_price  # FVG is below price
                ]
                if supporting_fvgs:
                    # Pick the highest one (closest to price = tightest trail)
                    best_fvg = max(supporting_fvgs, key=lambda f: f.low)
                    fvg_trail_sl = best_fvg.low * (1 - buffer_pct)
            else:  # sell
                # Find unfilled bearish FVGs ABOVE current price
                supporting_fvgs = [
                    f for f in all_fvgs
                    if f.direction == Direction.BEARISH and not f.filled
                    and f.high > current_price  # FVG is above price
                ]
                if supporting_fvgs:
                    best_fvg = min(supporting_fvgs, key=lambda f: f.high)
                    fvg_trail_sl = best_fvg.high * (1 + buffer_pct)
        except Exception:
            pass

    # Calculate total threat score
    score = sum(THREAT_WEIGHTS.get(s, 0) for s in signals)

    return {
        "signals": signals,
        "score": score,
        "fvg_trail_sl": fvg_trail_sl,
    }

class PendingOrder:
    """Stop-entry order: only triggers when price reaches trigger_price."""
    def __init__(self, symbol, side, trigger_price, cost_usd, leverage, sl, tp,
                 tag="normal", expiry_cycles=30):
        self.id = f"PO_{symbol}_{int(time.time()*1000)}"
        self.symbol = symbol
        self.side = side
        self.trigger_price = trigger_price
        self.cost_usd = cost_usd
        self.leverage = leverage
        self.sl = sl
        self.tp = tp
        self.tag = tag
        self.created_at = datetime.now().isoformat()
        self.expiry_cycles = expiry_cycles
        self.cycles_alive = 0

    def should_trigger(self, high, low):
        """Check if price reached trigger level."""
        if self.side == "buy" and high >= self.trigger_price:
            return True
        if self.side == "sell" and low <= self.trigger_price:
            return True
        return False

    def is_expired(self):
        return self.cycles_alive >= self.expiry_cycles

    def to_dict(self):
        return self.__dict__.copy()


def determine_exit_mode(side: str, entry_price: float, trend_ema: float) -> str:
    """Determine exit mode based on price vs EMA alignment.
    TREND = price aligned with EMA direction (ride the trend).
    SCALP = counter-trend or no EMA data (protect profits aggressively).
    """
    if trend_ema is None:
        return "SCALP"
    if side == "buy" and entry_price > trend_ema:
        return "TREND"
    if side == "sell" and entry_price < trend_ema:
        return "TREND"
    return "SCALP"


class VirtualPosition:
    def __init__(self, symbol: str, side: str, entry_price: float, size: float,
                 leverage: int, sl: float = None, tp: float = None,
                 tag: str = "normal"):
        self.id = f"{symbol}_{int(time.time()*1000)}"
        self.symbol = symbol
        self.side = side  # 'buy' (long) or 'sell' (short)
        self.entry_price = entry_price
        self.size = size  # Contract quantity (e.g. BTC amount)
        self.leverage = leverage
        self.sl = sl
        self.tp = tp
        self.tag = tag  # "normal", "probe", or "conviction"
        self.open_time = datetime.now().isoformat()
        self.status = "open"
        self.pnl = 0.0
        self.close_price = None
        self.close_reason = None
        # Trailing stop fields
        self.peak_price = None
        self.trailing_active = False
        self.trailing_callback_pct = 0.005  # 0.5% callback from peak
        # Hybrid exit mode fields
        self.exit_mode = "SCALP"        # "SCALP" or "TREND"
        self.partial_closed = False      # True after 50% moonbag close
        self.original_size = size        # Remember original size for partial close
        # Pyramiding fields (Bitget One-Way Mode simulation)
        self.pyramid_count = 0
        self.pyramid_entries = [{
            "price": entry_price,
            "size": size,
            "margin": (size * entry_price) / leverage if leverage else 0,
            "time": datetime.now().isoformat(),
        }]
        # MFE/MAE tracking
        self.max_favorable_excursion = 0.0   # Max unrealized profit seen
        self.max_adverse_excursion = 0.0     # Max unrealized loss seen (positive value)
        self.max_rr_achieved = 0.0           # MFE / risk_amount
        self.risk_amount = 0.0               # |entry - SL| * size
        # SMC exit advisor
        self.last_smc_signals = []           # Last SMC exit signals detected
        self.last_snapshot_time = 0.0        # For training data throttle (30s)
        # Model / entry context (for close-logic training)
        self.model_name = "unknown"
        self.model_confidence = 0.0
        self.market_fit_score = 0.0
        self.entry_reason = ""
        self.entry_rr = 0.0
        self.sweep_tf = ""
        self.sweep_conf = 0.0
        self.wick_ratio = 0.0
        self.liq_tp_price = None
        self.liq_sl_price = None
        self.liq_zone_distance_pct = 0.0
        self.data_source = "bitget_api"

    def update_pnl(self, current_price: float):
        if self.side == 'buy':
            diff = current_price - self.entry_price
        else:
            diff = self.entry_price - current_price
        
        # PnL = Price Diff * Size
        self.pnl = diff * self.size
        return self.pnl

    def check_trigger(self, high: float, low: float) -> Optional[str]:
        # Simple trigger check assuming candles fully cover the range
        if self.side == 'buy':
            # Stop Loss (Low triggers SL)
            if self.sl and low <= self.sl: return "SL"
            # Take Profit (High triggers TP)
            if self.tp and high >= self.tp: return "TP"
        else:
            # Short
            # Stop Loss (High triggers SL)
            if self.sl and high >= self.sl: return "SL"
            # Take Profit (Low triggers TP)
            if self.tp and low <= self.tp: return "TP"
        return None

class VirtualBroker:
    def __init__(self, initial_balance: float = 10000.0, file_path: str = None,
                 vault_balance: float = None, bullet_size: float = 500.0):
        self.balance = initial_balance
        self.positions: List[VirtualPosition] = []
        self.pending_orders: List[PendingOrder] = []
        self.history: List[dict] = []
        self.file_path = file_path
        # Vault / Bullet system
        self.vault_balance = vault_balance if vault_balance is not None else 0.0
        self.bullet_number = 1
        self.bullet_size = bullet_size
        self.bullet_start_balance = initial_balance
        self.reload_history: List[dict] = []
        self._load()

    def _load(self):
        if self.file_path and os.path.exists(self.file_path):
            try:
                with open(self.file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.balance = data.get('balance', 10000.0)
                    self.history = data.get('history', [])
                    migrated_closed = 0
                    # Reconstruct pending orders
                    for po_data in data.get('pending_orders', []):
                        po = PendingOrder(
                            po_data['symbol'], po_data['side'], po_data['trigger_price'],
                            po_data['cost_usd'], po_data['leverage'], po_data['sl'],
                            po_data['tp'], po_data.get('tag', 'normal'),
                            po_data.get('expiry_cycles', 30),
                        )
                        po.id = po_data.get('id', po.id)
                        po.created_at = po_data.get('created_at', po.created_at)
                        po.cycles_alive = po_data.get('cycles_alive', 0)
                        self.pending_orders.append(po)
                    # Reconstruct positions
                    for p_data in data.get('positions', []):
                        status = str(p_data.get('status', 'open')).lower()
                        if status != 'open':
                            migrated = dict(p_data)
                            migrated.setdefault('close_time', datetime.now().isoformat())
                            migrated.setdefault('close_reason', 'MIGRATED_CLOSED')
                            self.history.append(migrated)
                            migrated_closed += 1
                            continue
                        pos = VirtualPosition(
                            p_data['symbol'], p_data['side'], p_data['entry_price'],
                            p_data['size'], p_data['leverage'], p_data['sl'], p_data['tp']
                        )
                        pos.id = p_data['id']
                        pos.open_time = p_data['open_time']
                        # Restore trailing stop fields
                        pos.peak_price = p_data.get('peak_price', None)
                        pos.trailing_active = p_data.get('trailing_active', False)
                        pos.trailing_callback_pct = p_data.get('trailing_callback_pct', 0.005)
                        pos.tag = p_data.get('tag', 'normal')
                        # Restore hybrid exit fields
                        pos.exit_mode = p_data.get('exit_mode', 'SCALP')
                        pos.partial_closed = p_data.get('partial_closed', False)
                        pos.original_size = p_data.get('original_size', p_data['size'])
                        # Restore pyramid fields
                        pos.pyramid_count = p_data.get('pyramid_count', 0)
                        pos.pyramid_entries = p_data.get('pyramid_entries', [])
                        pos.max_favorable_excursion = p_data.get('max_favorable_excursion', 0.0)
                        pos.max_adverse_excursion = p_data.get('max_adverse_excursion', 0.0)
                        pos.max_rr_achieved = p_data.get('max_rr_achieved', 0.0)
                        pos.risk_amount = p_data.get('risk_amount', 0.0)
                        pos.last_smc_signals = p_data.get('last_smc_signals', [])
                        pos.last_snapshot_time = p_data.get('last_snapshot_time', 0.0)
                        pos.model_name = p_data.get('model_name', 'unknown')
                        pos.model_confidence = _safe_float(p_data.get('model_confidence'), 0.0)
                        pos.market_fit_score = _safe_float(p_data.get('market_fit_score'), 0.0)
                        pos.entry_reason = p_data.get('entry_reason', '')
                        pos.entry_rr = _safe_float(p_data.get('entry_rr'), 0.0)
                        pos.sweep_tf = p_data.get('sweep_tf', '')
                        pos.sweep_conf = _safe_float(p_data.get('sweep_conf'), 0.0)
                        pos.wick_ratio = _safe_float(p_data.get('wick_ratio'), 0.0)
                        pos.liq_tp_price = _safe_float(p_data.get('liq_tp_price'), None)
                        pos.liq_sl_price = _safe_float(p_data.get('liq_sl_price'), None)
                        pos.liq_zone_distance_pct = _safe_float(p_data.get('liq_zone_distance_pct'), 0.0)
                        pos.data_source = p_data.get('data_source', 'bitget_api')
                        self.positions.append(pos)
                # Restore vault/bullet fields
                self.vault_balance = data.get('vault_balance', self.vault_balance)
                self.bullet_number = data.get('bullet_number', 1)
                self.bullet_size = data.get('bullet_size', self.bullet_size)
                self.bullet_start_balance = data.get('bullet_start_balance', self.balance)
                self.reload_history = data.get('reload_history', [])
                self.positions = [p for p in self.positions if getattr(p, 'status', 'open') == 'open']
                print(f"[VirtualBroker] 撌脰??亙董?塚?擗?: {self.balance:.2f} USDT")
                if migrated_closed:
                    print(f"[VirtualBroker] migrated {migrated_closed} closed rows from active positions to history")
                    self._save()
            except Exception as e:
                print(f"[VirtualBroker] 頛憭望?: {e}")

    def _save(self):
        if not self.file_path: return
        live_positions = [p for p in self.positions if getattr(p, 'status', 'open') == 'open']
        data = {
            'balance': self.balance,
            'vault_balance': self.vault_balance,
            'bullet_number': self.bullet_number,
            'bullet_size': self.bullet_size,
            'bullet_start_balance': self.bullet_start_balance,
            'reload_history': self.reload_history,
            'positions': [p.__dict__ for p in live_positions],
            'pending_orders': [o.to_dict() for o in self.pending_orders],
            'history': self.history
        }
        tmp_path = self.file_path + ".tmp"
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.file_path)

    def get_bullet_equity(self) -> float:
        """Current bullet equity = available balance + used margin + unrealized PnL."""
        used_margin = sum((p.size * p.entry_price) / p.leverage for p in self.positions)
        unrealized_pnl = sum(p.pnl for p in self.positions)
        return self.balance + used_margin + unrealized_pnl

    def reload_bullet(self) -> Optional[dict]:
        """Attempt to reload a new bullet from the vault.
        Returns reload_event dict on success, None if vault depleted."""
        if self.vault_balance < self.bullet_size:
            return None
        self.vault_balance -= self.bullet_size
        self.balance = self.bullet_size
        self.bullet_number += 1
        self.bullet_start_balance = self.bullet_size
        reload_event = {
            'type': 'bullet_reload',
            'bullet_number': self.bullet_number,
            'vault_remaining': self.vault_balance,
            'timestamp': datetime.now().isoformat(),
        }
        self.reload_history.append(reload_event)
        self._save()
        return reload_event

    def has_position_for_symbol(self, symbol: str) -> bool:
        """Check if any open position exists for this symbol."""
        return any((p.symbol == symbol and getattr(p, "status", "open") == "open") for p in self.positions)

    def get_position_for_symbol(self, symbol: str) -> Optional[VirtualPosition]:
        """Return the open position for this symbol, or None."""
        for p in self.positions:
            if p.symbol == symbol and getattr(p, "status", "open") == "open":
                return p
        return None

    def add_to_position(self, pos: VirtualPosition, price: float,
                        add_size: float, add_margin: float) -> bool:
        """Pyramid: add size to existing position, Bitget-style weighted average entry.

        Simulates Bitget One-Way Mode where same-direction adds merge into
        a single position with volume-weighted average entry price.
        """
        if self.balance < add_margin:
            print(f"[VirtualBroker] PYRAMID BLOCKED {pos.symbol}: insufficient balance "
                  f"(need {add_margin:.2f}, have {self.balance:.2f})")
            return False
        if pos.pyramid_count >= 3:
            print(f"[VirtualBroker] PYRAMID BLOCKED {pos.symbol}: max layers reached ({pos.pyramid_count})")
            return False

        # ── Volume-weighted average entry (Bitget formula) ──
        old_notional = pos.size * pos.entry_price
        new_notional = add_size * price
        total_size = pos.size + add_size
        new_avg_entry = (old_notional + new_notional) / total_size

        # Update position state
        pos.entry_price = new_avg_entry
        pos.size = total_size
        pos.original_size = total_size
        pos.pyramid_count += 1
        pos.pyramid_entries.append({
            "price": price,
            "size": add_size,
            "margin": add_margin,
            "time": datetime.now().isoformat(),
        })

        # Deduct margin from balance
        self.balance -= add_margin

        # Recalculate PnL with new averaged entry
        pos.update_pnl(price)

        print(f"[VirtualBroker] PYRAMID #{pos.pyramid_count} {pos.symbol} "
              f"@ {price:.4f} +{add_size:.4f} avg_entry={new_avg_entry:.4f} "
              f"total_size={total_size:.4f}")
        self._save()
        return True

    def open_position(self, symbol: str, side: str, price: float,
                      cost_usd: float, leverage: int,
                      sl: Optional[float] = None, tp: Optional[float] = None,
                      tag: str = "normal", trend_ema: float = None,
                      meta: Optional[dict] = None):
        # ── ONE-POSITION-PER-SYMBOL GUARD ──
        if self.has_position_for_symbol(symbol):
            print(f"[VirtualBroker] ⛔ BLOCKED {side.upper()} {symbol} — already has open position")
            return None

        # Calculate size based on cost (Margin) * Leverage
        # Size = (Margin * Leverage) / Price
        size = (cost_usd * leverage) / price

        pos = VirtualPosition(symbol, side, price, size, leverage, sl, tp, tag=tag)
        # Determine exit mode based on trend alignment
        pos.exit_mode = determine_exit_mode(side, price, trend_ema)
        pos.original_size = size
        # Calculate risk amount for MFE/MAE tracking
        if sl is not None:
            pos.risk_amount = abs(price - sl) * pos.size
        meta = meta or {}
        pos.model_name = str(meta.get("model_name", pos.model_name))
        pos.model_confidence = _safe_float(meta.get("model_confidence"), pos.model_confidence)
        pos.market_fit_score = _safe_float(meta.get("market_fit_score"), pos.market_fit_score)
        pos.entry_reason = str(meta.get("entry_reason", pos.entry_reason))
        pos.entry_rr = _safe_float(meta.get("entry_rr"), pos.entry_rr)
        pos.sweep_tf = str(meta.get("sweep_tf", pos.sweep_tf))
        pos.sweep_conf = _safe_float(meta.get("sweep_conf"), pos.sweep_conf)
        pos.wick_ratio = _safe_float(meta.get("wick_ratio"), pos.wick_ratio)
        pos.liq_tp_price = _safe_float(meta.get("liq_tp_price"), pos.liq_tp_price)
        pos.liq_sl_price = _safe_float(meta.get("liq_sl_price"), pos.liq_sl_price)
        pos.liq_zone_distance_pct = _safe_float(meta.get("liq_zone_distance_pct"), pos.liq_zone_distance_pct)
        pos.data_source = str(meta.get("data_source", pos.data_source))
        self.positions.append(pos)
        self.balance -= cost_usd # Deduct margin (simplified)
        print(f"[VirtualBroker] OPEN {side.upper()} {symbol} @ {price} (Size: {size:.4f}, Mode: {pos.exit_mode})")
        self._save()
        return pos

    def create_pending_order(self, symbol, side, trigger_price, cost_usd, leverage,
                             sl, tp, tag="normal", expiry_cycles=30):
        """Create a stop-entry order that triggers at trigger_price."""
        order = PendingOrder(symbol, side, trigger_price, cost_usd, leverage,
                             sl, tp, tag, expiry_cycles)
        self.pending_orders.append(order)
        print(f"[VirtualBroker] PENDING {side.upper()} {symbol} trigger@{trigger_price:.4f} "
              f"(expires in {expiry_cycles} cycles)")
        self._save()
        return order

    def check_pending_orders(self, symbol, high, low, trend_ema=None):
        """Check and trigger pending orders for a symbol. Returns list of triggered positions."""
        triggered = []
        remaining = []
        for order in self.pending_orders:
            if order.symbol != symbol:
                remaining.append(order)
                continue
            order.cycles_alive += 1
            if order.is_expired():
                print(f"[VirtualBroker] EXPIRED pending {order.side.upper()} {symbol}")
                continue  # Drop expired orders
            if order.should_trigger(high, low):
                # One-position-per-symbol: skip trigger if symbol already has a position
                if self.has_position_for_symbol(symbol):
                    print(f"[VirtualBroker] ⏳ PENDING trigger skipped {symbol} — already has open position")
                    remaining.append(order)  # Keep the order alive
                    continue
                pos = self.open_position(
                    symbol=order.symbol, side=order.side, price=order.trigger_price,
                    cost_usd=order.cost_usd, leverage=order.leverage,
                    sl=order.sl, tp=order.tp, tag=order.tag,
                    trend_ema=trend_ema,
                )
                if pos is None:
                    remaining.append(order)  # Keep order if open was blocked
                    continue
                triggered.append((order, pos))
                print(f"[VirtualBroker] TRIGGERED {order.side.upper()} {symbol} @ {order.trigger_price:.4f}")
            else:
                remaining.append(order)
        self.pending_orders = remaining
        if triggered:
            self._save()
        return triggered

    def get_pending_for_symbol(self, symbol):
        return [o for o in self.pending_orders if o.symbol == symbol]

    def cancel_pending_for_symbol(self, symbol):
        """Cancel all pending orders for a symbol."""
        before = len(self.pending_orders)
        self.pending_orders = [o for o in self.pending_orders if o.symbol != symbol]
        cancelled = before - len(self.pending_orders)
        if cancelled:
            self._save()
        return cancelled

    def on_tick_symbol(self, symbol: str, current_price: float, high: float = None, low: float = None,
                       candles_m5: list = None, candles_m15: list = None, liq_context: dict = None):
        """Update one symbol — the complete position management engine.

        Integrates:
        1. MFE/MAE tracking
        2. Zombie Killer (stagnant trade cleanup)
        3. SMC Threat Score exit system (weighted signals)
        4. Time-Decay Sensitivity (tolerance → normal → impatient)
        5. Defensive FVG Trail (structure-based trailing SL)
        6. Legacy ROI trailing (SCALP/TREND modes)
        7. SL/TP trigger check
        8. Exit training data collection
        """
        high = high or current_price
        low = low or current_price
        now_ts = time.time()

        for pos in list(self.positions):
            if pos.symbol != symbol:
                continue
            pos.update_pnl(current_price)

            # ── MFE / MAE tracking ──
            if pos.pnl > pos.max_favorable_excursion:
                pos.max_favorable_excursion = pos.pnl
            if pos.pnl < 0 and abs(pos.pnl) > pos.max_adverse_excursion:
                pos.max_adverse_excursion = abs(pos.pnl)
            if pos.risk_amount > 0:
                pos.max_rr_achieved = pos.max_favorable_excursion / pos.risk_amount

            margin = (pos.size * pos.entry_price) / pos.leverage
            roi = pos.pnl / margin if margin > 0 else 0

            try:
                open_dt = datetime.fromisoformat(pos.open_time)
                elapsed_minutes = (datetime.now() - open_dt).total_seconds() / 60.0
            except Exception:
                elapsed_minutes = 0

            # ══════════════════════════════════════════════════════════
            # LAYER 1: ZOMBIE KILLER (45min + losing)
            # ══════════════════════════════════════════════════════════
            if elapsed_minutes > 45 and roi < -0.03:
                self._write_exit_snapshot(pos, current_price, roi, elapsed_minutes, "STAGNATION")
                self.close_position(pos, current_price, "STAGNATION")
                continue

            # ══════════════════════════════════════════════════════════
            # LAYER 2: SMC THREAT SCORE + TIME-DECAY SENSITIVITY
            # ══════════════════════════════════════════════════════════
            smc_result = smc_exit_check(pos, current_price, candles_m5, candles_m15)
            smc_signals = smc_result["signals"]
            threat_score = smc_result["score"]
            fvg_trail_sl = smc_result["fvg_trail_sl"]
            pos.last_smc_signals = smc_signals

            # ── Time-Decay: adjust thresholds based on holding time ──
            #
            # Root-cause: 72% of THREAT exits had MFE=0 (price never moved in
            # our favour). That means SMC signals fire immediately on entry and
            # close before the trade can breathe. Solution: 3-minute hard lock
            # + steep early phase thresholds. Only lethal BOS (score≥90) can
            # override in the first 3 minutes.
            #
            #   Phase 0 (0–3 min):   LOCKOUT — ignore SMC entirely (SL/TP only)
            #   Phase A (3–10 min):  TOLERANCE — BOS only (score≥90)
            #   Phase B (10–30 min): NORMAL — standard thresholds
            #   Phase C (30+ min):   IMPATIENT — take profit faster
            #
            if elapsed_minutes < 3:
                # Hard lockout: SMC noise is highest right after entry.
                # Allow ONLY a catastrophic BOS (full structure break).
                panic_threshold = 100   # effectively disabled
                derisk_threshold = 100
                impatient = False
            elif elapsed_minutes < 10:
                # Early phase: only react if two BOS-level signals stack (≥90)
                panic_threshold = 90
                derisk_threshold = 100  # no de-risk in early phase
                impatient = False
            elif elapsed_minutes < 30:
                panic_threshold = THREAT_PANIC_CLOSE    # 50
                derisk_threshold = THREAT_DERISK        # 30
                impatient = False
            else:
                panic_threshold = 45
                derisk_threshold = 28
                impatient = True

            # TREND mode: allow a bit more room while in profit
            if pos.exit_mode == "TREND" and roi > 0.15:
                panic_threshold = min(panic_threshold + 5, 100)
                derisk_threshold = min(derisk_threshold + 5, 100)

            # ── Execute threat response ──
            if threat_score >= panic_threshold:
                # PANIC CLOSE: market close the full position
                reason = f"THREAT:{threat_score}:{'+'.join(smc_signals)}"
                self._write_exit_snapshot(pos, current_price, roi, elapsed_minutes, reason)
                self.close_position(pos, current_price, reason)
                continue

            elif threat_score >= derisk_threshold:
                # DE-RISK: close 50% + move SL to breakeven
                if not pos.partial_closed:
                    self.partial_close_position(pos, current_price, 0.5)
                    pos.partial_closed = True
                    print(f"[THREAT:{threat_score}] {symbol} de-risk 50%, signals={smc_signals}")
                # Move SL to breakeven regardless
                if pos.side == "buy" and (pos.sl is None or pos.sl < pos.entry_price):
                    pos.sl = pos.entry_price
                elif pos.side == "sell" and (pos.sl is None or pos.sl > pos.entry_price):
                    pos.sl = pos.entry_price
                margin = (pos.size * pos.entry_price) / pos.leverage  # Recalc after partial

            # ── Impatient mode: take profit if we're green after 30 min ──
            if impatient and elapsed_minutes >= IMPATIENT_MIN_HOLD_MIN and roi > IMPATIENT_MIN_ROI and threat_score >= derisk_threshold:
                reason = f"IMPATIENT:{'+'.join(smc_signals)}"
                self._write_exit_snapshot(pos, current_price, roi, elapsed_minutes, reason)
                self.close_position(pos, current_price, reason)
                continue

            # Heatmap target exits: use precomputed liquidation targets from entry context.
            # Safety cap: LIQ_SL must be within MAX_LIQ_SL_PCT of entry to avoid outsized losses.
            MAX_LIQ_SL_PCT = 0.008  # 0.8% max distance for LIQ_SL
            if pos.liq_sl_price and pos.entry_price:
                sl_dist_pct = abs(pos.liq_sl_price - pos.entry_price) / pos.entry_price
                if sl_dist_pct > MAX_LIQ_SL_PCT:
                    # Clamp to max distance, use regular SL instead
                    if pos.side == "buy":
                        pos.liq_sl_price = pos.entry_price * (1 - MAX_LIQ_SL_PCT)
                    else:
                        pos.liq_sl_price = pos.entry_price * (1 + MAX_LIQ_SL_PCT)

            if pos.liq_tp_price:
                if pos.side == "buy" and high >= pos.liq_tp_price:
                    reason = "LIQ_TP"
                    self._write_exit_snapshot(pos, pos.liq_tp_price, roi, elapsed_minutes, reason)
                    self.close_position(pos, pos.liq_tp_price, reason)
                    continue
                if pos.side == "sell" and low <= pos.liq_tp_price:
                    reason = "LIQ_TP"
                    self._write_exit_snapshot(pos, pos.liq_tp_price, roi, elapsed_minutes, reason)
                    self.close_position(pos, pos.liq_tp_price, reason)
                    continue
            if pos.liq_sl_price:
                if pos.side == "buy" and low <= pos.liq_sl_price:
                    reason = "LIQ_SL"
                    self._write_exit_snapshot(pos, pos.liq_sl_price, roi, elapsed_minutes, reason)
                    self.close_position(pos, pos.liq_sl_price, reason)
                    continue
                if pos.side == "sell" and high >= pos.liq_sl_price:
                    reason = "LIQ_SL"
                    self._write_exit_snapshot(pos, pos.liq_sl_price, roi, elapsed_minutes, reason)
                    self.close_position(pos, pos.liq_sl_price, reason)
                    continue

            # ══════════════════════════════════════════════════════════
            # LAYER 3: DEFENSIVE FVG TRAIL (structure-based SL)
            # ══════════════════════════════════════════════════════════
            if fvg_trail_sl is not None and elapsed_minutes >= 5:
                if pos.side == "buy":
                    # FVG trail can only RAISE SL (never lower it)
                    if pos.sl is None or fvg_trail_sl > pos.sl:
                        # Only apply if it's better than current SL AND below current price
                        if fvg_trail_sl < current_price:
                            old_sl = pos.sl
                            pos.sl = fvg_trail_sl
                            if old_sl is None or abs(fvg_trail_sl - old_sl) / current_price > 0.001:
                                print(f"[FVG_TRAIL] {symbol} BUY SL: {old_sl} -> {fvg_trail_sl:.6f}")
                else:
                    # For sell, FVG trail can only LOWER SL
                    if pos.sl is None or fvg_trail_sl < pos.sl:
                        if fvg_trail_sl > current_price:
                            old_sl = pos.sl
                            pos.sl = fvg_trail_sl
                            if old_sl is None or abs(fvg_trail_sl - old_sl) / current_price > 0.001:
                                print(f"[FVG_TRAIL] {symbol} SELL SL: {old_sl} -> {fvg_trail_sl:.6f}")

            # ══════════════════════════════════════════════════════════
            # LAYER 4: ROI-BASED TRAILING (legacy SCALP/TREND modes)
            # ══════════════════════════════════════════════════════════
            # Update peak price
            if pos.side == 'buy':
                if pos.peak_price is None or high > pos.peak_price:
                    pos.peak_price = high
            else:
                if pos.peak_price is None or low < pos.peak_price:
                    pos.peak_price = low

            if pos.exit_mode == "SCALP":
                if roi > 0.80:
                    pos.trailing_callback_pct = 0.02
                    pos.trailing_active = True
                elif roi > 0.45:
                    pos.trailing_callback_pct = 0.03
                    pos.trailing_active = True
                elif roi > 0.20:
                    pos.trailing_callback_pct = 0.04
                    pos.trailing_active = True

                if pos.trailing_active and pos.peak_price is not None:
                    if pos.side == 'buy':
                        new_sl = pos.peak_price * (1 - pos.trailing_callback_pct)
                        if pos.sl is None or new_sl > pos.sl:
                            pos.sl = new_sl
                    else:
                        new_sl = pos.peak_price * (1 + pos.trailing_callback_pct)
                        if pos.sl is None or new_sl < pos.sl:
                            pos.sl = new_sl

            elif pos.exit_mode == "TREND":
                if roi > 0.25 and not pos.trailing_active:
                    pos.trailing_callback_pct = 0.07
                    pos.trailing_active = True

                if roi > 0.45 and not pos.partial_closed:
                    self.partial_close_position(pos, current_price, 0.5)
                    if pos.side == 'buy':
                        pos.sl = max(pos.sl, pos.entry_price) if pos.sl else pos.entry_price
                    else:
                        pos.sl = min(pos.sl, pos.entry_price) if pos.sl else pos.entry_price
                    pos.trailing_callback_pct = 0.06
                    pos.trailing_active = True
                    margin = (pos.size * pos.entry_price) / pos.leverage

                if pos.trailing_active and pos.peak_price is not None:
                    if pos.side == 'buy':
                        new_sl = pos.peak_price * (1 - pos.trailing_callback_pct)
                        if pos.sl is None or new_sl > pos.sl:
                            pos.sl = new_sl
                    else:
                        new_sl = pos.peak_price * (1 + pos.trailing_callback_pct)
                        if pos.sl is None or new_sl < pos.sl:
                            pos.sl = new_sl

            # ══════════════════════════════════════════════════════════
            # LAYER 5: SL / TP TRIGGER CHECK
            # ══════════════════════════════════════════════════════════
            trigger = pos.check_trigger(high, low)
            if trigger:
                close_price = pos.sl if trigger == "SL" else pos.tp
                reason = trigger
                if trigger == "SL" and pos.trailing_active:
                    reason = "TRAIL"
                elif trigger == "SL" and fvg_trail_sl is not None and pos.sl == fvg_trail_sl:
                    reason = "FVG_TRAIL"
                self._write_exit_snapshot(pos, current_price, roi, elapsed_minutes, reason)
                self.close_position(pos, close_price, reason)
                continue

            # ── Exit training data: snapshot every 30 seconds ──
            if now_ts - pos.last_snapshot_time >= 30:
                self._write_exit_snapshot(pos, current_price, roi, elapsed_minutes, None)
                pos.last_snapshot_time = now_ts

        self._save()

    def _write_exit_snapshot(self, pos, current_price, roi, elapsed_minutes, close_reason):
        """Write one line of exit training data."""
        if not EXIT_TRAINING_FILE and not CLOSE_LOGIC_TRAINING_FILE:
            return
        # Determine time phase
        if elapsed_minutes < 10:
            time_phase = "TOLERANCE"
        elif elapsed_minutes < 30:
            time_phase = "NORMAL"
        else:
            time_phase = "IMPATIENT"

        smc_signals = pos.last_smc_signals if isinstance(pos.last_smc_signals, list) else []
        threat_score = sum(THREAT_WEIGHTS.get(s, 0) for s in smc_signals)

        snapshot = {
            "ts": int(time.time()),
            "symbol": pos.symbol,
            "pos_id": pos.id,
            "side": pos.side,
            "entry": pos.entry_price,
            "current": current_price,
            "sl": pos.sl,
            "tp": pos.tp,
            "pnl": round(pos.pnl, 4),
            "roi_pct": round(roi * 100, 2),
            "mfe": round(pos.max_favorable_excursion, 4),
            "mae": round(pos.max_adverse_excursion, 4),
            "max_rr": round(pos.max_rr_achieved, 3),
            "elapsed_min": round(elapsed_minutes, 1),
            "time_phase": time_phase,
            "smc_signals": smc_signals,
            "threat_score": threat_score,
            "exit_mode": pos.exit_mode,
            "tag": pos.tag,
            "trailing_active": pos.trailing_active,
            "partial_closed": pos.partial_closed,
            "close_reason": close_reason,
            "is_close_event": bool(close_reason),
            "model_name": pos.model_name,
            "model_confidence": round(_safe_float(pos.model_confidence, 0.0), 4),
            "market_fit_score": round(_safe_float(pos.market_fit_score, 0.0), 4),
            "entry_reason": pos.entry_reason,
            "entry_rr": round(_safe_float(pos.entry_rr, 0.0), 3),
            "sweep_tf": pos.sweep_tf,
            "sweep_conf": round(_safe_float(pos.sweep_conf, 0.0), 4),
            "wick_ratio": round(_safe_float(pos.wick_ratio, 0.0), 4),
            "liq_tp_price": _safe_float(pos.liq_tp_price, 0.0),
            "liq_sl_price": _safe_float(pos.liq_sl_price, 0.0),
            "liq_zone_distance_pct": round(_safe_float(pos.liq_zone_distance_pct, 0.0), 4),
            "data_source": pos.data_source,
        }
        _append_jsonl(EXIT_TRAINING_FILE, snapshot)
        close_logic_snapshot = dict(snapshot)
        close_logic_snapshot["record_type"] = "close_logic"
        _append_jsonl(CLOSE_LOGIC_TRAINING_FILE, close_logic_snapshot)

    def get_unrealized_pnl(self) -> float:
        return sum(p.pnl for p in self.positions)

    def update_account(self):
        """Compatibility shim for trade_bot."""
        self._save()

    def partial_close_position(self, pos: VirtualPosition, current_price: float,
                               close_fraction: float = 0.5):
        """Close a fraction of a position (realize partial PnL), keep the rest open."""
        close_size = pos.size * close_fraction

        # PnL on closed portion
        if pos.side == 'buy':
            partial_pnl = (current_price - pos.entry_price) * close_size
        else:
            partial_pnl = (pos.entry_price - current_price) * close_size

        # Return proportional margin + PnL
        partial_margin = (close_size * pos.entry_price) / pos.leverage
        self.balance += (partial_margin + partial_pnl)

        # Reduce position size (remaining is the moonbag)
        pos.size -= close_size
        pos.partial_closed = True

        # ── CRITICAL: Force SL to breakeven on moonbag ──────────────────
        # After partial close, the remaining position MUST have a SL at
        # breakeven (or better) to prevent the partial profit from turning
        # into a full loss.
        if pos.side == 'buy':
            if pos.sl is None or pos.sl < pos.entry_price:
                pos.sl = pos.entry_price
        else:
            if pos.sl is None or pos.sl > pos.entry_price:
                pos.sl = pos.entry_price
        # ────────────────────────────────────────────────────────────────

        # Log partial close to history (include all fields for dashboard)
        try:
            open_dt = datetime.fromisoformat(pos.open_time)
            duration_sec = round((datetime.now() - open_dt).total_seconds(), 1)
        except Exception:
            duration_sec = 0.0

        self.history.append({
            'id': pos.id,
            'symbol': pos.symbol,
            'side': pos.side,
            'size': close_size,
            'entry_price': pos.entry_price,
            'close_price': current_price,
            'close_reason': 'PARTIAL_TP',
            'open_time': pos.open_time,
            'close_time': datetime.now().isoformat(),
            'sl': pos.sl,          # breakeven SL already applied above
            'tp': pos.tp,
            'leverage': pos.leverage,
            'pnl': partial_pnl,
            'margin': partial_margin,
            'roi_pct': round((partial_pnl / partial_margin * 100), 2) if partial_margin else 0.0,
            'duration_sec': duration_sec,
            'closed_size': close_size,
            'remaining_size': pos.size,
            'exit_mode': pos.exit_mode,
            'tag': pos.tag,
            'max_favorable_excursion': pos.max_favorable_excursion,
            'max_adverse_excursion': pos.max_adverse_excursion,
            'max_rr_achieved': pos.max_rr_achieved,
            'last_smc_signals': pos.last_smc_signals,
            'model_name': pos.model_name,
            'model_confidence': pos.model_confidence,
            'market_fit_score': pos.market_fit_score,
        })

        print(f"[VirtualBroker] PARTIAL_TP {pos.symbol} closed {close_fraction*100:.0f}% "
              f"PnL: {partial_pnl:.2f} USDT, moonbag SL locked to breakeven={pos.sl:.6f}")
        self._save()
        return partial_pnl

    def close_position(self, pos: VirtualPosition, price: float, reason: str):
        pnl = pos.update_pnl(price)
        margin = (pos.size * pos.entry_price) / pos.leverage
        
        # Return margin + pnl
        self.balance += (margin + pnl)
        
        pos.status = "closed"
        pos.close_price = price
        pos.close_reason = reason
        try:
            open_dt = datetime.fromisoformat(pos.open_time)
            duration_sec = round((datetime.now() - open_dt).total_seconds(), 1)
        except Exception:
            duration_sec = 0.0
        roi_pct = round((pnl / margin * 100), 2) if margin else 0.0

        record = pos.__dict__.copy()
        record['close_time'] = datetime.now().isoformat()
        record['margin'] = margin
        record['roi_pct'] = roi_pct
        record['duration_sec'] = duration_sec
        self.history.append(record)
        
        self.positions = [p for p in self.positions if p.id != pos.id]
        print(f"[VirtualBroker] 撟喳? {reason} {pos.symbol} PnL: {pnl:.2f} USDT")
        self._save()

    def on_tick(self, current_price: float, high: float = None, low: float = None):
        """Update PnL and check triggers"""
        high = high or current_price
        low = low or current_price
        
        for pos in list(self.positions):
            # 1. Update PnL
            pos.update_pnl(current_price)
            
            # 2. Check Triggers
            trigger = pos.check_trigger(high, low)
            if trigger:
                # Execute close at trigger price
                close_price = pos.sl if trigger == "SL" else pos.tp
                self.close_position(pos, close_price, trigger)
                
        self._save()

    def get_account_summary(self):
        # Calculate Margin Used
        # Margin = (Size * Entry Price) / Leverage
        # Wait, self.balance was reduced by cost_usd (margin) on open
        # So self.balance is 'Available Margin'
        
        used_margin = 0.0
        unrealized_pnl = 0.0
        open_positions = [p for p in self.positions if getattr(p, 'status', 'open') == 'open']
        
        for p in open_positions:
            margin = (p.size * p.entry_price) / p.leverage
            used_margin += margin
            unrealized_pnl += p.pnl
            
        # Equity = Available (self.balance) + Used Margin + PnL
        equity = self.balance + used_margin + unrealized_pnl
        
        return {
            "equity": equity,
            "balance": self.balance + used_margin, # Total Realized Balance
            "used_margin": used_margin,
            "available": self.balance,
            "unrealized_pnl": unrealized_pnl,
            "positions_count": len(open_positions),
            "vault_balance": self.vault_balance,
            "bullet_number": self.bullet_number,
            "bullets_remaining": int(self.vault_balance / self.bullet_size) if self.bullet_size > 0 else 0,
            "total_capital": equity + self.vault_balance,
        }
