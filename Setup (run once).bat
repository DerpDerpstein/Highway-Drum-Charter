@echo off
setlocal
cd /d "%~dp0"
title Highway Drum Charter - setup
echo.
echo === Highway Drum Charter setup (about 4 GB download, 5-15 minutes) ===
echo.
set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not exist "%UV%" (
  echo Installing uv, a small Python installer...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
)
if not exist "%UV%" (
  echo Could not install uv. Check your internet connection and try again.
  pause
  exit /b 1
)
echo Creating the Python 3.11 environment...
"%UV%" venv .venv --python 3.11 --allow-existing
if errorlevel 1 goto fail
echo Installing PyTorch with CUDA for your NVIDIA GPU...
"%UV%" pip install --python .venv\Scripts\python.exe torch==2.7.1 torchaudio==2.7.1 --index-url https://download.pytorch.org/whl/cu126
if errorlevel 1 goto fail
echo Installing the AI models and the app...
"%UV%" pip install --python .venv\Scripts\python.exe -r requirements.txt
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m hdc.setup_models
if errorlevel 1 goto fail
echo.
echo === Setup finished. Start the app with "Start Highway Drum Charter.bat" ===
if not "%1"=="/nopause" pause
exit /b 0
:fail
echo.
echo === Setup failed. Scroll up to see the error. ===
if not "%1"=="/nopause" pause
exit /b 1
