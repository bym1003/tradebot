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

# Execution policy
SESSION_PRINCIPAL_USD = 1000.0
FIXED_ORDER_COST_USD = 100.0
BASE_LEVERAGE = 50
MIN_TRADES_PER_15M = 0
WINDOW_SECONDS = 15 * 60
CYCLE_SLEEP_SECONDS = 10
MAX_OPEN_PER_SYMBOL = 3
MAX_OPEN_TOTAL = 10
FORCE_OPEN_ENABLED = False
FORCE_LEVERAGE = 30
RESET_EQUITY_THRESHOLD_USD = 0.0

# Water Testing (Probe) constants
PROBE_CONFIDENCE_THRESHOLD = 0.65  # Below this → open probes
PROBE_MARGIN_USD = 25.0            # 25 USDT margin per probe (50 total for pair)
PROBE_LEVERAGE = 10                # Conservative 10x
PROBE_SL_PCT = 0.005              # 0.5% tight SL
CONVICTION_ROI_THRESHOLD = 0.10    # 10% ROI on margin triggers conviction
CONVICTION_MARGIN_USD = 150.0      # Full size conviction position
CONVICTION_LEVERAGE_FLOOR = 20     # Minimum leverage for conviction

# Contrarian Detection constants
CONTRARIAN_LOOKBACK = 5            # Check last N trades per symbol
CONTRARIAN_MIN_LOSSES = 3          # Minimum consecutive same-direction losses to trigger
CONTRARIAN_LOSS_THRESHOLD = -1.5   # Cumulative ROI < -150% triggers flip
CONTRARIAN_DECAY_CYCLES = 100      # ~16 minutes before auto-expiry

LOG_DIR = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\logs"
STATE_FILE = os.path.join(LOG_DIR, "bot_state.json")
TRADE_FILE = os.path.join(LOG_DIR, "paper_trades.jsonl")
BROKER_FILE = os.path.join(LOG_DIR, "virtual_broker.json")
OPTIMIZER_STATE = os.path.join(LOG_DIR, "optimizer_state.json")
TRAINING_FILE = os.path.join(LOG_DIR, "sft_training_data.jsonl")
MAJOR_EVENTS_FILE = os.path.join(LOG_DIR, "major_events.jsonl")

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


def can_open_more(broker, symbol):
    if len(broker.positions) >= MAX_OPEN_TOTAL:
        return False
    if count_open_for_symbol(broker, symbol) >= MAX_OPEN_PER_SYMBOL:
        return False
    return True


def get_probes_for_symbol(broker, symbol):
    """Return list of probe positions for a given symbol."""
    return [p for p in broker.positions if p.symbol == symbol and p.tag == "probe"]


def has_active_probes(broker, symbol):
    """Check if there are active probe positions for a symbol."""
    return len(get_probes_for_symbol(broker, symbol)) > 0


def can_open_probe_pair(broker, symbol):
    """Check if we have room for 2 probe positions within MAX_OPEN limits."""
    if len(broker.positions) + 2 > MAX_OPEN_TOTAL:
        return False
    if count_open_for_symbol(broker, symbol) + 2 > MAX_OPEN_PER_SYMBOL:
        return False
    return True


def open_probe_pair(broker, symbol, current_price):
    """Open both long + short probe positions simultaneously."""
    long_sl = current_price * (1 - PROBE_SL_PCT)
    short_sl = current_price * (1 + PROBE_SL_PCT)

    long_pos = broker.open_position(
        symbol=symbol, side="buy", price=current_price,
        cost_usd=PROBE_MARGIN_USD, leverage=PROBE_LEVERAGE,
        sl=long_sl, tp=None, tag="probe",
    )
    short_pos = broker.open_position(
        symbol=symbol, side="sell", price=current_price,
        cost_usd=PROBE_MARGIN_USD, leverage=PROBE_LEVERAGE,
        sl=short_sl, tp=None, tag="probe",
    )
    return long_pos, short_pos


def check_conviction_trigger(broker, symbol):
    """Check if a winning probe crossed ROI threshold.

    Returns (winning_probe, losing_probe) or (None, None).
    If one probe already SL'd, losing_probe may be None.
    """
    probes = get_probes_for_symbol(broker, symbol)
    if not probes:
        return None, None

    for probe in probes:
        margin = (probe.size * probe.entry_price) / probe.leverage
        if margin <= 0:
            continue
        roi = probe.pnl / margin
        if roi >= CONVICTION_ROI_THRESHOLD:
            # This probe is the winner — find the loser
            loser = None
            for other in probes:
                if other.id != probe.id:
                    loser = other
                    break
            return probe, loser

    return None, None


def prune_trade_times(q):
    now = time.time()
    while q and (now - q[0]) > WINDOW_SECONDS:
        q.popleft()


def choose_force_side(signal_bias, m15_data):
    b = (signal_bias or "").lower()
    if b == "bullish":
        return "buy"
    if b == "bearish":
        return "sell"
    if len(m15_data) >= 5 and m15_data[-1]["close"] >= m15_data[-5]["close"]:
        return "buy"
    return "sell"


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


class ContraryTracker:
    """Detect consecutive same-direction losses per symbol and flag for signal flip."""

    def __init__(self):
        # {symbol: {direction: {"cycle": int, "cum_roi": float}}}
        self.flags = {}

    def check_and_flag(self, broker_history, symbol, direction, current_cycle):
        """Return True if signal should be flipped for this symbol+direction."""
        # Check existing flag
        sym_flags = self.flags.get(symbol, {})
        existing = sym_flags.get(direction)
        if existing:
            if (current_cycle - existing["cycle"]) < CONTRARIAN_DECAY_CYCLES:
                return True
            else:
                # Expired — remove
                sym_flags.pop(direction, None)

        # Analyse recent history for this symbol
        symbol_trades = [r for r in broker_history if r.get("symbol") == symbol]
        recent = symbol_trades[-CONTRARIAN_LOOKBACK:] if len(symbol_trades) >= CONTRARIAN_LOOKBACK else symbol_trades
        if len(recent) < CONTRARIAN_MIN_LOSSES:
            return False

        # Check last MIN_LOSSES trades matching this direction
        same_dir = [r for r in recent if r.get("side") == direction]
        tail = same_dir[-CONTRARIAN_MIN_LOSSES:] if len(same_dir) >= CONTRARIAN_MIN_LOSSES else same_dir
        if len(tail) < CONTRARIAN_MIN_LOSSES:
            return False

        # All must be losses
        if not all(r.get("pnl", 0) < 0 for r in tail):
            return False

        # Check cumulative ROI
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
        """When flipped direction profits, clear the original direction flag."""
        opposite = "sell" if direction == "buy" else "buy"
        sym_flags = self.flags.get(symbol, {})
        sym_flags.pop(opposite, None)

    def get_flag_info(self, symbol, direction):
        return self.flags.get(symbol, {}).get(direction)

    def get_all_flags(self):
        """Return serialisable dict of all active flags."""
        return {sym: dict(dirs) for sym, dirs in self.flags.items() if dirs}


def flip_signal(action, current_price, stop_loss, take_profit):
    """Mirror a signal: buy<->sell, SL/TP reflected around entry."""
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
        # Fallback conservative SL/TP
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


def run_bot_loop():
    client = BitgetClient()
    broker = (
        VirtualBroker(initial_balance=SESSION_PRINCIPAL_USD, file_path=BROKER_FILE)
        if not os.path.exists(BROKER_FILE)
        else VirtualBroker(file_path=BROKER_FILE)
    )

    optimizer = AdaptiveOptimizer()
    optimizer.load_state(OPTIMIZER_STATE)

    engine_config = EngineConfig(
        mode="paper",
        account_balance=broker.balance,
        asset_type="crypto",
        contract=ContractConfig(
            leverage=BASE_LEVERAGE,
            max_leverage=50,
            auto_leverage=True,
            risk_per_trade_pct=0.10,
            min_rr_ratio=1.0,
        ),
        optimizer=optimizer,
    )

    safe_print("=" * 64)
    safe_print("OPENCLAW SMC bot started")
    safe_print(f"watchlist: {', '.join(SYMBOLS)}")
    safe_print(f"target: >= {MIN_TRADES_PER_15M} trades / 15m")
    safe_print(f"fixed order cost: {FIXED_ORDER_COST_USD} USDT | principal: {SESSION_PRINCIPAL_USD} USDT")
    safe_print("=" * 64)

    if broker.balance < 0 or len(broker.positions) > MAX_OPEN_TOTAL:
        reset_broker_session(
            broker,
            reason="startup normalization: invalid balance or too many open positions",
        )

    cycle_count = 0
    trade_open_times = deque()
    contrarian = ContraryTracker()

    while True:
        try:
            cycle_count += 1
            broker.update_account()
            equity_now = broker.balance + broker.get_unrealized_pnl()
            engine_config.account_balance = max(equity_now, SESSION_PRINCIPAL_USD)

            prune_trade_times(trade_open_times)
            trades_15m = len(trade_open_times)
            need_more = max(0, MIN_TRADES_PER_15M - trades_15m)
            opened_this_cycle = 0
            last_signal_export = None

            for symbol in SYMBOLS:
                safe_print(f"[{datetime.now().strftime('%H:%M:%S')}] scanning {symbol} ...")

                try:
                    m15_data = clean_candles(client.get_candles(symbol, "15m", 200))
                    m5_data = clean_candles(client.get_candles(symbol, "5m", 200))
                    m1_data = clean_candles(client.get_candles(symbol, "1m", 200))
                except Exception as e:
                    safe_print(f"\nAPI error {symbol}: {e}")
                    continue

                if not m15_data or not m5_data or not m1_data:
                    continue

                current_price = m15_data[-1]["close"]
                m1_high = m1_data[-1]["high"] if m1_data else current_price
                m1_low = m1_data[-1]["low"] if m1_data else current_price
                history_len_before = len(broker.history)
                broker.on_tick_symbol(symbol, current_price, high=m1_high, low=m1_low)

                # Log newly closed positions to training file
                if len(broker.history) > history_len_before:
                    for closed_rec in broker.history[history_len_before:]:
                        c_size = closed_rec.get("size", 0)
                        c_entry = closed_rec.get("entry_price", 0)
                        c_lev = closed_rec.get("leverage", 1) or 1
                        c_pnl = closed_rec.get("pnl", 0)
                        c_margin = (c_size * c_entry / c_lev) if c_size and c_entry and c_lev else 0
                        c_roi = (c_pnl / c_margin * 100) if c_margin else 0
                        close_record = {
                            "timestamp": int(time.time() * 1000),
                            "type": "close",
                            "symbol": closed_rec.get("symbol", symbol),
                            "position_id": closed_rec.get("id"),
                            "side": closed_rec.get("side"),
                            "entry_price": closed_rec.get("entry_price"),
                            "close_price": closed_rec.get("close_price"),
                            "size": c_size,
                            "pnl": closed_rec.get("pnl"),
                            "roi_pct": round(c_roi, 2),
                            "margin": round(c_margin, 4),
                            "close_reason": closed_rec.get("close_reason"),
                            "leverage": closed_rec.get("leverage"),
                            "tag": closed_rec.get("tag", "normal"),
                        }
                        append_jsonl(TRAINING_FILE, close_record)

                        # Feed optimizer reward/penalty
                        try:
                            tr = TradeRecord(
                                trade_id=closed_rec.get("id", ""),
                                timestamp=int(time.time() * 1000),
                                symbol=closed_rec.get("symbol", symbol),
                                action=closed_rec.get("side", ""),
                                entry_price=c_entry,
                                exit_price=closed_rec.get("close_price", 0),
                                leverage=c_lev,
                                position_size_usd=c_margin * c_lev,
                                pnl_usd=c_pnl,
                                is_winner=(c_pnl > 0),
                            )
                            optimizer.record_trade(tr)
                        except Exception:
                            pass

                        # Contrarian: clear flag when flipped direction profits
                        if c_pnl > 0:
                            contrarian.on_success(
                                closed_rec.get("symbol", symbol),
                                closed_rec.get("side", ""),
                            )

                md = MarketData(m1_data, m5_data, m15_data, current_timestamp=int(time.time() * 1000), symbol=symbol)
                signal = generate_signal(md, engine_config)

                last_signal_export = {
                    "symbol": symbol,
                    "action": signal.action,
                    "confidence": signal.confidence,
                    "reason": signal.rejection_reason,
                    "sl": signal.stop_loss,
                    "tp": signal.take_profit,
                    "bias": signal.bias,
                    "killzone": signal.killzone,
                    "logs": [
                        {
                            "step": l.step,
                            "name": l.name,
                            "passed": l.passed,
                            "details": str(l.details),
                        }
                        for l in (signal.pipeline_log or [])
                    ],
                }

                # --- Contrarian Detection ---
                contrarian_flipped = False
                if signal.action in ("buy", "sell"):
                    if contrarian.check_and_flag(broker.history, symbol, signal.action, cycle_count):
                        orig_action = signal.action
                        new_side, new_sl, new_tp = flip_signal(
                            signal.action, current_price, signal.stop_loss, signal.take_profit,
                        )
                        signal.action = new_side
                        signal.stop_loss = new_sl
                        signal.take_profit = new_tp
                        contrarian_flipped = True
                        flag_info = contrarian.get_flag_info(symbol, orig_action)
                        safe_print(
                            f"\n*** CONTRARIAN FLIP {symbol}: {orig_action.upper()}->{new_side.upper()} "
                            f"(cum_roi={flag_info.get('cum_roi') if flag_info else '?'})"
                        )

                # --- Three-way execution branch ---
                has_signal = signal.action in ("buy", "sell")
                confidence = signal.confidence

                # Branch 1: Conviction check — if probes exist, see if winner emerged
                if has_active_probes(broker, symbol):
                    winner, loser = check_conviction_trigger(broker, symbol)
                    if winner is not None:
                        # Close loser if still open
                        if loser is not None:
                            broker.close_position(loser, current_price, "PROBE_LOSS")
                            safe_print(f"\nPROBE LOSS {symbol} {loser.side.upper()} closed")

                        # Determine conviction direction and params
                        conv_side = winner.side
                        if has_signal and signal.action == conv_side:
                            conv_sl = signal.stop_loss
                            conv_tp = signal.take_profit
                        else:
                            # Conservative defaults when signal doesn't match winner
                            if conv_side == "buy":
                                conv_sl = current_price * 0.99
                                conv_tp = current_price * 1.02
                            else:
                                conv_sl = current_price * 1.01
                                conv_tp = current_price * 0.98
                        conv_lev = max(int(signal.leverage or BASE_LEVERAGE), CONVICTION_LEVERAGE_FLOOR)

                        if broker.balance >= CONVICTION_MARGIN_USD:
                            try:
                                conv_pos = broker.open_position(
                                    symbol=symbol, side=conv_side, price=current_price,
                                    cost_usd=CONVICTION_MARGIN_USD, leverage=conv_lev,
                                    sl=conv_sl, tp=conv_tp, tag="conviction",
                                )
                                trade_open_times.append(time.time())
                                opened_this_cycle += 1

                                append_jsonl(TRAINING_FILE, {
                                    "timestamp": int(time.time() * 1000),
                                    "type": "conviction",
                                    "symbol": symbol,
                                    "winner_probe_id": winner.id,
                                    "signal": {
                                        "action": signal.action,
                                        "confidence": confidence,
                                        "bias": signal.bias,
                                    },
                                    "execution": {
                                        "position_id": conv_pos.id,
                                        "side": conv_side,
                                        "entry": current_price,
                                        "cost_usd": CONVICTION_MARGIN_USD,
                                        "leverage": conv_lev,
                                        "sl": conv_sl,
                                        "tp": conv_tp,
                                        "tag": "conviction",
                                    },
                                })

                                safe_print(
                                    f"\nCONVICTION {symbol} {conv_side.upper()} @ {current_price:.4f} "
                                    f"lev={conv_lev} cost={CONVICTION_MARGIN_USD:.2f}"
                                )
                            except Exception as te:
                                safe_print(f"\nConviction error {symbol}: {te}")

                # Branch 2: High confidence direct entry (current behavior)
                elif has_signal and confidence >= PROBE_CONFIDENCE_THRESHOLD and can_open_more(broker, symbol):
                    forced = False
                    open_side = signal.action
                    open_sl = signal.stop_loss
                    open_tp = signal.take_profit
                    open_cost = FIXED_ORDER_COST_USD
                    open_lev = int(signal.leverage or BASE_LEVERAGE)

                    # Force-open fallback (currently disabled)
                    if FORCE_OPEN_ENABLED and need_more > 0:
                        forced = True
                        open_side = choose_force_side(signal.bias, m15_data)
                        if open_side == "buy":
                            open_sl = current_price * 0.992
                            open_tp = current_price * 1.012
                        else:
                            open_sl = current_price * 1.008
                            open_tp = current_price * 0.988
                        open_cost = FIXED_ORDER_COST_USD
                        open_lev = FORCE_LEVERAGE

                    try:
                        if broker.balance < FIXED_ORDER_COST_USD:
                            continue

                        pos = broker.open_position(
                            symbol=symbol,
                            side=open_side,
                            price=current_price,
                            cost_usd=open_cost,
                            leverage=open_lev,
                            sl=open_sl,
                            tp=open_tp,
                            tag="normal",
                        )

                        trade_open_times.append(time.time())
                        opened_this_cycle += 1
                        prune_trade_times(trade_open_times)
                        need_more = max(0, MIN_TRADES_PER_15M - len(trade_open_times))

                        training_record = {
                            "timestamp": int(time.time() * 1000),
                            "type": "open",
                            "symbol": symbol,
                            "forced": forced,
                            "tag": "normal",
                            "contrarian_flip": contrarian_flipped,
                            "signal": {
                                "action": signal.action,
                                "confidence": signal.confidence,
                                "bias": signal.bias,
                                "poi_type": signal.poi_type,
                                "killzone": signal.killzone,
                                "reason": signal.rejection_reason,
                                "entry_price": signal.entry_price,
                            },
                            "execution": {
                                "position_id": pos.id,
                                "side": open_side,
                                "entry": current_price,
                                "cost_usd": open_cost,
                                "leverage": open_lev,
                                "sl": open_sl,
                                "tp": open_tp,
                            },
                            "market_context": {
                                "m15_last_5": m15_data[-5:],
                            },
                        }
                        append_jsonl(TRAINING_FILE, training_record)
                        append_jsonl(
                            TRADE_FILE,
                            {
                                "time": datetime.now().isoformat(),
                                "symbol": symbol,
                                "action": open_side,
                                "price": current_price,
                                "forced": forced,
                                "reason": signal.rejection_reason,
                                "bias": signal.bias,
                                "killzone": signal.killzone,
                            },
                        )

                        safe_print(
                            f"\nOPEN {symbol} {open_side.upper()} @ {current_price:.4f} "
                            f"lev={open_lev} cost={open_cost:.2f} forced={forced}"
                        )
                    except Exception as te:
                        safe_print(f"\nExecution error {symbol}: {te}")

                # Branch 3: Low confidence probe entry
                elif has_signal and confidence < PROBE_CONFIDENCE_THRESHOLD and not has_active_probes(broker, symbol):
                    if can_open_probe_pair(broker, symbol) and broker.balance >= PROBE_MARGIN_USD * 2:
                        try:
                            long_p, short_p = open_probe_pair(broker, symbol, current_price)
                            trade_open_times.append(time.time())
                            opened_this_cycle += 1

                            append_jsonl(TRAINING_FILE, {
                                "timestamp": int(time.time() * 1000),
                                "type": "probe_open",
                                "symbol": symbol,
                                "signal": {
                                    "action": signal.action,
                                    "confidence": confidence,
                                    "bias": signal.bias,
                                },
                                "execution": {
                                    "long_id": long_p.id,
                                    "short_id": short_p.id,
                                    "entry": current_price,
                                    "margin_each": PROBE_MARGIN_USD,
                                    "leverage": PROBE_LEVERAGE,
                                    "sl_pct": PROBE_SL_PCT,
                                    "tag": "probe",
                                },
                            })

                            safe_print(
                                f"\nPROBE {symbol} LONG+SHORT @ {current_price:.4f} "
                                f"margin={PROBE_MARGIN_USD:.0f}x2 lev={PROBE_LEVERAGE}"
                            )
                        except Exception as te:
                            safe_print(f"\nProbe error {symbol}: {te}")

            positions_export = [
                {
                    "symbol": p.symbol,
                    "side": p.side,
                    "size": p.size,
                    "entryPrice": p.entry_price,
                    "unrealizedPL": p.pnl,
                    "leverage": p.leverage,
                    "cTime": p.open_time,
                    "tag": p.tag,
                }
                for p in broker.positions
            ]

            state = {
                "timestamp": int(time.time() * 1000),
                "virtual_account": broker.get_account_summary(),
                "virtual_positions": positions_export,
                "last_signal": last_signal_export,
                "status": f"Scanning {len(SYMBOLS)} pairs",
                "cycle": cycle_count,
                "watchlist": SYMBOLS,
                "trades_last_15m": len(trade_open_times),
                "target_trades_per_15m": MIN_TRADES_PER_15M,
                "opened_this_cycle": opened_this_cycle,
                "contrarian_flags": contrarian.get_all_flags(),
            }

            equity = float(state["virtual_account"].get("equity", 0.0))
            net_profit_usd = equity - SESSION_PRINCIPAL_USD
            roi_pct = (net_profit_usd / SESSION_PRINCIPAL_USD) * 100.0
            state["session_principal_usd"] = SESSION_PRINCIPAL_USD
            state["fixed_order_cost_usd"] = FIXED_ORDER_COST_USD
            state["net_profit_usd"] = round(net_profit_usd, 4)
            state["roi_pct"] = round(roi_pct, 4)

            if equity <= RESET_EQUITY_THRESHOLD_USD:
                event = reset_broker_session(
                    broker,
                    reason=f"equity reached {equity:.4f} <= {RESET_EQUITY_THRESHOLD_USD:.4f}",
                )
                state["major_event"] = event
                state["virtual_account"] = broker.get_account_summary()
                state["net_profit_usd"] = 0.0
                state["roi_pct"] = 0.0
                trade_open_times.clear()

            safe_json_write(STATE_FILE, state)

            try:
                optimizer.save_state(OPTIMIZER_STATE)
            except Exception:
                pass

            time.sleep(CYCLE_SLEEP_SECONDS)

        except KeyboardInterrupt:
            safe_print("\nStopped.")
            break
        except Exception as e:
            safe_print(f"\nLoop error: {e}")
            traceback.print_exc()
            time.sleep(5)


if __name__ == "__main__":
    run_bot_loop()
