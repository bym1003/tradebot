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
import time
from typing import Dict, List, Optional
from datetime import datetime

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
                        self.positions.append(pos)
                # Restore vault/bullet fields
                self.vault_balance = data.get('vault_balance', self.vault_balance)
                self.bullet_number = data.get('bullet_number', 1)
                self.bullet_size = data.get('bullet_size', self.bullet_size)
                self.bullet_start_balance = data.get('bullet_start_balance', self.balance)
                self.reload_history = data.get('reload_history', [])
                print(f"[VirtualBroker] 撌脰??亙董?塚?擗?: {self.balance:.2f} USDT")
            except Exception as e:
                print(f"[VirtualBroker] 頛憭望?: {e}")

    def _save(self):
        if not self.file_path: return
        data = {
            'balance': self.balance,
            'vault_balance': self.vault_balance,
            'bullet_number': self.bullet_number,
            'bullet_size': self.bullet_size,
            'bullet_start_balance': self.bullet_start_balance,
            'reload_history': self.reload_history,
            'positions': [p.__dict__ for p in self.positions],
            'pending_orders': [o.to_dict() for o in self.pending_orders],
            'history': self.history
        }
        with open(self.file_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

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
        return any(p.symbol == symbol for p in self.positions)

    def get_position_for_symbol(self, symbol: str) -> Optional[VirtualPosition]:
        """Return the open position for this symbol, or None."""
        for p in self.positions:
            if p.symbol == symbol:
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
                      tag: str = "normal", trend_ema: float = None):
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

    def on_tick_symbol(self, symbol: str, current_price: float, high: float = None, low: float = None):
        """Update one symbol only, used by trade_bot loop."""
        high = high or current_price
        low = low or current_price
        for pos in list(self.positions):
            if pos.symbol != symbol:
                continue
            pos.update_pnl(current_price)

            # --- Hybrid exit logic (Structure-Aware) ---
            margin = (pos.size * pos.entry_price) / pos.leverage
            roi = pos.pnl / margin if margin > 0 else 0

            # === ZOMBIE KILLER: Close stagnant trades ===
            try:
                open_dt = datetime.fromisoformat(pos.open_time)
                elapsed_minutes = (datetime.now() - open_dt).total_seconds() / 60.0
            except Exception:
                elapsed_minutes = 0

            if elapsed_minutes > 15 and roi < 0.05:
                # Position held too long with insufficient ROI -- capital efficiency
                self.close_position(pos, current_price, "STAGNATION")
                continue

            # Update peak price (always track regardless of mode)
            if pos.side == 'buy':
                if pos.peak_price is None or high > pos.peak_price:
                    pos.peak_price = high
            else:
                if pos.peak_price is None or low < pos.peak_price:
                    pos.peak_price = low

            # Pyramided positions: do NOT tighten trailing -- trust the structure
            # (Removed aggressive callback * 0.8 tightening)

            if pos.exit_mode == "SCALP":
                # === BRAVE Structural Trailing ===
                # Only trail at meaningful ROI levels. Trust the structure below 20%.
                if roi > 0.50:       # ROI > 50% -> moderate trailing
                    pos.trailing_callback_pct = 0.03    # 3% (was 0.5% at 100%)
                    pos.trailing_active = True
                elif roi > 0.20:     # ROI > 20% -> wide trailing
                    pos.trailing_callback_pct = 0.05    # 5% (was 2% at 30%)
                    pos.trailing_active = True
                # Below 20% ROI: NO trailing. Trust the structural SL.

                # Trailing: once active, SL follows peak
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
                # === Partial TP + Wide Moonbag ===
                if roi > 0.5 and not pos.partial_closed:
                    # Bank 50% of the position
                    self.partial_close_position(pos, current_price, 0.5)
                    # Move SL to breakeven
                    if pos.side == 'buy':
                        pos.sl = max(pos.sl, pos.entry_price) if pos.sl else pos.entry_price
                    else:
                        pos.sl = min(pos.sl, pos.entry_price) if pos.sl else pos.entry_price
                    # WIDE trailing for moonbag -- let it run
                    pos.trailing_callback_pct = 0.08    # 8% wide (was 5%)
                    pos.trailing_active = True
                    margin = (pos.size * pos.entry_price) / pos.leverage

                # Trailing for moonbag
                if pos.trailing_active and pos.peak_price is not None:
                    if pos.side == 'buy':
                        new_sl = pos.peak_price * (1 - pos.trailing_callback_pct)
                        if pos.sl is None or new_sl > pos.sl:
                            pos.sl = new_sl
                    else:
                        new_sl = pos.peak_price * (1 + pos.trailing_callback_pct)
                        if pos.sl is None or new_sl < pos.sl:
                            pos.sl = new_sl

            trigger = pos.check_trigger(high, low)
            if trigger:
                close_price = pos.sl if trigger == "SL" else pos.tp
                reason = trigger
                if trigger == "SL" and pos.trailing_active:
                    reason = "TRAIL"
                self.close_position(pos, close_price, reason)
        self._save()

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

        # Log partial close to history
        self.history.append({
            'id': pos.id,
            'symbol': pos.symbol,
            'side': pos.side,
            'entry_price': pos.entry_price,
            'close_price': current_price,
            'close_reason': 'PARTIAL_TP',
            'close_time': datetime.now().isoformat(),
            'pnl': partial_pnl,
            'closed_size': close_size,
            'remaining_size': pos.size,
            'exit_mode': pos.exit_mode,
            'tag': pos.tag,
        })

        print(f"[VirtualBroker] PARTIAL_TP {pos.symbol} closed {close_fraction*100:.0f}% "
              f"PnL: {partial_pnl:.2f} USDT, remaining size: {pos.size:.4f}")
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
        
        record = pos.__dict__.copy()
        record['close_time'] = datetime.now().isoformat()
        self.history.append(record)
        
        self.positions.remove(pos)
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
        
        for p in self.positions:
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
            "positions_count": len(self.positions),
            "vault_balance": self.vault_balance,
            "bullet_number": self.bullet_number,
            "bullets_remaining": int(self.vault_balance / self.bullet_size) if self.bullet_size > 0 else 0,
            "total_capital": equity + self.vault_balance,
        }
