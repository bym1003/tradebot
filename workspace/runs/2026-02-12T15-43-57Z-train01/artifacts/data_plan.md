# 資料盤點與清洗計畫

## 可用文件清單

### files8.zip（核心引擎 — 8 files）
| 檔案 | 類型 | 行數 | 用途 |
|------|------|------|------|
| `ARCHITECTURE.md` | 文件 | 63 | 系統架構圖、五步驟管線流程、否決條件 |
| `openclaw_engine.py` | Python | 583 | 主引擎：`generate_signal()` 五步驟管線 |
| `market_structure.py` | Python | 280 | Swing Point、BOS/CHoCH、箱體法 |
| `advanced_filters.py` | Python | 438 | CVD 零線規則、Volume Profile POC、ADX |
| `killzone_liquidity.py` | Python | 249 | Killzone 時間窗口、流動性清算偵測 |
| `poi_detection.py` | Python | 352 | OB / FVG / iFVG 訂單塊與公允價值缺口 |
| `risk_management.py` | Python | 207 | 結構性止損、RR 過濾、分批止盈 |
| `test_pipeline.py` | Python | 347 | 整合測試、合成K線數據 |

### supportSKILL.zip（輔助模組 — 3 files）
| 檔案 | 類型 | 行數 | 用途 |
|------|------|------|------|
| `adaptive_optimizer.py` | Python | 415 | 自適應參數優化器、熔斷機制、績效報告 |
| `contract_risk.py` | Python | 544 | 合約風險管理、動態槓桿、分批止盈 |
| `openclaw_engine.py` | Python | 583 | （與 files8 相同副本） |

**總計**：10 個獨立檔案（去重後），~3,500 行程式碼 + 63 行架構文件

---

## 去敏策略

| 類別 | 偵測方法 | 處理方式 |
|------|----------|----------|
| API Key / Token | 含 `key`, `token`, `secret`, `passphrase` 的字串 | 替換為 `<REDACTED>` |
| 帳戶餘額 | `account_balance` 寫死的數值 | 替換為示範值 `10000.0` |
| 個人資料 | email, chat_id, webhook URL | 替換為 placeholder |
| IP / URL | Bitget API 端點 | 保留（公開資訊） |

**掃描結果**：原始碼中未發現真實金鑰或個資洩漏。所有敏感值都使用變數引用（`os.environ.get`）。✅ 安全。

---

## 排除內容
- `test_pipeline.py` 的合成K線資料（無教學價值，只用於測試）
- `openclaw_engine.py` 重複副本（supportSKILL 中的版本）
- 任何 `.pyc` / `__pycache__` 快取檔
