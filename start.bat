@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [Hakimi] 首次运行：正在创建独立 Python 虚拟环境...
    python -m venv .venv
    if errorlevel 1 (
        echo [Hakimi] 未找到 python 命令，请先安装 Python 3.10+ 并勾选 Add to PATH。
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -c "import PySide6, PIL" >nul 2>&1
if errorlevel 1 (
    echo [Hakimi] 正在安装桌宠依赖 PySide6 和 Pillow...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 exit /b 1
)

echo [Hakimi] 正在唤醒赛博星芒猫猫哈基米...
start "" ".venv\Scripts\pythonw.exe" run.py
