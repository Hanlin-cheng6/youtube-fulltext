@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 双击即可打开 PowerShell 服务管理；也可带参数: service.bat install|start|stop|restart|status|logs|uninstall
if "%~1"=="" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0service.ps1" status
  echo.
  echo 可用命令: service.bat install ^| start ^| stop ^| restart ^| status ^| logs ^| uninstall
  pause
) else (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0service.ps1" %*
)
