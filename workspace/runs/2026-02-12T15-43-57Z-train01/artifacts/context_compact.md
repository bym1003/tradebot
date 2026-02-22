# 上下文壓縮摘要

## Objective
訓練一個模型，使其能精準撰寫 OPENCLAW SMC 交易策略引擎相關的結構化技術文件，包括架構說明、模組 API 文件、交易信號報告、風險參數配置、部署文件。

## Constraints（摘自 SOUL / AGENT / runtime）
- **SOUL**: 只產生可驗證的輸出、不編造文件路徑或結果、不列印密鑰
- **AGENT**: 所有文件操作在 `workspace_root` 內、每次 run 產出到 `workspace/runs/<run_id>/`
- **runtime**: workspace 為 `D:/multAgent/workspace`，允許讀寫的僅限 workspace + skill + SOUL.md + AGENT.md
- **tools**: 允許 Python/Node/Git/Pip，network 預設關閉（proposal 建議開啟特定 API）

## Dataset Stats
| 資料集 | 樣本數 | Tags 分布 |
|--------|--------|-----------|
| **sft.jsonl** | 16 | pipeline(3), poi(3), risk(3), filters(3), architecture(1), optimizer(1), deployment(1), signal(1) |
| **prefs.jsonl** | 8 | pipeline(2), poi(2), risk(1), optimizer(1), liquidity(1), env(1) |
| **eval.jsonl** | 10 | pipeline(1), killzone(1), risk(2), poi(2), filters(1), structure(1), optimizer(1), env(1) |
| **總計** | **34 筆** | — |

## Pitfalls
1. **資料量偏少** — 34 筆對 SFT/DPO 訓練不足，建議擴充至 200+ 筆
2. **缺乏真實交易記錄** — 目前全來自程式碼，沒有實際 K 線或交易回測資料
3. **中英混雜** — 原始碼註解中英混用，需統一 output 語言為中文
4. **過度擬合風險** — 樣本高度聚焦 OPENCLAW 特定術語，可能降低通用性
5. **缺少反例** — prefs.jsonl 的 rejected 需要更多「常見錯誤」變體

## Next Steps
1. 從 Bitget API 拉取真實 K 線數據，生成更多基於真實場景的 SFT 樣本
2. 執行回測（backtest），用回測結果生成額外的 prefs 數據（好策略 vs 壞策略）
3. 邀請 AGENT 討論策略修改，將討論過程紀錄為新的訓練樣本
4. 擴充 eval.jsonl 至 50+ 筆，涵蓋邊界情況
5. 建立監控面板追蹤訓練進度和模型效果
