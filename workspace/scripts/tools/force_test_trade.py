"""
OPENCLAW — 強制測試交易脚本

此腳本用於測試：
1. Virtual Broker 開倉邏輯
2. Dashboard 顯示模擬持倉與 PnL 更新
3. 寫入一筆測試交易到 logs/paper_trades.jsonl
"""
import sys
import os
import json
import time
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))

from workspace.scripts.core.virtual_broker import VirtualBroker

LOG_DIR = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\logs"
BROKER_FILE = os.path.join(LOG_DIR, "virtual_broker.json")
STATE_FILE = os.path.join(LOG_DIR, "bot_state.json")
TRADE_FILE = os.path.join(LOG_DIR, "paper_trades.jsonl")

def force_trade():
    print("🚀 正在執行強制開倉測試...")
    
    # 1. Load Broker
    broker = VirtualBroker(file_path=BROKER_FILE)
    current_price = 67100.0 # Mock price
    symbol = "BTCUSDT"
    
    # Check if position exists
    if any(p.symbol == symbol for p in broker.positions):
        print("⚠️ 已有持倉，請先平倉或等待。")
    else:
        # Open Long
        broker.open_position(
            symbol=symbol,
            side="buy",
            price=current_price,
            cost_usd=1000.0,
            leverage=10,
            sl=66000.0,
            tp=68000.0
        )
        print(f"✅ 已建立模擬多單 @ {current_price}")

        # Update State file to force Dashboard refresh
        state = {
            "timestamp": int(time.time() * 1000),
            "symbol": symbol,
            "current_price": current_price,
            "virtual_account": broker.get_account_summary(),
            "last_signal": {
                "action": "buy",
                "confidence": 0.99,
                "reason": "MANUAL_TEST_SIGNAL",
                "sl": 66000.0,
                "tp": 68000.0,
                "bias": "bullish",
                "killzone": "TEST_ZONE",
                "gemini_analysis": "這是測試生成的 Gemini 分析報告範例。\n市場呈現強烈看漲趨勢，流動性充足。\n建議：做多 (Long)。",
                "logs": []
            },
            "status": "running"
        }
        
        # Write state
        temp_file = STATE_FILE + ".tmp"
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
        os.replace(temp_file, STATE_FILE)
        print("✅ Dashboard 狀態已更新 (請查看網頁)")
        
        # Log to paper traces
        with open(TRADE_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "time": datetime.now().isoformat(),
                "symbol": symbol,
                "action": "buy",
                "price": current_price,
                "reason": "MANUAL_TEST",
                "gemini_analysis": "Test Analysis"
            }) + "\n")

if __name__ == "__main__":
    force_trade()
