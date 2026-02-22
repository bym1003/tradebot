# Changelog — Run 2026-02-12T15-43-57Z-train01

## 2026-02-12T15:43:57+08:00

### Infrastructure
- [NEW] `D:/multAgent/.env` — OpenClaw-style API key template
- [NEW] `D:/multAgent/.gitignore` — Excludes .env, caches, extracted data
- [NEW] `workspace/scripts/load_env.py` — Python .env loader
- [NEW] `workspace/scripts/load_env.ps1` — PowerShell .env loader

### Run Directory
- [NEW] `workspace/runs/2026-02-12T15-43-57Z-train01/manifest.json`
- [NEW] `workspace/runs/2026-02-12T15-43-57Z-train01/changelog.md`

### Artifacts
- [NEW] `artifacts/data_plan.md` — Data inventory & cleaning plan
- [NEW] `artifacts/context_compact.md` — Context compression summary
- [NEW] `artifacts/train_plan.md` — LoRA + Cloud API training suggestions
- [NEW] `artifacts/dashboard.html` — Training monitoring dashboard

### Datasets
- [NEW] `dataset/sft.jsonl` — 16 SFT samples
- [NEW] `dataset/prefs.jsonl` — 8 DPO preference pairs
- [NEW] `dataset/eval.jsonl` — 10 evaluation samples

### Proposals
- [NEW] `proposals/runtime_env.patch.yaml` — runtime.yaml env integration proposal

### Data Extraction
- [EXTRACTED] `workspace/training_trading_bot/extracted/files8/` — 8 files from files (8).zip
- [EXTRACTED] `workspace/training_trading_bot/extracted/supportSKILL/` — 3 files from supportSKILL.zip

## 2026-02-18T17:45:00+08:00

### Trading Core
- [UPDATED] `workspace/scripts/core/trade_bot.py`
  - Added auto model router (`liquidity_smc_v1` / `wick_liquidity_exit_v2`).
  - Added mandatory long-wick entry controls and side backtest scoring.
  - Added liquidation heatmap TP/SL refinement and model metadata export.
  - Added close-logic training file wiring and expanded bot state fields.
- [UPDATED] `workspace/scripts/core/virtual_broker.py`
  - Added close-logic dataset output (`close_logic_training.jsonl`).
  - Added model metadata fields to positions/history.
  - Added heatmap close reasons (`LIQ_TP`, `LIQ_SL`).
- [NEW] `workspace/scripts/core/models/automodel_v2.py`
  - New V2 auto entry model implementation.

### Dashboard
- [UPDATED] `workspace/scripts/dashboard/monitor_server.py`
  - Added APIs: `/api/models`, `/api/close_logic_samples`, `/api/exit_reasons`, `/api/liquidation_heatmap`.
  - Added overview model/exit summary blocks and close-logic training table rendering.

### Skill Docs
- [UPDATED] `skill/TRADING_LOGIC.md`
- [UPDATED] `skill/UI_AGENTS.md`
- [UPDATED] `skill/README.md`

### 2026-02-18T19:02:00+08:00
- [UPDATED] `workspace/scripts/core/models/automodel_v2.py`
  - Added market-fit gate and context-aware mandatory wick rule.
- [UPDATED] `workspace/scripts/core/trade_bot.py`
  - Added market-fit threshold config and confidence-based leverage boost.
  - Tuned pyramiding for faster winner expansion.
- [UPDATED] `workspace/scripts/core/virtual_broker.py`
  - Recalibrated threat weights/thresholds and reduced premature exits.
  - Tuned impatient/trailing behavior to let trend winners run.
- [UPDATED] `workspace/scripts/dashboard/monitor_server.py`
  - `/api/models` now exposes `model_min_market_fit`; overview model summary updated.

### 2026-02-18T19:39:25+08:00
- [UPDATED] `workspace/scripts/dashboard/monitor_server.py`
  - Added `/api/python_monitors` API to aggregate Python monitoring data.
  - Added monitor freshness checks for bot/optimizer/regime/liquidity/event files.
  - Added `#pythonMonitorSummary` block with `fetchPythonMonitors()` refresh flow.
  - Included monitor summary in `snapshot.raw.python_monitors`.
- [UPDATED] `skill/UI_AGENTS.md`
  - Added section for Python monitor API/block/hook contract.
- [UPDATED] `skill/README.md`
  - Added changelog entry for monitoring data wiring task.

### 2026-02-18T20:05:29+08:00
- [UPDATED] `workspace/scripts/core/virtual_broker.py`
  - Added closed-position migration guard in `_load()` so non-open rows are moved to history.
  - `_save()` now persists open positions only.
  - `close_position()` now removes active positions by `id`.
  - Symbol-open checks now strictly consider open status.
- [UPDATED] `skill/TRADING_LOGIC.md`
  - Added section "Closed Position Migration Guard (2026-02-18)".
- [UPDATED] `skill/README.md`
  - Added changelog entry for stale-position migration fix.

### 2026-02-18T20:51:01+08:00
- [UPDATED] `workspace/scripts/core/trade_bot.py`
  - Loosened entry defaults for high-frequency trigger fit:
    - `LIQUIDITY_MIN_CONFIDENCE=0.18`
    - `MODEL_MIN_MARKET_FIT=0.55`
    - `MANDATORY_WICK_RATIO=1.1`
- [UPDATED] `workspace/scripts/core/virtual_broker.py`
  - Tightened exit behavior:
    - Higher minor threat weights
    - Lower panic/derisk thresholds
    - Earlier impatient close
    - Tighter SCALP/TREND trailing callbacks
- [NEW] `workspace/scripts/core/tarbot_bot.py`
  - Added dedicated launcher profile for loose-entry/strict-exit runtime.
- [NEW] `workspace/scripts/tarbot_bot.py`
  - Added convenience launcher wrapper.
- [UPDATED] `skill/TRADING_LOGIC.md`
- [UPDATED] `skill/README.md`

### 2026-02-18T20:59:02+08:00
- [UPDATED] `workspace/scripts/core/virtual_broker.py`
  - Switched broker state persistence to atomic save (`.tmp` + `os.replace`) to avoid half-written JSON reads.
- [UPDATED] `workspace/scripts/dashboard/monitor_server.py`
  - Added broker read retry and removed stale `bot_state` fallback when broker file exists but is temporarily unreadable.
  - Snapshot positions now filter non-open rows.
- [UPDATED] `workspace/scripts/core/trade_bot.py`
  - Added env-driven entry blocklist: `DISABLE_ENTRY_SYMBOLS`.
  - Exported `disable_entry_symbols` into bot state.
- [RUNTIME] Restarted monitor + tarbot with `DISABLE_ENTRY_SYMBOLS=XRPUSDT` to prevent immediate XRP re-open.
- [UPDATED] `skill/TRADING_LOGIC.md`
- [UPDATED] `skill/README.md`

### 2026-02-18T21:30:48+08:00
- [UPDATED] `workspace/scripts/dashboard/monitor_server.py`
  - Position panel changed to `目前持倉（僅開倉）`.
  - Added strict open-position filtering (`status=open`, no close markers, `size>0`) in model/snapshot/render path.
  - Added `開倉幣種` summary row to reduce symbol misread.
  - Added Liquidity Lab badges `持倉中` / `監控中(無倉)` and monitor clarification note.
- [UPDATED] `skill/UI_AGENTS.md`
  - Added section for Position vs Monitor visual separation rules.
- [UPDATED] `skill/README.md`
  - Added changelog entry for anti-misread position-card update.
- [RUNTIME] Restarted monitor server in persistent mode with working directory `D:\multAgent`.
- [VERIFY] `/api/snapshot`=200, `/api/history`=200, snapshot open symbols currently `SUIUSDT` only.
