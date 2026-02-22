"""
OPENCLAW — 真實數據 SFT 生成器

功能：
1. 從 Bitget 抓取最新 M15 K 線
2. 執行 openclaw_engine 分析
3. 將分析結果轉化為 SFT 訓練樣本 (Instruction Tuning Data)
4. 輸出到 dataset/sft_real.jsonl

這些樣本將教導模型如何像專業交易員一樣撰寫行情分析報告。
"""
import sys
import os
import json
import time
from datetime import datetime

# 設定路徑以便 import core.*
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, r"D:\multAgent\workspace\training_trading_bot\package")

from workspace.scripts.utils.bitget_client import BitgetClient
from core.market_structure import detect_swing_points, detect_structure, StructureResult
from core.killzone_liquidity import is_in_killzone, detect_liquidity_sweep, identify_asia_session_range, LiquidityLevel
from core.poi_detection import detect_order_blocks, detect_fvg, find_poi_zones
from core.advanced_filters import calculate_cvd, calculate_volume_profile, calculate_adx
from core.risk_management import RiskConfig

def generate_analysis_report(symbol="BTCUSDT"):
    client = BitgetClient()
    
    # 1. 取得數據
    print(f"正在抓取 {symbol} 數據...")
    m15_raw = client.get_candles(symbol, granularity="15m", limit=200)
    
    if not m15_raw or not isinstance(m15_raw, dict) or m15_raw.get("code") != "00000":
        print("❌ 無法取得 K 線數據")
        return None

    # 轉換 K 線格式: [ts, open, high, low, close, vol, ...] -> dict
    candles = []
    for c in m15_raw["data"]:
        candles.append({
            "ts": int(c[0]),
            "open": float(c[1]),
            "high": float(c[2]),
            "low": float(c[3]),
            "close": float(c[4]),
            "vol": float(c[5])
        })
    # Bitget 返回是倒序（最新在線前），需要反轉為時間正序
    candles.sort(key=lambda x: x["ts"])
    
    current_price = candles[-1]["close"]
    current_ts = candles[-1]["ts"]
    dt = datetime.fromtimestamp(current_ts / 1000)
    
    # 2. 執行分析
    
    # Step 1: Market Structure
    swing_highs, swing_lows = detect_swing_points(candles, left_bars=3, right_bars=3)
    structure = detect_structure(candles, swing_highs, swing_lows)
    
    # Step 2: Killzone
    in_killzone, kz_name = is_in_killzone(current_ts, asset_type='crypto')
    
    # Step 3: Liquidity
    asia_high, asia_low = identify_asia_session_range(candles)
    liquidity_levels = []
    if asia_high: liquidity_levels.append(LiquidityLevel(asia_high, 0, 'asia_high'))
    if asia_low: liquidity_levels.append(LiquidityLevel(asia_low, 0, 'asia_low'))
    sweeps = detect_liquidity_sweep(candles, liquidity_levels)
    
    # Step 5: POI (using M15 for demo, usually M5)
    # 為了簡化，這裡用 M15 模擬 POI 偵測
    obs = detect_order_blocks(candles)
    fvgs = detect_fvg(candles)
    
    # Filters
    # needs daily/weekly for CVD/VP, skipping for simplicity in this SFT generator
    
    # 3. 生成報告文本
    
    bias_str = "看漲 (Bullish)" if structure.bias == "bullish" else "看跌 (Bearish)" if structure.bias == "bearish" else "中性 (Neutral)"
    
    report = f"""# {symbol} OPENCLAW SMC 分析報告
時間: {dt.strftime('%Y-%m-%d %H:%M')} (Price: {current_price:,.2f})

## 1. 市場結構 (M15)
- **方向偏見**: {bias_str}
- **最新事件**: {str(structure.latest_event).upper()}
- **Swing Highs**: {len(structure.swing_highs)} 個識別點
- **Swing Lows**: {len(structure.swing_lows)} 個識別點

## 2. Killzone 狀態
- **當前時段**: {kz_name if in_killzone else "非 Killzone 時段 (No Trade Zone)"}
- **交易建議**: {"✅ 允許交易" if in_killzone else "❌ 暫停交易 (等待 London/NY 開盤)"}

## 3. 流動性分析
- **Asia High**: {asia_high if asia_high else "N/A"}
- **Asia Low**: {asia_low if asia_low else "N/A"}
- **清算事件**: {"✅ 偵測到流動性獵殺 (Sweep)" if sweeps else "❌ 未見明顯清算"}

## 4. 興趣點 (POI)
- **Order Blocks**: 發現 {len(obs)} 個潛在 OB
- **FVG**: 發現 {len(fvgs)} 個公允價值缺口
- **最近 POI**: {f"OB @ {obs[-1].body_low}-{obs[-1].body_high}" if obs else "無"}

## 綜合結論
目前 M15 結構為 **{bias_str}**。
{"建議尋找做多機會" if structure.bias == "bullish" else "建議尋找做空機會" if structure.bias == "bearish" else "建議觀望"}。
{"⚠️ 注意：當前非 Killzone 時段，流動性可能不足。" if not in_killzone else "✅ 時間窗口正確，可關注 M1 CHoCH 確認進場。"}
"""
    
    # 4. 構造 SFT 樣本
    sft_sample = {
        "instruction": f"撰寫 {symbol} 的 SMC 市場結構分析報告",
        "input": f"當前價格: {current_price}, 時間: {dt}",
        "output": report,
        "tags": ["analysis", "real-time", "smc", "report"],
        "source": "generate_sft_from_real_data.py"
    }
    
    return sft_sample

if __name__ == "__main__":
    analyze_symbols = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    output_file = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\dataset\sft_real.jsonl"
    
    new_samples = []
    for sym in analyze_symbols:
        sample = generate_analysis_report(sym)
        if sample:
            new_samples.append(sample)
            print(f"✅ 生成 {sym} 報告成功")
        else:
            print(f"❌ 生成 {sym} 報告失敗")
            
    # Append to file
    if new_samples:
        with open(output_file, "w", encoding="utf-8") as f:
            for s in new_samples:
                f.write(json.dumps(s, ensure_ascii=False) + "\n")
        print(f"\n🎉 已寫入 {len(new_samples)} 筆真實數據 SFT 樣本到 {output_file}")
    else:
        print("\n⚠️ 未生成任何樣本")
