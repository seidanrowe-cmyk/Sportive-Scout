@echo off
rem Double-click this file on Windows to set up and open Sportive Scout.
rem Everything stays in this folder (in .venv). Nothing is installed system-wide.
rem Set SPORTIVE_SCOUT_SETUP_ONLY=1 to set up and stop without opening the app.
setlocal
cd /d "%~dp0"
title Sportive Scout
echo Sportive Scout
echo ==============

set "PY="
for %%v in (3.13 3.12 3.14 3.11 3.10) do (
  if not defined PY (
    py -%%v -c "import sys" >nul 2>&1 && set "PY=py -%%v"
  )
)
if not defined PY (
  python -c "import sys; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 14) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  set "WHY=Python 3.10 to 3.14 isn't installed. Get it free from https://www.python.org/downloads/ and then double-click this file again."
  goto fail
)

set "VENV_PY=.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
  echo First-time setup: making a private Python space in this folder...
  %PY% -m venv .venv
  if errorlevel 1 (
    set "WHY=Python couldn't make its private space (.venv)."
    goto fail
  )
)

fc /b requirements.txt .venv\requirements.installed >nul 2>&1
if errorlevel 1 (
  echo Installing what the app needs. The first time takes a few minutes and needs internet...
  "%VENV_PY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
  if errorlevel 1 (
    set "WHY=pip couldn't update. Check the internet connection and try again."
    goto fail
  )
  "%VENV_PY%" -m pip install -r requirements.txt --quiet --disable-pip-version-check
  if errorlevel 1 (
    set "WHY=Installing the app's parts didn't finish. Check the internet connection and try again."
    goto fail
  )
  copy /y requirements.txt .venv\requirements.installed >nul
)

if defined SPORTIVE_SCOUT_SETUP_ONLY (
  "%VENV_PY%" -c "import streamlit, onnxruntime, cv2, anthropic; print('Setup check passed.')"
  if errorlevel 1 (
    set "WHY=The app's parts didn't load."
    goto fail
  )
  exit /b 0
)

echo.
echo Opening Sportive Scout in your web browser.
echo Keep this window open while you use the app. Close it (or press Ctrl+C) to stop.
echo.
"%VENV_PY%" -m streamlit run app.py
pause
exit /b 0

:fail
echo.
echo Sportive Scout couldn't start: %WHY%
echo See COACH_GUIDE.md (the "If something goes wrong" part).
if not defined SPORTIVE_SCOUT_SETUP_ONLY pause
exit /b 1
