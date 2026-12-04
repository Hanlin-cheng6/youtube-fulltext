<#
YouTube 全文整理工具 · Windows 后台服务管理
用法: powershell -ExecutionPolicy Bypass -File service.ps1 install|start|stop|restart|status|logs|uninstall

开机自启方式：在当前用户的「启动」文件夹放一个快捷方式，登录后静默启动本工具。
不需要管理员权限，不修改系统注册表服务项。
#>
param([Parameter(Position = 0)][string]$Action = "status")

$ErrorActionPreference = "Stop"
$Dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ScriptPath = $MyInvocation.MyCommand.Path
$Port = 8765
$VenvDir = Join-Path $Dir ".venv"
$Python = Join-Path $VenvDir "Scripts\python.exe"
$AppPy = Join-Path $Dir "app.py"
$LogDir = Join-Path $Dir "logs"
$LogOut = Join-Path $LogDir "service.out.log"
$LogErr = Join-Path $LogDir "service.err.log"
$StartupDir = [Environment]::GetFolderPath("Startup")
$ShortcutPath = Join-Path $StartupDir "youtube-fulltext.lnk"

function Write-Ok([string]$Msg) { Write-Host "[OK] $Msg" -ForegroundColor Green }
function Write-Info([string]$Msg) { Write-Host $Msg -ForegroundColor Cyan }

function Get-ServicePid {
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($conn) { return @($conn)[0].OwningProcess }
    return $null
}

function Show-Usage {
    Write-Info "用法: service.ps1 install|start|stop|restart|status|logs|uninstall"
    Write-Host "  install   安装依赖并注册开机自启（后台运行，不占窗口）"
    Write-Host "  start     启动服务（已安装时）"
    Write-Host "  stop      停止服务"
    Write-Host "  restart   重启服务"
    Write-Host "  status    查看服务与端口状态"
    Write-Host "  logs      查看运行日志"
    Write-Host "  uninstall 停止服务并取消自启"
}

function Prepare-Env {
    if (-not (Test-Path $Python)) {
        Write-Info "正在创建虚拟环境..."
        & python -m venv $VenvDir
        if ($LASTEXITCODE -ne 0) { throw "创建虚拟环境失败，请先安装 Python 3.10+ 并勾选 Add Python to PATH" }
    }
    $Ready = Join-Path $VenvDir ".ready"
    if (-not (Test-Path $Ready)) {
        Write-Info "正在安装依赖（首次需要几分钟）..."
        & $Python -m pip install --upgrade pip
        & $Python -m pip install -r (Join-Path $Dir "requirements.txt")
        if ($LASTEXITCODE -ne 0) { throw "依赖安装失败，请检查网络后重试" }
        New-Item -ItemType File -Path $Ready -Force | Out-Null
    }
}

function Start-Backend {
    Prepare-Env
    $Existing = Get-ServicePid
    if ($Existing) { Write-Ok "服务已在运行（PID $Existing）"; return }
    if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
    # 后台模式不弹浏览器，与 macOS launchd 行为一致
    $env:YT_NO_BROWSER = "1"
    Start-Process -FilePath $Python `
        -ArgumentList "`"$AppPy`"" `
        -WorkingDirectory $Dir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $LogOut `
        -RedirectStandardError $LogErr `
        -PassThru | Out-Null
    Start-Sleep -Seconds 2
    $SvcPid = Get-ServicePid
    if ($SvcPid) { Write-Ok "服务已启动（PID $SvcPid），日志：$LogDir" }
    else { Write-Host "[WARN] 进程可能启动失败，请执行 logs 查看错误" -ForegroundColor Yellow }
}

function Stop-Backend {
    $SvcPid = Get-ServicePid
    if ($SvcPid) {
        Stop-Process -Id $SvcPid -Force -ErrorAction SilentlyContinue
        Write-Ok "已停止服务（PID $SvcPid）"
    } else {
        Write-Info "服务未运行"
    }
}

function Install-Backend {
    Prepare-Env
    $WshShell = New-Object -ComObject WScript.Shell
    $Shortcut = $WshShell.CreateShortcut($ShortcutPath)
    $Shortcut.TargetPath = "powershell.exe"
    $Shortcut.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$ScriptPath`" start"
    $Shortcut.WorkingDirectory = $Dir
    $Shortcut.Description = "YouTube 全文整理后台服务"
    $Shortcut.Save()
    Write-Ok "已注册开机自启：$ShortcutPath"
    Start-Backend
}

function Uninstall-Backend {
    Stop-Backend
    if (Test-Path $ShortcutPath) {
        Remove-Item $ShortcutPath -Force
        Write-Ok "已取消开机自启"
    } else {
        Write-Info "未发现开机自启快捷方式"
    }
}

function Show-Status {
    $SvcPid = Get-ServicePid
    if ($SvcPid) {
        $Code = "无响应"
        try {
            $Resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/" -UseBasicParsing -TimeoutSec 5
            $Code = $Resp.StatusCode
        } catch { }
        Write-Ok "服务运行中（PID $SvcPid），HTTP $Code"
    } else {
        Write-Host "[--] 服务未运行" -ForegroundColor Yellow
    }
    if (Test-Path $ShortcutPath) { Write-Ok "已注册开机自启" }
    else { Write-Host "[--] 未注册开机自启" -ForegroundColor Yellow }
}

function Show-Logs {
    foreach ($File in @($LogOut, $LogErr)) {
        if (Test-Path $File) {
            Write-Info "===== $File (最后 40 行) ====="
            Get-Content $File -Tail 40
        } else {
            Write-Info "===== $File 不存在 ====="
        }
    }
}

switch ($Action.ToLower()) {
    "install" { Install-Backend }
    "start" { Start-Backend }
    "stop" { Stop-Backend }
    "restart" { Stop-Backend; Start-Backend }
    "status" { Show-Status }
    "logs" { Show-Logs }
    "uninstall" { Uninstall-Backend }
    default { Show-Usage }
}
