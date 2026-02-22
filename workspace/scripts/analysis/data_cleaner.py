"""
Data Cleaner — Remove toxic training data and relabel disaster trades.

Cleans sft_training_data.jsonl for SFT retraining:
1. Remove close records where ROI < 0 (losing trades teach bad entries)
2. Remove trades that fought the M15 trend (side vs bias mismatch)
3. Relabel catastrophic trades (ROI < -100%) as action="hold" to teach avoidance
4. Keep all probe_open records (neutral — direction-agnostic)
5. Keep winning open records as positive examples
"""

import json
import os
import sys
from datetime import datetime

LOG_DIR = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\logs"
INPUT_FILE = os.path.join(LOG_DIR, "sft_training_data.jsonl")
OUTPUT_FILE = os.path.join(LOG_DIR, "sft_training_data_clean.jsonl")
REPORT_FILE = os.path.join(LOG_DIR, "data_cleaning_report.json")

# Thresholds
CATASTROPHIC_ROI = -100.0  # ROI% below this = disaster trade
NEGATIVE_ROI = 0.0         # Remove any close with ROI <= 0


def is_trend_fighting(record):
    """Check if a trade's side opposes the M15 bias."""
    sig = record.get("signal", {})
    bias = (sig.get("bias") or "").lower()
    rec_type = record.get("type", "")

    if rec_type == "open":
        side = record.get("execution", {}).get("side", "")
    elif rec_type == "close":
        side = record.get("side", "")
    elif rec_type == "conviction":
        side = record.get("execution", {}).get("side", "")
    else:
        return False

    if not side or not bias:
        return False

    # buy with bearish bias = fighting trend, sell with bullish = fighting trend
    if side == "buy" and bias == "bearish":
        return True
    if side == "sell" and bias == "bullish":
        return True
    return False


def clean_training_data():
    if not os.path.exists(INPUT_FILE):
        print(f"Input file not found: {INPUT_FILE}")
        return

    stats = {
        "total_input": 0,
        "kept": 0,
        "removed_negative_roi": 0,
        "removed_trend_fighting": 0,
        "relabeled_catastrophic": 0,
        "kept_probe_open": 0,
        "kept_conviction": 0,
        "kept_positive_close": 0,
        "kept_open": 0,
    }

    cleaned = []

    with open(INPUT_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue

            stats["total_input"] += 1
            rec_type = record.get("type", "")

            # --- Close records: filter by ROI ---
            if rec_type == "close":
                roi = record.get("roi_pct", 0)
                pnl = record.get("pnl", 0)

                # Catastrophic trades: relabel as "hold" teaching signal
                if roi <= CATASTROPHIC_ROI:
                    record["original_side"] = record.get("side", "")
                    record["side"] = "hold"
                    record["relabeled"] = True
                    record["relabel_reason"] = f"catastrophic_roi_{roi:.1f}%"
                    cleaned.append(record)
                    stats["relabeled_catastrophic"] += 1
                    stats["kept"] += 1
                    continue

                # Negative ROI: remove entirely
                if pnl <= 0 or roi <= NEGATIVE_ROI:
                    stats["removed_negative_roi"] += 1
                    continue

                # Positive close: keep
                cleaned.append(record)
                stats["kept_positive_close"] += 1
                stats["kept"] += 1
                continue

            # --- Open records: filter trend fighters ---
            if rec_type == "open":
                if is_trend_fighting(record):
                    stats["removed_trend_fighting"] += 1
                    continue
                cleaned.append(record)
                stats["kept_open"] += 1
                stats["kept"] += 1
                continue

            # --- Probe open: always keep (direction-neutral) ---
            if rec_type == "probe_open":
                cleaned.append(record)
                stats["kept_probe_open"] += 1
                stats["kept"] += 1
                continue

            # --- Conviction: filter trend fighters ---
            if rec_type == "conviction":
                if is_trend_fighting(record):
                    stats["removed_trend_fighting"] += 1
                    continue
                cleaned.append(record)
                stats["kept_conviction"] += 1
                stats["kept"] += 1
                continue

            # --- Unknown type: keep ---
            cleaned.append(record)
            stats["kept"] += 1

    # Write cleaned file
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        for record in cleaned:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    # Write report
    stats["output_file"] = OUTPUT_FILE
    stats["timestamp"] = datetime.now().isoformat()
    stats["removal_rate"] = round(
        (1 - stats["kept"] / max(stats["total_input"], 1)) * 100, 2
    )

    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=2, ensure_ascii=False)

    print("=" * 60)
    print("DATA CLEANING REPORT")
    print("=" * 60)
    print(f"  Input records:          {stats['total_input']}")
    print(f"  Output records:         {stats['kept']}")
    print(f"  Removal rate:           {stats['removal_rate']}%")
    print(f"  ---")
    print(f"  Removed (negative ROI): {stats['removed_negative_roi']}")
    print(f"  Removed (trend fight):  {stats['removed_trend_fighting']}")
    print(f"  Relabeled (catastrophic): {stats['relabeled_catastrophic']}")
    print(f"  ---")
    print(f"  Kept (positive close):  {stats['kept_positive_close']}")
    print(f"  Kept (open signals):    {stats['kept_open']}")
    print(f"  Kept (probe_open):      {stats['kept_probe_open']}")
    print(f"  Kept (conviction):      {stats['kept_conviction']}")
    print(f"  ---")
    print(f"  Clean file: {OUTPUT_FILE}")
    print(f"  Report:     {REPORT_FILE}")
    print("=" * 60)

    return stats


if __name__ == "__main__":
    clean_training_data()
