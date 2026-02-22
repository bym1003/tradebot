# AGENT (Global Execution Protocol)

## On Start (MUST DO)
1) Read `AGENTS.md`（專案單一作業入口，含架構與交易規則）.
2) Read `SOUL.md` and follow it.
3) Read `runtime.yaml` and enforce:
   - workspace_root
   - allowed_paths
   - denied_paths
   - tools policy
4) **Before modifying any strategy/trading/risk file**, run `create_strategy_archive(reason="<brief reason>", modified_files=[...])` from `workspace/scripts/strategy_archiver.py` to snapshot the current state. This is mandatory — no exceptions.
5) If the task involves strategy/trading/risk changes, read `skill/README.md` → `skill/TRADING_LOGIC.md` (includes Water Testing / Probe strategy in §10, Contrarian Detection in §11, Strategy Archive in §12).
6) If the task involves frontend/Dashboard changes, read `skill/README.md` → `skill/UI_AGENTS.md`.
7) Confirm the task scope in one sentence.
8) If the task requires file edits, plan changes before editing.

## File Operations Rules
- Only read/write within `workspace_root`.
- Create outputs in `workspace/runs/<run_id>/...`.
- Never modify files outside workspace_root.
- Always keep a minimal changelog in `workspace/runs/<run_id>/changelog.md`.

## Tool Use Rules
- Shell commands must be printed before execution (so user can run them).
- Prefer dry-run or preview mode when possible.
- Any network usage must be explicit and user-approved.

## Strategy Archive Protocol
- **When**: Before any modification to strategy/trading/risk files (`trade_bot.py`, `openclaw_strategy.py`, `virtual_broker.py`, `optimizer_state.json`).
- **How**: `from workspace.scripts.strategy_archiver import create_strategy_archive; create_strategy_archive(reason="...", modified_files=[...])`
- **Output**: `workspace/strategy_archives/{timestamp}/` containing copied files, `manifest.json`, `parameters_snapshot.json`, `trade_summary.json`.
- **Purpose**: Enable version comparison and iterative improvement across strategy changes.

## Completion
- Summarize what changed (files + key diff summary).
- If strategy/trading/risk logic was modified:
  - Update `skill/TRADING_LOGIC.md` accordingly (including Water Testing parameters in §10 if probe/conviction logic changed).
  - Add a changelog entry in `skill/README.md` §2.
- If frontend/Dashboard was modified:
  - Update `skill/UI_AGENTS.md` §2 accordingly (if panels/KPI/charts changed).
  - Add a changelog entry in `skill/README.md` §2.
- Provide next commands to run/tests to verify.
