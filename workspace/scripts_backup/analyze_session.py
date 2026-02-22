"""
Session Performance Analyzer
Reads sft_training_data.jsonl and generates a full performance report.
"""
import json
import sys
import os
from collections import defaultdict
from datetime import datetime

try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass

LOG_DIR = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\logs"
TRAINING_FILE = os.path.join(LOG_DIR, "sft_training_data.jsonl")

records = []
with open(TRAINING_FILE, 'r', encoding='utf-8') as f:
    for line in f:
        line = line.strip()
        if line:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                pass

# Separate by type
opens = [r for r in records if r.get('type') == 'open']
closes = [r for r in records if r.get('type') == 'close']
convictions = [r for r in records if r.get('type') == 'conviction']
probes = [r for r in records if r.get('type') == 'probe_open']

print(f"Total records: {len(records)}")
print(f"  Opens (stop-entry triggered): {len(opens)}")
print(f"  Closes:      {len(closes)}")
print(f"  Convictions:  {len(convictions)}")
print(f"  Probe Opens:  {len(probes)}")
print()

if not closes:
    print("No closed trades found.")
    sys.exit(0)

# ── Overall P&L ──
total_pnl = sum(c.get('pnl', 0) or 0 for c in closes)
wins = [c for c in closes if (c.get('pnl', 0) or 0) > 0]
losses = [c for c in closes if (c.get('pnl', 0) or 0) < 0]
breakevens = [c for c in closes if (c.get('pnl', 0) or 0) == 0]

print("=" * 70)
print("  TRADE PERFORMANCE SUMMARY")
print("=" * 70)
print(f"  Total Closed Trades: {len(closes)}")
print(f"  Wins:       {len(wins)}  ({len(wins)/len(closes)*100:.1f}%)")
print(f"  Losses:     {len(losses)}  ({len(losses)/len(closes)*100:.1f}%)")
print(f"  Breakeven:  {len(breakevens)}  ({len(breakevens)/len(closes)*100:.1f}%)")
if (len(wins) + len(losses)) > 0:
    print(f"  Win Rate:   {len(wins)/(len(wins)+len(losses))*100:.1f}%")
print()
print(f"  Total PnL:    ${total_pnl:+.2f}")
if wins:
    avg_win = sum(c.get('pnl', 0) for c in wins) / len(wins)
    max_win = max(c.get('pnl', 0) for c in wins)
    print(f"  Avg Win:      ${avg_win:+.2f}")
    print(f"  Max Win:      ${max_win:+.2f}")
if losses:
    avg_loss = sum(c.get('pnl', 0) for c in losses) / len(losses)
    max_loss = min(c.get('pnl', 0) for c in losses)
    print(f"  Avg Loss:     ${avg_loss:+.2f}")
    print(f"  Max Loss:     ${max_loss:+.2f}")
if wins and losses:
    gross_profit = sum(c.get('pnl', 0) for c in wins)
    gross_loss = abs(sum(c.get('pnl', 0) for c in losses))
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf')
    print(f"  Profit Factor: {profit_factor:.2f}")
    print(f"  Gross Profit:  ${gross_profit:+.2f}")
    print(f"  Gross Loss:    ${-gross_loss:+.2f}")
print()

# ── By Symbol ──
print("-" * 70)
print("  BY SYMBOL")
print("-" * 70)
sym_stats = defaultdict(lambda: {'trades': 0, 'wins': 0, 'losses': 0, 'be': 0, 'pnl': 0.0})
for c in closes:
    sym = c.get('symbol', 'UNKNOWN')
    pnl = c.get('pnl', 0) or 0
    sym_stats[sym]['trades'] += 1
    sym_stats[sym]['pnl'] += pnl
    if pnl > 0:
        sym_stats[sym]['wins'] += 1
    elif pnl < 0:
        sym_stats[sym]['losses'] += 1
    else:
        sym_stats[sym]['be'] += 1

print(f"  {'Symbol':<12s} {'Trades':>7s} {'W':>4s} {'L':>4s} {'BE':>4s} {'WR%':>6s} {'PnL':>10s}")
print(f"  " + "-" * 50)
for sym in sorted(sym_stats.keys()):
    s = sym_stats[sym]
    wr = s['wins'] / (s['wins'] + s['losses']) * 100 if (s['wins'] + s['losses']) > 0 else 0
    print(f"  {sym:<12s} {s['trades']:>7d} {s['wins']:>4d} {s['losses']:>4d} {s['be']:>4d} {wr:>5.1f}% ${s['pnl']:>+9.2f}")
print()

# ── By Close Reason ──
print("-" * 70)
print("  BY CLOSE REASON")
print("-" * 70)
reason_stats = defaultdict(lambda: {'count': 0, 'pnl': 0.0})
for c in closes:
    reason = c.get('close_reason', 'UNKNOWN')
    pnl = c.get('pnl', 0) or 0
    reason_stats[reason]['count'] += 1
    reason_stats[reason]['pnl'] += pnl

print(f"  {'Reason':<15s} {'Count':>6s} {'PnL':>10s} {'Avg':>10s}")
print(f"  " + "-" * 45)
for reason in sorted(reason_stats.keys()):
    s = reason_stats[reason]
    avg = s['pnl'] / s['count'] if s['count'] > 0 else 0
    print(f"  {reason:<15s} {s['count']:>6d} ${s['pnl']:>+9.2f} ${avg:>+9.2f}")
print()

# ── By Tag ──
print("-" * 70)
print("  BY POSITION TAG")
print("-" * 70)
tag_stats = defaultdict(lambda: {'count': 0, 'pnl': 0.0, 'wins': 0, 'losses': 0, 'be': 0})
for c in closes:
    tag = c.get('tag', 'normal')
    pnl = c.get('pnl', 0) or 0
    tag_stats[tag]['count'] += 1
    tag_stats[tag]['pnl'] += pnl
    if pnl > 0:
        tag_stats[tag]['wins'] += 1
    elif pnl < 0:
        tag_stats[tag]['losses'] += 1
    else:
        tag_stats[tag]['be'] += 1

print(f"  {'Tag':<12s} {'Count':>6s} {'W':>4s} {'L':>4s} {'BE':>4s} {'WR%':>6s} {'PnL':>10s} {'Avg':>10s}")
print(f"  " + "-" * 60)
for tag in sorted(tag_stats.keys()):
    s = tag_stats[tag]
    wr = s['wins'] / (s['wins'] + s['losses']) * 100 if (s['wins'] + s['losses']) > 0 else 0
    avg = s['pnl'] / s['count'] if s['count'] > 0 else 0
    print(f"  {tag:<12s} {s['count']:>6d} {s['wins']:>4d} {s['losses']:>4d} {s['be']:>4d} {wr:>5.1f}% ${s['pnl']:>+9.2f} ${avg:>+9.2f}")
print()

# ── ROI Distribution ──
print("-" * 70)
print("  ROI DISTRIBUTION (margin-based)")
print("-" * 70)
rois = [c.get('roi_pct', 0) or 0 for c in closes]
if rois:
    buckets = [
        ('< -80%', lambda r: r < -80),
        ('-80% ~ -50%', lambda r: -80 <= r < -50),
        ('-50% ~ -20%', lambda r: -50 <= r < -20),
        ('-20% ~ 0%', lambda r: -20 <= r < 0),
        ('0% (BE)', lambda r: r == 0),
        ('0% ~ 20%', lambda r: 0 < r <= 20),
        ('20% ~ 50%', lambda r: 20 < r <= 50),
        ('50% ~ 100%', lambda r: 50 < r <= 100),
        ('> 100%', lambda r: r > 100),
    ]
    counts = []
    for label, fn in buckets:
        cnt = sum(1 for r in rois if fn(r))
        counts.append((label, cnt))
    max_cnt = max(c for _, c in counts) if counts else 1
    for label, cnt in counts:
        bar = '#' * int(cnt / max(1, max_cnt) * 30)
        print(f"  {label:<15s} {cnt:>4d}  {bar}")
print()

# ── Leverage Distribution ──
print("-" * 70)
print("  LEVERAGE USED")
print("-" * 70)
levs = defaultdict(int)
for c in closes:
    lev = c.get('leverage', 0) or 0
    levs[lev] += 1
max_lev_cnt = max(levs.values()) if levs else 1
for lev in sorted(levs.keys()):
    bar = '#' * int(levs[lev] / max(1, max_lev_cnt) * 30)
    print(f"  {lev:>3d}x  {levs[lev]:>4d}  {bar}")
print()

# ── Timeline ──
print("-" * 70)
print("  SESSION TIMELINE")
print("-" * 70)
times = []
for c in closes:
    ts = c.get('timestamp')
    if ts:
        times.append(ts)
if times:
    first_ts = min(times) / 1000
    last_ts = max(times) / 1000
    first_dt = datetime.fromtimestamp(first_ts)
    last_dt = datetime.fromtimestamp(last_ts)
    duration_hrs = (last_ts - first_ts) / 3600
    print(f"  First close: {first_dt.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Last close:  {last_dt.strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"  Duration:    {duration_hrs:.1f} hours")
    if duration_hrs > 0:
        print(f"  Trades/hour: {len(closes) / duration_hrs:.1f}")
print()

# ── Hourly P&L ──
print("-" * 70)
print("  HOURLY P&L CURVE")
print("-" * 70)
hourly_pnl = defaultdict(float)
for c in closes:
    ts = c.get('timestamp')
    pnl = c.get('pnl', 0) or 0
    if ts:
        dt = datetime.fromtimestamp(ts / 1000)
        hour_key = dt.strftime('%H:00')
        hourly_pnl[hour_key] += pnl

cumulative = 0.0
for hour in sorted(hourly_pnl.keys()):
    pnl = hourly_pnl[hour]
    cumulative += pnl
    if pnl >= 0:
        bar = '+' * min(30, int(pnl / 2))
    else:
        bar = '-' * min(30, int(abs(pnl) / 2))
    print(f"  {hour}  ${pnl:>+7.2f}  (cum: ${cumulative:>+8.2f})  {bar}")
print()

# ── Individual Trade Log (last 20) ──
print("-" * 70)
print(f"  LAST {min(20, len(closes))} CLOSED TRADES")
print("-" * 70)
print(f"  {'Symbol':<10s} {'Side':<5s} {'Tag':<11s} {'Reason':<8s} {'Lev':>4s} {'ROI%':>7s} {'PnL':>9s}")
print(f"  " + "-" * 60)
for c in closes[-20:]:
    sym = c.get('symbol', '?')[:10]
    side = (c.get('side', '?') or '?')[:5]
    tag = (c.get('tag', 'normal') or 'normal')[:11]
    reason = (c.get('close_reason', '?') or '?')[:8]
    lev = c.get('leverage', 0) or 0
    roi = c.get('roi_pct', 0) or 0
    pnl = c.get('pnl', 0) or 0
    print(f"  {sym:<10s} {side:<5s} {tag:<11s} {reason:<8s} {lev:>4d}x {roi:>+6.1f}% ${pnl:>+8.2f}")
print()

# ── Equity Curve (running total) ──
print("-" * 70)
print("  EQUITY CURVE (from $1000 starting)")
print("-" * 70)
equity = 1000.0
equity_curve = [equity]
sorted_closes = sorted(closes, key=lambda c: c.get('timestamp', 0))
for c in sorted_closes:
    pnl = c.get('pnl', 0) or 0
    equity += pnl
    equity_curve.append(equity)

peak = max(equity_curve)
trough = min(equity_curve)
max_dd = 0
running_peak = equity_curve[0]
for eq in equity_curve:
    if eq > running_peak:
        running_peak = eq
    dd = (running_peak - eq) / running_peak * 100 if running_peak > 0 else 0
    if dd > max_dd:
        max_dd = dd

print(f"  Starting:     $1000.00")
print(f"  Final Equity: ${equity:.2f}")
print(f"  Peak:         ${peak:.2f}")
print(f"  Trough:       ${trough:.2f}")
print(f"  Max Drawdown: {max_dd:.2f}%")
print(f"  Return:       {(equity - 1000) / 10:.2f}%")
print()

# Sample 10 points from equity curve
n = len(equity_curve)
if n > 1:
    step = max(1, n // 10)
    for i in range(0, n, step):
        eq = equity_curve[i]
        bar_len = int((eq - 950) / 5)  # rough scale
        bar = '|' * max(0, min(40, bar_len))
        print(f"  Trade {i:>4d}  ${eq:>8.2f}  {bar}")
    # Always show final
    eq = equity_curve[-1]
    bar_len = int((eq - 950) / 5)
    bar = '|' * max(0, min(40, bar_len))
    print(f"  Trade {n-1:>4d}  ${eq:>8.2f}  {bar}  << FINAL")

print()
print("=" * 70)
print("  REPORT GENERATED SUCCESSFULLY")
print("=" * 70)
