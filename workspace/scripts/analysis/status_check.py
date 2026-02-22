"""Quick status check for the trading bot."""
import json, sys
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

LOG = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\logs"

with open(f"{LOG}/bot_state.json") as f:
    s = json.load(f)
with open(f"{LOG}/optimizer_state.json") as f:
    o = json.load(f)
with open(f"{LOG}/virtual_broker.json") as f:
    b = json.load(f)

va = s["virtual_account"]
print("=" * 60)
print("  SMC SNIPER BOT - LIVE STATUS")
print("=" * 60)
print(f"  Cycle:            {s['cycle']}")
print(f"  Equity:           ${va['equity']:.2f}")
print(f"  Balance:          ${va['balance']:.2f}")
print(f"  Unrealized PnL:   ${va['unrealized_pnl']:.2f}")
print(f"  Open Positions:   {va['positions_count']}")
print(f"  Pending Orders:   {s.get('pending_orders', 0)}")
print(f"  ROI:              {s['roi_pct']}%")
print(f"  Net Profit:       ${s.get('net_profit_usd', 0)}")
print(f"  DD Halted:        {s.get('daily_dd_halted')}")
print(f"  Risk/Lev:         {s.get('max_risk_pct')}/{s.get('max_leverage_cap')}x")
print()

print("--- M15 EMA 50 ---")
for sym, val in s.get("h4_emas", {}).items():
    print(f"  {sym}: {val}")
print()

print("--- Open Positions ---")
for p in s.get("virtual_positions", []):
    print(f"  {p['symbol']} {p['side'].upper()} entry={p['entryPrice']:.4f} "
          f"lev={p['leverage']} PnL={p['unrealizedPL']:.2f} tag={p['tag']}")
if not s.get("virtual_positions"):
    print("  (none)")
print()

print("--- Optimizer ---")
print(f"  Trades: {o['total_trades']}  LevAdj: {o['leverage_adjustment']}  "
      f"RiskAdj: {o['risk_adjustment']}  Wins: {o['consecutive_wins']}  "
      f"Losses: {o['consecutive_losses']}  CB: {o['circuit_breaker_active']}")
sym_stats = o.get("symbol_stats", {})
if sym_stats:
    for sym, st in sym_stats.items():
        w, l = st.get("wins", 0), st.get("losses", 0)
        t = w + l
        wr = (w / t * 100) if t else 0
        print(f"    {sym}: W{w}/L{l} ({wr:.0f}%) PnL={st.get('total_pnl', 0):.2f}")
print()

print("--- Last 10 Closed Trades ---")
history = b.get("history", [])
for rec in history[-10:]:
    sz = rec.get("size", 0)
    ep = rec.get("entry_price", 0)
    lv = rec.get("leverage", 1) or 1
    pnl = rec.get("pnl", 0)
    margin = (sz * ep / lv) if sz and ep and lv else 0
    roi = (pnl / margin * 100) if margin else 0
    print(f"  {rec.get('symbol','?')} {rec.get('side','?').upper()} "
          f"entry={ep:.2f} close={rec.get('close_price',0):.2f} "
          f"lev={lv} PnL={pnl:.2f} ROI={roi:.1f}% "
          f"reason={rec.get('close_reason','?')} tag={rec.get('tag','?')}")
if not history:
    print("  (no closed trades yet)")
print(f"\nTotal closed: {len(history)}")

cf = s.get("contrarian_flags", {})
if cf:
    print(f"\nContrarian flags: {cf}")
ls = s.get("last_signal")
if ls:
    print(f"\nLast signal: {ls['symbol']} {ls['action']} conf={ls['confidence']} bias={ls['bias']}")
print("=" * 60)
