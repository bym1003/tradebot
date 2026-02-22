"""
OPENCLAW — Gemini 1.5 Advisor

利用 Google Gemini 1.5 Flash 模型進行市場分析與策略確認。
"""
import os
import google.generativeai as genai
from typing import Optional

def configure_gemini():
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("⚠️ 無法找到 GOOGLE_API_KEY 或 GEMINI_API_KEY")
        return False
    
    genai.configure(api_key=api_key)
    return True

def analyze_market_context(symbol: str, price: float, timeframe: str, 
                          structure_bias: str, indicators: dict) -> str:
    """
    請求 Gemini 分析當前市場狀態並給出建議
    """
    if not configure_gemini():
        return "Gemini API 未設定，無法分析。"
        
    model = genai.GenerativeModel('gemini-1.5-flash')
    
    prompt = f"""
    你是一個專業的加密貨幣交易員，擅長 SMC (Smart Money Concepts) 策略。
    請根據以下數據，簡短分析 {symbol} 的市場狀態：

    - 當前價格: {price}
    -時框: {timeframe}
    - 市場結構偏見 (Bias): {structure_bias.upper()}
    - 技術指標狀態:
      {indicators}
    
    請回答：
    1. 市場主要趨勢是什麼？
    2. 目前是否適合進場？（結合 SMC 概念如流動性、OB）
    3. 短評一句話建議。
    """
    
    try:
        response = model.generate_content(prompt)
        return response.text
    except Exception as e:
        return f"Gemini 分析錯誤: {e}"

if __name__ == "__main__":
    # Test
    from dotenv import load_dotenv
    load_dotenv(r"D:\multAgent\.env")
    print(analyze_market_context("BTCUSDT", 67000, "15m", "bullish", {"rsi": 55, "ob": "found"}))
