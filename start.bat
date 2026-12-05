@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [Hakimi] 首次运行：正在创建独立 Python 虚拟环境并安装 PySide6...
    python -m venv .venv
    if errorlevel 1 (
        echo [Hakimi] 未找到 python 命令，请先安装 Python 3.10+ 并勾选 Add to PATH。
        pause
        exit /b 1
    )
    ".venv\Scripts\pip.exe" install --upgrade pip
    ".venv\Scripts\pip.exe" install -r requirements.txt
)

echo [Hakimi] 正在唤醒赛博星芒猫猫哈基米...
start "" ".venv\Scripts\pythonw.exe" run.py
