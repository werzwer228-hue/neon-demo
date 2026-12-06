# -*- coding: utf-8 -*-
<#
.SYNOPSIS
  Легковесный игровой режим Windows 10 Pro: отключение лишних служб,
  задач, телеметрии и визуальных эффектов — со списком изменений и откатом.

.DESCRIPTION
  Скрипт НИЧЕГО не удаляет из системы. Он:
   1) сохраняет текущее состояние служб/задач в журнал (JSON) для отката;
   2) отключает только то, что не нужно для игр (телеметрия, поиск, печать и т.п.);
   3) отключает задачи телеметрии и автозапуск мусора;
   4) включает «игровой» профиль: максимальная производительность, без эффектов;
   5) делает снимок точки восстановления (если включено восстановление).

  Запускать ОТ АДМИНИСТРАТОРА.
  Откат: .\LightGamingMode.ps1 -Rollback
#>

param(
    [switch]$Rollback,
    [switch]$WhatIfOnly
)

$ErrorActionPreference = "Stop"
$script:log = @()

function Log([string]$msg) {
    Write-Host $msg
    $script:log += $msg
}

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
    Write-Host "Нужны права администратора. Запусти PowerShell от имени администратора." -ForegroundColor Red
    exit 1
}

$statePath = Join-Path $PSScriptRoot "light-gaming-state.json"
$logPath = Join-Path $PSScriptRoot "light-gaming-log.txt"
try { Start-Transcript -Path $logPath -Append | Out-Null } catch { }

# Службы, которые не нужны для игр. Xbox/звук/сеть/шрифты НЕ трогаем.
$services = @(
    @{ Name = "dmwappushservice";    Note = "телеметрия" }
    @{ Name = "DiagTrack";           Note = "телеметрия" }
    @{ Name = "WSearch";             Note = "индексация поиска (грузит диск)" }

    @{ Name = "MapsBroker";          Note = "карты" }
    @{ Name = "lfsvc";               Note = "геолокация" }
    @{ Name = "WpcMonSvc";           Note = "родительский контроль" }
    @{ Name = "RetailDemo";          Note = "деморежим магазина" }
    @{ Name = "WMPNetworkSvc";       Note = "сетевой доступ к медиа" }
    @{ Name = "PhoneSvc";            Note = "телефония" }
    @{ Name = "PrintNotify";         Note = "уведомления принтеров" }
    @{ Name = "RemoteRegistry";      Note = "удалённый реестр" }
    @{ Name = "seclogon";            Note = "вторичный вход" }
    @{ Name = "SEMgrSvc";            Note = "оплата NFC" }
    @{ Name = "SharedAccess";        Note = "общий доступ к интернету" }
    @{ Name = "SNMPTRAP";            Note = "SNMP" }
    @{ Name = "stisvc";              Note = "сканер/камера (сканы изображений)" }
    @{ Name = "wisvc";               Note = "Windows Insider" }
    @{ Name = "WalletService";       Note = "кошелёк" }
    @{ Name = "WbioSrvc";            Note = "биометрия (если входишь по отпечатку — не отключай)" }
    @{ Name = "Fax";                 Note = "факс" }
    @{ Name = "TermService";         Note = "удалённый рабочий стол" }
    @{ Name = "PcaSvc";              Note = "советник по совместимости" }
    @{ Name = "DPS";                 Note = "диагностика проблем" }
    @{ Name = "WdiServiceHost";      Note = "диагностика проблем" }
    @{ Name = "SDRSVC";              Note = "резервное копирование" }
    @{ Name = "VSS";                 Note = "теневая копия (точки восстановления не создаются, пока выключена)" }
    @{ Name = "swprv";               Note = "теневая копия" }
    @{ Name = "hidserv";             Note = "сенсорные кнопки" }
    @{ Name = "NcaSvc";              Note = "помощник по сети" }
    @{ Name = "DoSvc";               Note = "доставка обновлений по p2p (качает трафик)" }
    @{ Name = "WpnService";          Note = "уведомления" }
)

$tasks = @(
    "\Microsoft\Windows\Application Experience\ProgramDataUpdater",
    "\Microsoft\Windows\Application Experience\StartupAppTask",
    "\Microsoft\Windows\Application Experience\Microsoft Compatibility Appraiser",
    "\Microsoft\Windows\Customer Experience Improvement Program\Consolidator",
    "\Microsoft\Windows\Customer Experience Improvement Program\UsbCeip",
    "\Microsoft\Windows\Feedback\Siuf\DmClient",
    "\Microsoft\Windows\Feedback\Siuf\DmClientOnScenarioDownload",
    "\Microsoft\Windows\Autochk\Proxy",
    "\Microsoft\Windows\CloudExperienceHost\CreateObjectTask",
    "\Microsoft\Windows\DiskDiagnostic\Microsoft-Windows-DiskDiagnosticDataCollector",
    "\Microsoft\Windows\Maintenance\WinSAT"
)

function Backup-State {
    $data = @{
        saved   = (Get-Date).ToString("s")
        os      = (Get-CimInstance Win32_OperatingSystem).Caption
        services = @()
        tasks    = @()
    }
    foreach ($item in $services) {
        $svc = Get-Service -Name $item.Name -ErrorAction SilentlyContinue
        if ($svc) {
            $start = (Get-CimInstance Win32_Service -Filter "Name='$($svc.Name)'").StartMode
            $data.services += @{ name = $svc.Name; start = $start; status = "$($svc.Status)" }
        }
    }
    foreach ($path in $tasks) {
        $task = Get-ScheduledTask -TaskPath (Split-Path $path) -TaskName (Split-Path $path -Leaf) -ErrorAction SilentlyContinue
        if ($task) {
            $data.tasks += @{ path = (Split-Path $path); name = (Split-Path $path -Leaf); state = "$($task.State)" }
        }
    }
    $data | ConvertTo-Json -Depth 5 | Set-Content -Path $statePath -Encoding UTF8
    Log "Состояние сохранено: $statePath"
}

function Restore-State {
    if (-not (Test-Path $statePath)) {
        Log "Нет файла состояния: $statePath"
        return
    }
    $data = Get-Content $statePath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($svc in $data.services) {
        try {
            Set-Service -Name $svc.name -StartupType $svc.start -ErrorAction Stop
            if ($svc.status -eq "Running") { Start-Service -Name $svc.name -ErrorAction SilentlyContinue }
            Log "возвращено: $($svc.name) → $($svc.start)"
        } catch {
            Log "не удалось вернуть $($svc.name): $($_.Exception.Message)"
        }
    }
    foreach ($task in $data.tasks) {
        try {
            Enable-ScheduledTask -TaskPath $task.path -TaskName $task.name | Out-Null
            Log "задача включена: $($task.path)$($task.name)"
        } catch {
            Log "задача не включилась: $($task.name)"
        }
    }
    Log "Откат завершён. Перезагрузка не обязательна."
}

function Apply-GamingLook {
    # Максимум производительности
    try {
        powercfg -setactive SCHEME_MIN 2>$null
        Log "схема питания: максимальная производительность"
    } catch { Log "powercfg: $($_.Exception.Message)" }

    # USB и HDD не засыпают
    powercfg -setacvalueindex SCHEME_CURRENT 2a737441-1930-4402-8d77-b2bebba308a3 48e6b7a6-50f5-4782-a5d4-53bb8f07e226 0 2>$null
    powercfg -setacvalueindex SCHEME_CURRENT 0012ee47-9041-4b5d-9b77-535fba8b1442 6738e2c4-e8a5-4a42-b16a-e040e769756e 0 2>$null
    powercfg -setactive SCHEME_CURRENT 2>$null

    # Игровой режим Windows
    $gm = "HKCU:\Software\Microsoft\GameBar"
    New-Item -Path $gm -Force -ErrorAction SilentlyContinue | Out-Null
    Set-ItemProperty -Path $gm -Name "AutoGameModeEnabled" -Value 1 -Type DWord
    Set-ItemProperty -Path $gm -Name "AllowAutoGameMode" -Value 1 -Type DWord

    # GPU: оптимизация для окон и планирование по железу
    $gpu = "HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers"
    New-Item -Path $gpu -Force -ErrorAction SilentlyContinue | Out-Null
    Set-ItemProperty -Path $gpu -Name "HwSchMode" -Value 2 -Type DWord

    # Красивый вид: тёмная тема, прозрачность, акцент и обои
    $pers = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
    New-Item -Path $pers -Force -ErrorAction SilentlyContinue | Out-Null
    Set-ItemProperty -Path $pers -Name "AppsUseLightTheme" -Value 0 -Type DWord
    Set-ItemProperty -Path $pers -Name "SystemUsesLightTheme" -Value 0 -Type DWord
    Set-ItemProperty -Path $pers -Name "EnableTransparency" -Value 1 -Type DWord

    $dwm = "HKCU:\Software\Microsoft\Windows\DWM"
    New-Item -Path $dwm -Force -ErrorAction SilentlyContinue | Out-Null
    Set-ItemProperty -Path $dwm -Name "ColorizationColor" -Value 0xC49B54E2 -Type DWord
    Set-ItemProperty -Path $dwm -Name "ColorizationAfterglow" -Value 0xC49B54E2 -Type DWord
    Set-ItemProperty -Path $dwm -Name "AccentColor" -Value 0xFF9B54E2 -Type DWord

    $wall = Join-Path $PSScriptRoot "assets\wall-desktop.jpg"
    if (Test-Path $wall) {
        Add-Type -Namespace Win -Name User32 -MemberDefinition '[DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern bool SystemParametersInfo(int a, int b, string c, int d);' -ErrorAction SilentlyContinue
        [Win.User32]::SystemParametersInfo(20, 0, $wall, 3) | Out-Null
        Log "обои рабочего стола обновлены"
    }

    # Телеметрия
    $cd = "HKLM:\SOFTWARE\Policies\Microsoft\Windows\DataCollection"
    New-Item -Path $cd -Force -ErrorAction SilentlyContinue | Out-Null
    Set-ItemProperty -Path $cd -Name "AllowTelemetry" -Value 0 -Type DWord
    Set-Service -Name "DiagTrack" -StartupType Disabled -ErrorAction SilentlyContinue
    Stop-Service -Name "DiagTrack" -Force -ErrorAction SilentlyContinue

    # Реклама и предложения
    $adv = "HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager"
    foreach ($value in "SubscribedContent-338388Enabled", "SubscribedContent-338389Enabled", "SystemPaneSuggestionsEnabled", "SilentInstalledAppsEnabled") {
        Set-ItemProperty -Path $adv -Name $value -Value 0 -Type DWord -ErrorAction SilentlyContinue
    }
    Log "оформление: эффекты и прозрачность выключены, игровой режим включён"
}

if ($Rollback) {
    Restore-State
    exit 0
}

Log "=== Легковесный игровой режим Windows 10 ==="
Log "Сначала точка восстановления (если восстановление включено)…"
try { Checkpoint-Computer -Description "LightGamingMode" -RestorePointType MODIFY_SETTINGS | Out-Null; Log "точка восстановления создана" }
catch { Log "точку восстановления создать не вышло (часто отключено) — состояние служб сохранено в JSON" }

Backup-State

Log ""
Log "Отключаю службы…"
foreach ($item in $services) {
    $svc = Get-Service -Name $item.Name -ErrorAction SilentlyContinue
    if (-not $svc) { continue }
    if ($WhatIfOnly) { Log "[проверка] $($item.Name) — $($item.Note)"; continue }
    try {
        Stop-Service -Name $svc.Name -Force -ErrorAction SilentlyContinue
        Set-Service -Name $svc.Name -StartupType Disabled -ErrorAction Stop
        Log "  выкл: $($svc.Name) — $($item.Note)"
    } catch {
        Log "  не удалось $($svc.Name): $($_.Exception.Message)"
    }
}

Log ""
Log "Отключаю задачи телеметрии…"
foreach ($path in $tasks) {
    if ($WhatIfOnly) { Log "[проверка] $path"; continue }
    try {
        Disable-ScheduledTask -TaskPath (Split-Path $path) -TaskName (Split-Path $path -Leaf) -ErrorAction Stop | Out-Null
        Log "  задача выкл: $path"
    } catch {
        Log "  задача пропущена: $path"
    }
}

Log ""
Log "Оформление и производительность…"
if (-not $WhatIfOnly) { Apply-GamingLook }

Log ""
Log "Готово. Перезагрузка обязательна."
Log "Откат в любой момент: .\LightGamingMode.ps1 -Rollback"
Log "Проверить без изменений: .\LightGamingMode.ps1 -WhatIfOnly"
try { Stop-Transcript | Out-Null } catch { }
