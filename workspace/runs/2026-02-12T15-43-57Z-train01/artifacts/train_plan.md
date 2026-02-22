# 訓練建議

## Route 1: 本機 LoRA（最低成本）

### 推薦 Base Model
| Model | 參數量 | 語言 | 理由 |
|-------|--------|------|------|
| **Qwen2.5-7B-Instruct** | 7B | 中/英 | 中文能力強、開源、可本機跑 |
| Yi-1.5-9B-Chat | 9B | 中/英 | 備選，中文表現佳 |
| Llama-3.1-8B-Instruct | 8B | 英為主 | 如需英文為主的輸出 |

### LoRA 參數建議
```yaml
# 使用 unsloth 或 peft
lora_config:
  r: 16                    # rank
  lora_alpha: 32           # scaling
  target_modules:
    - q_proj
    - k_proj
    - v_proj
    - o_proj
    - gate_proj
    - up_proj
    - down_proj
  lora_dropout: 0.05
  task_type: CAUSAL_LM

training:
  per_device_train_batch_size: 2
  gradient_accumulation_steps: 4
  num_train_epochs: 3
  learning_rate: 2e-4
  warmup_ratio: 0.03
  lr_scheduler_type: cosine
  max_seq_length: 2048
  fp16: true               # 或 bf16 如果 GPU 支援
  logging_steps: 5
  save_strategy: epoch
```

### 硬體需求估算
| 項目 | 最低需求 | 建議 |
|------|----------|------|
| GPU | RTX 3060 12GB | RTX 4070 Ti 16GB+ |
| VRAM | 10GB (7B + LoRA + QLoRA 4bit) | 16GB+ |
| RAM | 16GB | 32GB |
| 存儲 | 20GB | 50GB |
| 訓練時間 | ~30 min (34 samples) | ~2 hr (200+ samples) |

### 執行步驟
```powershell
# 1. 建立虛擬環境
python -m venv D:/multAgent/workspace/.venv
D:/multAgent/workspace/.venv/Scripts/Activate.ps1

# 2. 安裝依賴
pip install torch transformers peft accelerate bitsandbytes
pip install unsloth[colab-new]  # 或 pip install unsloth

# 3. 準備資料（轉換 JSONL → 訓練格式）
python D:/multAgent/workspace/scripts/prepare_sft.py

# 4. 啟動訓練
python D:/multAgent/workspace/scripts/train_lora.py \
  --base_model Qwen/Qwen2.5-7B-Instruct \
  --data_path D:/multAgent/workspace/runs/2026-02-12T15-43-57Z-train01/dataset/sft.jsonl \
  --output_dir D:/multAgent/workspace/runs/2026-02-12T15-43-57Z-train01/artifacts/lora_output \
  --num_epochs 3

# 5. 合併 LoRA 權重
python D:/multAgent/workspace/scripts/merge_lora.py

# 6. 測試
python D:/multAgent/workspace/scripts/eval_model.py \
  --eval_data D:/multAgent/workspace/runs/2026-02-12T15-43-57Z-train01/dataset/eval.jsonl
```

---

## Route 2: 雲端 API 微調

### OpenAI Fine-Tuning

**資料格式轉換**:
```python
# sft.jsonl → OpenAI 格式
# 每行:
{
  "messages": [
    {"role": "system", "content": "你是 OPENCLAW SMC 策略引擎專家。"},
    {"role": "user", "content": "<instruction>\n<input>"},
    {"role": "assistant", "content": "<output>"}
  ]
}
```

**步驟**:
```powershell
# 1. 載入 .env
. D:/multAgent/workspace/scripts/load_env.ps1

# 2. 轉換格式
python D:/multAgent/workspace/scripts/convert_to_openai.py

# 3. 上傳
openai api files.create -f dataset/openai_sft.jsonl -p fine-tune

# 4. 建立微調任務
openai api fine_tuning.jobs.create \
  -t file-abc123 \
  -m gpt-4o-mini-2024-07-18 \
  --suffix "openclaw-smc"
```

**費用估算**: ~$0.50 (34 samples × ~500 tokens × $3/1M tokens × 3 epochs)

### Google Gemini Tuning

**資料格式**:
```json
{
  "text_input": "<instruction>\n<input>",
  "output": "<output>"
}
```

**透過 API**:
```python
import google.generativeai as genai
genai.configure(api_key=os.environ["GEMINI_API_KEY"])

training_data = [...]  # 從 sft.jsonl 轉換
operation = genai.create_tuned_model(
    source_model="models/gemini-1.5-flash-001-tuning",
    training_data=training_data,
    epoch_count=3,
    display_name="openclaw-smc-tuned",
)
```

---

## DPO 訓練（兩條路線都適用）

### 本機 DPO
```bash
pip install trl
python D:/multAgent/workspace/scripts/train_dpo.py \
  --model_path <SFT 後的模型> \
  --data_path dataset/prefs.jsonl \
  --beta 0.1
```

### 注意事項
1. **先 SFT 再 DPO** — DPO 需要 SFT 後的模型作為基底
2. **資料量** — 8 筆 prefs 太少，建議至少 50 筆才有明顯效果
3. **beta 值** — 0.1 是常用起點，太高會限制模型偏離 reference
4. **OpenAI 不支援 DPO** — 只能用本機訓練
