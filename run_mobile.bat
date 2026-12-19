@echo off
rem 双击此处：以手机界面（Flet）启动 Physics Calculation
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" run_mobile.py %*
) else (
    python run_mobile.py %*
)

if errorlevel 1 (
    echo.
    echo 启动失败，上面是错误信息。
    pause
)
