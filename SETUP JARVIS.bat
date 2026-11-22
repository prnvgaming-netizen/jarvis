@echo off
title JARVIS setup
cd /d "%~dp0"
echo.
echo  ==========================================
echo     JARVIS one-click setup (10-30 minutes)
echo  ==========================================
echo.

rem ---- 1. Python
where python >nul 2>nul
if errorlevel 1 (
    echo [1/5] Installing Python 3.13 ...
    winget install -e --id Python.Python.3.13 --accept-package-agreements --accept-source-agreements
    set "PATH=%LOCALAPPDATA%\Programs\Python\Python313;%LOCALAPPDATA%\Programs\Python\Python313\Scripts;%PATH%"
) else (
    echo [1/5] Python found.
)
where python >nul 2>nul
if errorlevel 1 (
    echo.
    echo  Python could not be installed automatically.
    echo  Install it from python.org - tick "Add python.exe to PATH" - then run this file again.
    pause
    exit /b 1
)

rem ---- 2. Private Python environment
if not exist ".venv\Scripts\python.exe" (
    echo [2/5] Creating JARVIS's Python environment ...
    python -m venv .venv
) else (
    echo [2/5] Environment already there.
)
set PY=.venv\Scripts\python.exe

rem ---- 3. Packages
echo [3/5] Installing packages (the long part) ...
%PY% -m pip install --upgrade pip -q
%PY% -m pip install claude-agent-sdk fastapi "uvicorn[standard]" websockets edge-tts psutil pillow pycaw comtypes pypdf pypdfium2 python-docx python-dotenv reportlab numpy pandas matplotlib openpyxl sounddevice miniaudio PyAudioWPatch openwakeword faster-whisper kokoro-onnx mss opencv-python mediapipe pywebview pystray youtube-transcript-api httpx cryptography loguru
if errorlevel 1 goto :piperror
where nvidia-smi >nul 2>nul
if errorlevel 1 (
    echo        No NVIDIA card found: using the CPU version.
    %PY% -m pip install onnxruntime
) else (
    echo        NVIDIA card found: installing GPU support.
    %PY% -m pip install onnxruntime-gpu nvidia-cuda-runtime nvidia-cudnn-cu13 nvidia-cufft nvidia-curand
)
if errorlevel 1 goto :piperror

echo        Downloading the offline voice (optional, ~340 MB) ...
%PY% download_models.py

rem ---- 4. Claude Code (for signing in to Claude)
where claude >nul 2>nul
if errorlevel 1 (
    echo [4/5] Installing Claude Code ...
    powershell -NoProfile -Command "irm https://claude.ai/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
) else (
    echo [4/5] Claude Code found.
)

rem ---- 5. Desktop shortcut
echo [5/5] Adding a JARVIS shortcut to your Desktop ...
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\JARVIS.lnk'); $s.TargetPath='%~dp0START JARVIS.bat'; $s.WorkingDirectory='%~dp0'; $s.WindowStyle=7; $s.Save()"

echo.
echo  ==========================================
echo   Almost done: sign in to Claude.
echo   A browser will open. Log in, come back here,
echo   type  /exit  and press Enter.
echo  ==========================================
pause
claude
echo.
echo  All set! Double-click "JARVIS" on your Desktop, wait a minute, then say "Hey Jarvis".
pause
exit /b 0

:piperror
echo.
echo  A package failed to install. Usually fixed by installing this, then running setup again:
echo  https://aka.ms/vs/17/release/vc_redist.x64.exe
pause
exit /b 1
