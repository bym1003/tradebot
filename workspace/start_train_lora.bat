@echo off
setlocal EnableExtensions

set "ROOT_DIR=D:\multAgent"
cd /d "%ROOT_DIR%"

set "PYTHONIOENCODING=utf-8"
set "PYTHON_EXE=python"
if exist "%ROOT_DIR%\.venv\Scripts\python.exe" (
  "%ROOT_DIR%\.venv\Scripts\python.exe" -c "import torch" >nul 2>&1
  if errorlevel 1 (
    echo [OPENCLAW] .venv python has no torch, fallback to system python.
  ) else (
    set "PYTHON_EXE=%ROOT_DIR%\.venv\Scripts\python.exe"
  )
)

echo [OPENCLAW] Starting LoRA training...
echo [OPENCLAW] Python: %PYTHON_EXE%
echo [OPENCLAW] Script: workspace\scripts\training\train_lora.py
echo.

"%PYTHON_EXE%" -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)" >nul 2>&1
if errorlevel 1 (
  echo [OPENCLAW] No CUDA GPU found. train_lora.py requires GPU.
  echo [OPENCLAW] Fallback option: workspace\scripts\training\tune_gemini.py
  pause
  exit /b 1
)

"%PYTHON_EXE%" workspace\scripts\training\train_lora.py

echo.
if errorlevel 1 (
  echo [OPENCLAW] Training exited with an error.
) else (
  echo [OPENCLAW] Training finished successfully.
)
pause
