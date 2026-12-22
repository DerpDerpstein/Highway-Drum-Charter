@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe call "Setup (run once).bat" /nopause
if not exist .venv\Scripts\python.exe exit /b 1
title Highway Drum Charter
set "PATH=%~dp0.venv\Scripts;%PATH%"
set "UV=%USERPROFILE%\.local\bin\uv.exe"
rem keep the YouTube downloader current: YouTube changes often
if exist "%UV%" "%UV%" pip install --python .venv\Scripts\python.exe -q -U "yt-dlp[default]" >nul 2>&1
echo Highway Drum Charter is running at http://localhost:47620/
echo Keep this window open while you chart. Close it when you are done.
.venv\Scripts\python.exe -m hdc.server
pause
