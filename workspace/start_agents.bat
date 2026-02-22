@echo off
cd /d D:\multAgent

echo Starting Liquidity Lab...
start cmd /k "set PYTHONIOENCODING=utf-8 && python workspace/scripts/core/liquidity_lab.py"

echo Starting Trade Bot...
start cmd /k "set PYTHONIOENCODING=utf-8 && python workspace/scripts/core/trade_bot.py"

echo Starting Monitor Server...
start cmd /k "set PYTHONIOENCODING=utf-8 && python workspace/scripts/dashboard/monitor_server.py"

echo All services started.
pause
