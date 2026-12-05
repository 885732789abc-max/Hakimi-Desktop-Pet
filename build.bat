@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    ".venv\Scripts\pip.exe" install -r requirements.txt
)
".venv\Scripts\pip.exe" install pyinstaller
".venv\Scripts\pyinstaller.exe" --noconfirm HakimiCompanion.spec
echo.
echo [Hakimi] 打包完成！输出目录：dist\HakimiCompanion\HakimiCompanion.exe
pause
