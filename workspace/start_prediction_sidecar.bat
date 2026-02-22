@echo off
setlocal EnableExtensions EnableDelayedExpansion

set "WORKSPACE_DIR=D:\multAgent\workspace"
set "ENV_FILE=D:\multAgent\.env"

echo [sidecar] Workspace: %WORKSPACE_DIR%
echo [sidecar] Env file: %ENV_FILE%

if not exist "%ENV_FILE%" (
  echo [ERROR] Missing .env file at: %ENV_FILE%
  echo Create this file with:
  echo   BITGET_API_KEY=your_key
  echo   BITGET_SECRET_KEY=your_secret
  echo   BITGET_PASSPHRASE=your_passphrase
  exit /b 1
)

set "HAS_API=0"
set "HAS_SECRET=0"
set "HAS_PASS=0"

for /f "usebackq tokens=1,* delims==" %%A in ("%ENV_FILE%") do (
  if /I "%%A"=="BITGET_API_KEY" set "HAS_API=1"
  if /I "%%A"=="BITGET_SECRET_KEY" set "HAS_SECRET=1"
  if /I "%%A"=="BITGET_PASSPHRASE" set "HAS_PASS=1"
)

if not "%HAS_API%"=="1" (
  echo [ERROR] BITGET_API_KEY not found in %ENV_FILE%
  exit /b 1
)
if not "%HAS_SECRET%"=="1" (
  echo [ERROR] BITGET_SECRET_KEY not found in %ENV_FILE%
  exit /b 1
)
if not "%HAS_PASS%"=="1" (
  echo [ERROR] BITGET_PASSPHRASE not found in %ENV_FILE%
  exit /b 1
)

cd /d "%WORKSPACE_DIR%"
set "PYTHONIOENCODING=utf-8"

echo [sidecar] Starting Market Predictor...
start "Market Predictor" cmd /k "cd /d %WORKSPACE_DIR% && python scripts\market_predictor.py --interval 15"

echo [sidecar] Starting Prediction Server...
start "Prediction Server" cmd /k "cd /d %WORKSPACE_DIR% && python scripts\prediction_server.py --host 127.0.0.1 --port 8001"

echo [sidecar] Started.
echo [sidecar] Dashboard: http://127.0.0.1:8001/
echo [sidecar] Log file: D:\multAgent\workspace\logs\prediction_history.jsonl
exit /b 0
