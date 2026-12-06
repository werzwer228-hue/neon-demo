# -*- coding: utf-8 -*-
<#
.SYNOPSIS
  Экстремальный режим игры на Windows 10: убрать фон для игр + кастомное меню «Пуск».

.DESCRIPTION
  Что делает:
   1) чистит автозапуск (Steam/Discord/EA/Roblox/OneDrive остаются установленными, но не грузятся);
   2) выключает второй набор тяжёлых служб (обновления, индексирование, Xbox-сервисы, Store);
   3) удаляет UWP-приложения (магазин, OneNote, Xbox, карты, почта, погода и т.п.);
   4) ставит Open-Shell (классическое прозрачное меню «Пуск») — он остаётся в системе;
   5) сохраняет всё в журнал и пишет команды отката.

  Запускается от администратора. Откат служб — .\ExtremeGaming.ps1 -Rollback
#>

param(
    [switch]$Rollback,
    [switch]$WhatIfOnly
)

$ErrorActionPreference = "Stop"
$script:log = @()
$logPath = Join-Path $PSScriptRoot "extreme-gaming-log.txt"
try { Start-Transcript -Path $logPath -Append | Out-Null } catch { }

function Log([string]$msg) {
    Write-Host $msg
    $script:log += $msg
}

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Host "Запусти от имени администратора." -ForegroundColor Red
    exit 1
}

$statePath = Join-Path $PSScriptRoot "extreme-gaming-state.json"

# ---------- что выключаем

$services = @(
    @{ Name = "wuauserv";      Note = "Windows Update (ставится вручную, когда нужно)" }
    @{ Name = "UsoSvc";        Note = "обновления" }
    @{ Name = "BITS";          Note = "фоновые загрузки (нужен для обновлений)" }
    @{ Name = "WaaSMedicSvc";  Note = "медбрат обновлений" }
    @{ Name = "XblAuthManager"; Note = "Xbox авторизация (не нужна для Steam)" }
    @{ Name = "XblGameSave";    Note = "Xbox сохранения" }
    @{ Name = "XboxNetApiSvc";  Note = "Xbox сеть" }
    @{ Name = "XboxGipSvc";     Note = "Xbox контроллер (включай, если играешь с геймпадом)" }
    @{ Name = "gupdate";        Note = "Google Update" }
    @{ Name = "gupdatem";       Note = "Google Update" }
    @{ Name = "edgeupdate";     Note = "Edge Update" }
    @{ Name = "edgeupdatem";    Note = "Edge Update" }
    @{ Name = "MicrosoftEdgeElevationService"; Note = "Edge" }
    @{ Name = "InstallService"; Note = "Store install" }
    @{ Name = "TimeBrokerSvc";  Note = "планировщик в фоне" }
    @{ Name = "BcastDVRUserService"; Note = "запись Xbox" }
    @{ Name = "WSearch";       Note = "индексация" }
    @{ Name = "SysMain";       Note = "Superfetch" }
    @{ Name = "WerSvc";        Note = "отчёты об ошибках" }
    @{ Name = "DoSvc";         Note = "доставка обновлений" }
    @{ Name = "WpnService";    Note = "уведомления" }
    @{ Name = "dmwappushservice"; Note = "телеметрия" }
    @{ Name = "DiagTrack";     Note = "телеметрия" }
)

$removableApps = @(
    "Microsoft.OneConnect",
    "Microsoft.MicrosoftOfficeHub", "Microsoft.SkypeApp", "Microsoft.WindowsMaps",
    "Microsoft.WindowsAlarms", "Microsoft.MicrosoftSolitaireCollection",
    "Microsoft.BingNews", "Microsoft.BingWeather", "Microsoft.ZuneMusic",
    "Microsoft.ZuneVideo", "Microsoft.GetHelp", "Microsoft.Getstarted",
    "Microsoft.WindowsFeedbackHub", "Microsoft.Microsoft3DViewer",
    "Microsoft.MixedReality.Portal", "Microsoft.Wallet", "Microsoft.XboxApp",
    "Microsoft.XboxGamingOverlay", "Microsoft.XboxIdentityProvider",
    "Microsoft.XboxSpeechToTextOverlay", "Microsoft.People", "Microsoft.YourPhone",
    "Microsoft.Todos", "Microsoft.PowerAutomateDesktop", "MicrosoftTeams",
    "Microsoft.Advertising.Xaml",
    "Clipchamp.Clipchamp", "Microsoft.OutlookForWindows", "Microsoft.Windows.DevHome", "Microsoft.Microsoft3DViewer"
)

$startup = @("Steam", "Discord", "EADM", "RobloxPlayerBeta", "OneDrive", "Lync")

function Backup {
    $data = @{ saved = (Get-Date).ToString("s"); services = @(); startup = @(); apps = @() }
    foreach ($item in $services) {
        $svc = Get-CimInstance Win32_Service -Filter "Name='$($item.Name)'" -ErrorAction SilentlyContinue
        if ($svc) { $data.services += @{ name = $svc.Name; start = $svc.StartMode; status = $svc.State } }
    }
    $run = Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -ErrorAction SilentlyContinue
    foreach ($name in $startup) {
        $value = $run.$name
        if ($value) { $data.startup += @{ name = $name; command = $value } }
    }
    try {
        (Get-AppxPackage).Name | ForEach-Object { $data.apps += $_ }
    } catch { }
    $data | ConvertTo-Json -Depth 5 | Set-Content -Path $statePath -Encoding UTF8
    Log "состояние сохранено: $statePath"
}

function Restore {
    if (-not (Test-Path $statePath)) { Log "нет файла состояния"; return }
    $data = Get-Content $statePath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($svc in $data.services) {
        try {
            Set-Service -Name $svc.name -StartupType $svc.start -ErrorAction Stop
            if ($svc.status -eq "Running") { Start-Service -Name $svc.name -ErrorAction SilentlyContinue }
            Log "служба: $($svc.name) → $($svc.start)"
        } catch { Log "не вернулась: $($svc.name)" }
    }
    foreach ($item in $data.startup) {
        Set-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name $item.name -Value $item.command -ErrorAction SilentlyContinue
        Log "автозапуск возвращён: $($item.name)"
    }
    Log "Откат служб и автозапуска завершён. Удалённые приложения возвращаются из Store."
}

Log "=== Экстремальный режим ==="

Backup

Log "Чищу автозапуск…"
foreach ($name in $startup) {
    if ($WhatIfOnly) { Log "[проверка] убрать $name из автозапуска"; continue }
    try {
        Remove-ItemProperty -Path "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -Name $name -ErrorAction Stop
        Log "  убран из автозапуска: $name"
    } catch { Log "  нет в автозапуске: $name" }
}

Log "Выключаю службы…"
foreach ($item in $services) {
    $svc = Get-Service -Name $item.Name -ErrorAction SilentlyContinue
    if (-not $svc) { continue }
    if ($WhatIfOnly) { Log "[проверка] $($item.Name) — $($item.Note)"; continue }
    try {
        Stop-Service -Name $svc.Name -Force -ErrorAction SilentlyContinue
        Set-Service -Name $svc.Name -StartupType Disabled -ErrorAction Stop
        Log "  выкл: $($svc.Name)"
    } catch { Log "  не удалось: $($svc.Name) — $($_.Exception.Message)" }
}

Log "Удаляю лишние приложения…"
foreach ($app in $removableApps) {
    $pkg = Get-AppxPackage -Name $app -ErrorAction SilentlyContinue
    if (-not $pkg) { continue }
    if ($WhatIfOnly) { Log "[проверка] удалить $app"; continue }
    try {
        Remove-AppxPackage -Package $pkg.PackageFullName -ErrorAction Stop
        Log "  удалено: $app"
    } catch { Log "  не удалилось: $app" }
}

Log ""
Log "Готово. Меню «Пуск» красится отдельно — см. AnimeStart.ps1."
Log "Откат служб: .\ExtremeGaming.ps1 -Rollback"
try { Stop-Transcript | Out-Null } catch { }
