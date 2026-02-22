"""
OPENCLAW — Gemini Tuning Script

此腳本將 dataset/sft.jsonl 格式轉換並上傳至 Google AI Studio 進行模型微調。
適用於沒有本地 GPU 的用戶。
需設定 GOOGLE_API_KEY。
"""
import os
import json
import time
import google.generativeai as genai
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))
from workspace.scripts.utils.load_env import load_dotenv

load_dotenv()

def tune_gemini():
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        print("❌ 請先設定 GOOGLE_API_KEY")
        return

    genai.configure(api_key=api_key)
    
    print("🚀 準備 Gemini 微調數據...")
    
    # 1. Load Data
    sft_path = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\dataset\sft.jsonl"
    real_path = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\dataset\sft_real.jsonl"
    
    training_data = []
    
    def load_rows(path):
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    d = json.loads(line)
                    # Convert to Gemini format: {"text_input": ..., "output": ...}
                    training_data.append({
                        "text_input": f"{d['instruction']}\n{d.get('input','')}",
                        "output": d['output']
                    })
    
    load_rows(sft_path)
    load_rows(real_path)
    
    print(f"📊 載入 {len(training_data)} 筆訓練數據")
    
    # 2. Create Tuned Model
    # Note: As of late 2024, API tuning might require OAuth or specific setup.
    # This is a basic implementation using genai.create_tuned_model if available or providing instructions.
    
    try:
        operation = genai.create_tuned_model(
            # 'source_model': 'models/gemini-1.5-flash-001-tuning',
            source_model='models/gemini-1.0-pro-001', # Verify supported models
            training_data=training_data,
            id=f"openclaw-smc-{int(time.time())}",
            epoch_count=5,
            batch_size=4,
            learning_rate=0.001,
        )
        
        print(f"⏳ 微調作業已提交: {operation.name}")
        print("請前往 Google AI Studio 查看進度: https://aistudio.google.com/")
        
        # for status in operation.wait_bar():
        #     time.sleep(10)
            
        model_result = operation.result()
        print(f"🎉 微調完成! 模型名稱: {model_result.name}")
        
    except Exception as e:
        print(f"❌ 微調提交失敗 (可能是權限或模型支援問題): {e}")
        print("💡 建議直接使用 Google AI Studio 網頁介面匯入 dataset/sft.jsonl")

if __name__ == "__main__":
    tune_gemini()
