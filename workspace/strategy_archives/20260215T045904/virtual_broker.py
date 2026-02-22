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
    def __init__(self, initial_balance: float = 10000.0, file_path: str = None):
        self.balance = initial_balance
        self.positions: List[VirtualPosition] = []
        self.pending_orders: List[PendingOrder] = []
        self.history: List[dict] = []
        self.file_path = file_path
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
                        self.positions.append(pos)
                print(f"[VirtualBroker] 撌脰??亙董?塚?擗?: {self.balance:.2f} USDT")
            except Exception as e:
                print(f"[VirtualBroker] 頛憭望?: {e}")

    def _save(self):
        if not self.file_path: return
        data = {
            'balance': self.balance,
            'positions': [p.__dict__ for p in self.positions],
            'pending_orders': [o.to_dict() for o in self.pending_orders],
            'history': self.history
        }
        with open(self.file_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def open_position(self, symbol: str, side: str, price: float,
                      cost_usd: float, leverage: int,
                      sl: Optional[float] = None, tp: Optional[float] = None,
                      tag: str = "normal"):
        # Calculate size based on cost (Margin) * Leverage
        # Size = (Margin * Leverage) / Price
        size = (cost_usd * leverage) / price

        pos = VirtualPosition(symbol, side, price, size, leverage, sl, tp, tag=tag)
        self.positions.append(pos)
        self.balance -= cost_usd # Deduct margin (simplified)
        print(f"[VirtualBroker] ?? {side.upper()} {symbol} @ {price} (Size: {size:.4f})")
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

    def check_pending_orders(self, symbol, high, low):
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
                pos = self.open_position(
                    symbol=order.symbol, side=order.side, price=order.trigger_price,
                    cost_usd=order.cost_usd, leverage=order.leverage,
                    sl=order.sl, tp=order.tp, tag=order.tag,
                )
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

            # --- Trailing stop logic ---
            risk_dist = abs(pos.entry_price - pos.sl) if pos.sl else 0
            if risk_dist > 0:
                # Update peak price
                if pos.side == 'buy':
                    if pos.peak_price is None or high > pos.peak_price:
                        pos.peak_price = high
                else:
                    if pos.peak_price is None or low < pos.peak_price:
                        pos.peak_price = low

                # Check activation: unrealized profit >= 0.5x risk distance (breakeven)
                if not pos.trailing_active:
                    if pos.side == 'buy' and pos.peak_price is not None:
                        if (pos.peak_price - pos.entry_price) >= risk_dist * 0.5:
                            pos.trailing_active = True
                            pos.sl = max(pos.sl, pos.entry_price)  # Move SL to breakeven
                    elif pos.side == 'sell' and pos.peak_price is not None:
                        if (pos.entry_price - pos.peak_price) >= risk_dist * 0.5:
                            pos.trailing_active = True
                            pos.sl = min(pos.sl, pos.entry_price)  # Move SL to breakeven

                # Trailing: once active, SL follows peak
                if pos.trailing_active and pos.peak_price is not None:
                    if pos.side == 'buy':
                        new_sl = pos.peak_price * (1 - pos.trailing_callback_pct)
                        pos.sl = max(pos.sl, new_sl)  # Only move forward
                    else:
                        new_sl = pos.peak_price * (1 + pos.trailing_callback_pct)
                        pos.sl = min(pos.sl, new_sl)  # Only move forward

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
            "positions_count": len(self.positions)
        }
