@echo off
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Khong tim thay Python. Hay cai Python 3.9+ va tick "Add to PATH".
    pause
    exit /b 1
)

python -c "import PIL" >nul 2>nul
if errorlevel 1 (
    echo Chua cai Pillow, dang cai...
    python -m pip install --upgrade Pillow
)

python -c "import simple_lama_inpainting" >nul 2>nul
if errorlevel 1 (
    echo.
    echo Chua co che do AI xoa logo LaMa - se tai them ~200MB.
    choice /c YN /n /m "Cai dat bay gio? [Y/N] "
    if errorlevel 2 goto skip_ai
    python -m pip install -r requirements-ai.txt
)
:skip_ai

python watermark_tool.py
if errorlevel 1 pause
