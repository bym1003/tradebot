"""
OPENCLAW — LLM Training Script (LoRA)

使用 Unsloth / PEFT 進行 Qwen2.5-7B 的高效微調。
資料來源: dataset/sft.jsonl + dataset/sft_real.jsonl
"""
import sys
import os
import json
import torch
from datasets import load_dataset
from unsloth import FastLanguageModel
from trl import SFTTrainer
from transformers import TrainingArguments

# Config
BASE_MODEL = "Qwen/Qwen2.5-7B-Instruct"
MAX_SEQ_LENGTH = 2048
LORA_RANK = 16
OUTPUT_DIR = r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\artifacts\lora_output"

def train():
    print(f"🚀 開始訓練 OPENCLAW 模型 based on {BASE_MODEL}")
    
    # 1. Load Model
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name = BASE_MODEL,
        max_seq_length = MAX_SEQ_LENGTH,
        dtype = None, # Auto detection
        load_in_4bit = True,
    )

    # 2. Add LoRA adapters
    model = FastLanguageModel.get_peft_model(
        model,
        r = LORA_RANK,
        target_modules = ["q_proj", "k_proj", "v_proj", "o_proj",
                          "gate_proj", "up_proj", "down_proj",],
        lora_alpha = 16,
        lora_dropout = 0, # Optimized to 0
        bias = "none",
        use_gradient_checkpointing = True,
        random_state = 3407,
    )

    # 3. Load Data
    data_files = {
        "train": [
            r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\dataset\sft.jsonl",
            r"D:\multAgent\workspace\runs\2026-02-12T15-43-57Z-train01\dataset\sft_real.jsonl" # Include real data if exists
        ]
    }
    # Filter existing files
    data_files["train"] = [f for f in data_files["train"] if os.path.exists(f)]
    
    dataset = load_dataset("json", data_files=data_files, split="train")
    
    # Format for Chat template
    # Instruction/Input/Output -> Chat format
    def formatting_prompts_func(examples):
        convos = []
        texts = []
        for instruction, input, output in zip(examples["instruction"], examples["input"], examples["output"]):
            # Create Qwen chat format
            text = tokenizer.apply_chat_template([
                {"role": "system", "content": "你是 OPENCLAW SMC 策略引擎專家，擅長撰寫結構化的交易分析報告與代碼解釋。"},
                {"role": "user", "content": f"{instruction}\n\n{input}"},
                {"role": "assistant", "content": output}
            ], tokenize = False, add_generation_prompt = False)
            texts.append(text)
        return { "text" : texts, }

    dataset = dataset.map(formatting_prompts_func, batched = True,)

    # 4. Trainer
    trainer = SFTTrainer(
        model = model,
        tokenizer = tokenizer,
        train_dataset = dataset,
        dataset_text_field = "text",
        max_seq_length = MAX_SEQ_LENGTH,
        dataset_num_proc = 2,
        packing = False, # Can make training 5x faster for short sequences
        args = TrainingArguments(
            per_device_train_batch_size = 2,
            gradient_accumulation_steps = 4,
            warmup_steps = 5,
            max_steps = 60, # Small steps for demo/quick tune
            learning_rate = 2e-4,
            fp16 = not torch.cuda.is_bf16_supported(),
            bf16 = torch.cuda.is_bf16_supported(),
            logging_steps = 1,
            optim = "adamw_8bit",
            weight_decay = 0.01,
            lr_scheduler_type = "linear",
            seed = 3407,
            output_dir = OUTPUT_DIR,
        ),
    )

    # 5. Train
    trainer_stats = trainer.train()
    
    # 6. Save
    model.save_pretrained(OUTPUT_DIR)
    tokenizer.save_pretrained(OUTPUT_DIR)
    print(f"🎉 訓練完成！模型已儲存至 {OUTPUT_DIR}")

if __name__ == "__main__":
    try:
        train()
    except Exception as e:
        print(f"❌ 訓練失敗: {e}")
