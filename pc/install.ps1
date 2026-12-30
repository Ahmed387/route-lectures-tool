# Route Lectures: sets up the hidden downloader on this PC (this Windows user only, no admin needed).
# It asks for 3 values from Apps Script > Project Settings > Script properties, keeps the two secret
# ones encrypted for this Windows user, and adds a hidden Task Scheduler task that runs every 15 minutes.
# Remove it any time:  Unregister-ScheduledTask -TaskName RouteLecturesSync -Confirm:$false

$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$AppDir = Join-Path $env:LOCALAPPDATA 'RouteLectures'
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
$Script = Join-Path $AppDir 'RouteLecturesSync.ps1'
Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/Ahmed387/route-lectures-tool/main/pc/RouteLecturesSync.ps1' -OutFile $Script

Write-Host ''
Write-Host 'Route Lectures - PC downloader setup' -ForegroundColor Cyan
Write-Host 'Copy each value from Apps Script > Project Settings > Script properties.'
$root = Read-Host 'Download folder (press Enter for D:\Course)'
if (-not $root) { $root = 'D:\Course' }
$url = (Read-Host 'WEBAPP_URL').Trim()
$pipe = Read-Host 'PIPELINE_SECRET' -AsSecureString
$tg = Read-Host 'TELEGRAM_BOT_TOKEN' -AsSecureString

@{ webapp_url = $url; root = $root } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $AppDir 'config.json') -Encoding UTF8
@{ pipeline = $pipe; telegram = $tg } | Export-Clixml -LiteralPath (Join-Path $AppDir 'secrets.xml')

# Check that the bot answers with these values (nothing is printed but OK or the error).
$b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($pipe)
try { $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($b) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
$r = Invoke-RestMethod -Method Post -Uri $url -ContentType 'application/json' -TimeoutSec 90 `
    -Body ([Text.Encoding]::UTF8.GetBytes((@{ action = 'token'; secret = $plain } | ConvertTo-Json -Compress)))
$plain = $null
if (-not $r.ok) { throw "The bot refused: $($r.error). Check WEBAPP_URL and PIPELINE_SECRET, then run this again." }
Write-Host 'Bot check: OK' -ForegroundColor Green

# Hidden: conhost --headless opens no window at all.
$ps = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arg = "--headless `"$ps`" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$Script`""
$action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32\conhost.exe') -Argument $arg
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15) `
    -RepetitionDuration (New-TimeSpan -Days 3650)
$settings = New-ScheduledTaskSettingsSet -Hidden -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 12)
Register-ScheduledTask -TaskName 'RouteLecturesSync' -Action $action -Trigger $trigger -Settings $settings `
    -Description 'Downloads Route lectures on Wi-Fi and reports on Telegram' -Force | Out-Null
Start-ScheduledTask -TaskName 'RouteLecturesSync'
Write-Host "Done. It runs hidden every 15 minutes on Wi-Fi and saves to $root. You can close this window." -ForegroundColor Green
