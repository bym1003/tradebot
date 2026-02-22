import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from workspace.scripts.gemini_advisor import analyze_market_context
from workspace.scripts.load_env import load_dotenv

load_dotenv()

print("🚀 測試 Gemini 1.5 Flash 連線...")
response = analyze_market_context(
    symbol="BTCUSDT",
    price=67100,
    timeframe="15m",
    structure_bias="BULLISH",
    indicators={"poi": "Order Block @ 66800", "killzone": "London Open"}
)

print("\n🤖 Gemini 回應:\n" + "="*40)
print(response)
print("="*40)

if "Gemini API 未設定" in response:
    print("❌ 請檢查 .env 中的 GOOGLE_API_KEY 設定")
else:
    print("✅ Gemini API 連接成功！機器人將在觸發交易信號時自動分析。")
