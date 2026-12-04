@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem YouTube 全文整理工具 - Windows 手动启动（前台，占用当前窗口）
rem 后台常驻请用: powershell -ExecutionPolicy Bypass -File service.ps1 install

if not exist ".venv\Scripts\python.exe" (
  echo 正在创建虚拟环境...
  python -m venv .venv
  if errorlevel 1 goto :failed
)

if not exist ".venv\.ready" (
  echo 正在安装依赖，首次需要几分钟...
  call .venv\Scripts\python -m pip install --upgrade pip
  call .venv\Scripts\python -m pip install -r requirements.txt
  if errorlevel 1 goto :failed
  type nul > ".venv\.ready"
)

echo 启动中，浏览器将自动打开 http://127.0.0.1:8765
echo 关闭本窗口或按 Ctrl+C 即可停止
call .venv\Scripts\python app.py
goto :eof

:failed
echo.
echo [失败] 环境准备失败。请确认已安装 Python 3.10+ 且安装时勾选了 "Add Python to PATH"。
pause
exit /b 1
