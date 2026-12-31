# Route lectures -> this PC. Runs hidden every 15 minutes (Task Scheduler, set up by install.ps1).
# Only on Wi-Fi: downloads the lectures listed in pc_manifest.json (his lecturer's, Mentors, English),
# with the brief beside each lecture and the "difference" PDF in its own folder there, then says on
# Telegram what it downloaded.
# Files already on the PC (same name and size, anywhere under the root folder) are never downloaded again.
# Windows PowerShell 5.1, nothing to install.

$ErrorActionPreference = 'Stop'
$AppDir = if ($env:RLT_PC_HOME) { $env:RLT_PC_HOME } else { Join-Path $env:LOCALAPPDATA 'RouteLectures' }
$LogFile = Join-Path $AppDir 'sync.log'
$DoneFile = Join-Path $AppDir 'done.json'

function Log([string]$m) {
    try {
        if ((Test-Path -LiteralPath $LogFile) -and (Get-Item -LiteralPath $LogFile).Length -gt 2MB) {
            Move-Item -LiteralPath $LogFile -Destination "$LogFile.old" -Force
        }
        Add-Content -LiteralPath $LogFile -Value ("{0:yyyy-MM-dd HH:mm:ss} {1}" -f (Get-Date), $m) -Encoding UTF8
    } catch { }
}

# One run at a time.
$mutex = New-Object System.Threading.Mutex($false, 'Local\RouteLecturesSync')
if (-not $mutex.WaitOne(0)) { exit 0 }

[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$Cfg = Get-Content -LiteralPath (Join-Path $AppDir 'config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$Root = [string]$Cfg.root
$Api = if ($Cfg.drive_api) { [string]$Cfg.drive_api } else { 'https://www.googleapis.com/drive/v3/files' }
$TgApi = if ($Cfg.telegram_api) { [string]$Cfg.telegram_api } else { 'https://api.telegram.org' }
if ($Cfg.test_secrets) { $Sec = $Cfg.test_secrets }   # automated tests only
else { $Sec = Import-Clixml -LiteralPath (Join-Path $AppDir 'secrets.xml') }   # only this Windows user can read it

function Plain($s) {
    if ($s -is [string]) { return $s }
    $p = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
    try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($p) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($p) }
}

# ------------------------------------------------------------------ Wi-Fi only
function Test-OnWifi {
    if ($Cfg.test_wifi) { return [bool]$Cfg.test_wifi.on }   # automated tests only
    foreach ($p in @(Get-NetConnectionProfile -ErrorAction SilentlyContinue)) {
        if ($p.IPv4Connectivity -ne 'Internet' -and $p.IPv6Connectivity -ne 'Internet') { continue }
        $a = Get-NetAdapter -InterfaceIndex $p.InterfaceIndex -ErrorAction SilentlyContinue
        if ($a -and (($a.NdisPhysicalMedium -eq 9) -or ([string]$a.PhysicalMediaType -match '802\.11'))) { return $true }
    }
    return $false
}

# ------------------------------------------------------------------ Google token from the bot
$script:Tok = $null
$script:TokAt = [datetime]::MinValue
function Get-Token([switch]$Fresh) {
    if ($Fresh -or -not $script:Tok -or ((Get-Date) - $script:TokAt).TotalMinutes -gt 40) {
        $body = @{ action = 'token'; secret = (Plain $Sec.pipeline) } | ConvertTo-Json -Compress
        $r = Invoke-RestMethod -Method Post -Uri $Cfg.webapp_url -Body ([Text.Encoding]::UTF8.GetBytes($body)) `
            -ContentType 'application/json' -TimeoutSec 90
        if (-not $r.ok) { throw "bot refused the token: $($r.error)" }
        $script:Tok = $r.token
        $script:TokAt = Get-Date
    }
    return $script:Tok
}

function Get-Json([string]$url) {
    for ($i = 0; $i -lt 3; $i++) {
        try {
            $w = Invoke-WebRequest -UseBasicParsing -Uri $url -Headers @{ Authorization = "Bearer $(Get-Token)" } -TimeoutSec 90
            return ([Text.Encoding]::UTF8.GetString($w.RawContentStream.ToArray()) | ConvertFrom-Json)
        } catch {
            $code = 0
            try { $code = [int]$_.Exception.Response.StatusCode } catch { }
            if ($code -eq 401) { Get-Token -Fresh | Out-Null; continue }
            if ($code -eq 404) { return $null }
            if ($i -eq 2) { throw }
            Start-Sleep -Seconds 10
        }
    }
}

function Q([string]$s) { [uri]::EscapeDataString($s) }

function Find-InFolder([string]$folder, [string]$name) {
    $r = Get-Json "$Api`?q=$(Q "'$folder' in parents and name='$name' and trashed=false")&fields=files(id)"
    if ($r -and $r.files.Count) { return $r.files[0].id }
    return $null
}

# ------------------------------------------------------------------ download with resume
function Save-DriveFile([string]$id, [string]$dest, [long]$size, [bool]$google) {
    $part = "$dest.part"
    if (($size -le 0 -or $google) -and (Test-Path -LiteralPath $part)) { Remove-Item -LiteralPath $part -Force }
    $url = if ($google) { "$Api/$id/export?mimeType=application%2Fpdf" } else { "$Api/$id`?alt=media&supportsAllDrives=true" }
    for ($try = 0; $try -lt 8; $try++) {
        if (-not (Test-OnWifi)) { throw 'wifi-lost' }
        $have = 0
        if ((-not $google) -and (Test-Path -LiteralPath $part)) { $have = (Get-Item -LiteralPath $part).Length }
        if ($size -gt 0 -and $have -eq $size) { break }
        $req = [Net.HttpWebRequest]::Create($url)
        $req.Headers.Add('Authorization', "Bearer $(Get-Token)")
        $req.Timeout = 90000
        $req.ReadWriteTimeout = 180000
        if ($have -gt 0) { $req.AddRange([long]$have) }
        try { $resp = $req.GetResponse() } catch [Net.WebException] {
            $code = 0
            try { $code = [int]$_.Exception.Response.StatusCode } catch { }
            if ($code -eq 401) { Get-Token -Fresh | Out-Null; continue }
            if ($code -eq 404 -or $code -eq 403) { throw "drive-$code" }
            Start-Sleep -Seconds 15
            continue
        }
        $append = ($resp.StatusCode -eq [Net.HttpStatusCode]::PartialContent)
        $mode = if ($append) { [IO.FileMode]::Append } else { [IO.FileMode]::Create }
        $in = $resp.GetResponseStream()
        $out = New-Object IO.FileStream($part, $mode, [IO.FileAccess]::Write)
        $lost = $false
        try {
            $buf = New-Object byte[] 1048576
            $count = 0
            while (($n = $in.Read($buf, 0, $buf.Length)) -gt 0) {
                $out.Write($buf, 0, $n)
                $count++
                if ($count % 128 -eq 0 -and -not (Test-OnWifi)) { $lost = $true; break }
            }
        } catch {
            Start-Sleep -Seconds 5
        } finally {
            $out.Close(); $in.Close(); $resp.Close()
        }
        if ($lost) { throw 'wifi-lost' }
        $now = (Get-Item -LiteralPath $part).Length
        if ($size -le 0 -or $now -ge $size) { break }
    }
    if ($size -gt 0 -and (Get-Item -LiteralPath $part).Length -ne $size) { throw 'incomplete' }
    Move-Item -LiteralPath $part -Destination $dest -Force
}

# ------------------------------------------------------------------ folders: mirror the Drive names
function Norm([string]$s) { (($s -replace '[_\s]+', ' ').Trim()).ToLowerInvariant() }
function Safe([string]$s) {
    $s = (($s -replace '[\\/:*?"<>|\x00-\x1f]', ' ') -replace '\s+', ' ').Trim().TrimEnd('.')
    if (-not $s) { 'lecture' } else { $s }
}
function Resolve-LessonDir($segs) {
    $dir = $Root
    $segs = @($segs)
    for ($i = 0; $i -lt $segs.Count; $i++) {
        $want = Safe $segs[$i]
        $hit = $null
        if (Test-Path -LiteralPath $dir) {
            $hit = Get-ChildItem -LiteralPath $dir -Directory -ErrorAction SilentlyContinue |
                Where-Object { (Norm $_.Name) -eq (Norm $want) } | Select-Object -First 1
        }
        if (-not $hit -and $segs.Count -eq 1) {
            # A lecture straight in his lecturer's folder goes in the subject folder its name points to
            # ("Excel Lookups" -> his existing "excel"), else in a new folder with the lecture's name.
            $words = ' ' + (Norm $want) + ' '
            $subj = Get-ChildItem -LiteralPath $Root -Directory -ErrorAction SilentlyContinue |
                Where-Object { $n = Norm $_.Name; $n.Length -ge 2 -and $words.Contains(" $n ") } |
                Sort-Object { $_.Name.Length } -Descending | Select-Object -First 1
            if ($subj) { $dir = $subj.FullName }
        }
        $dir = if ($hit) { $hit.FullName } else { Join-Path $dir $want }
    }
    return $dir
}

# ------------------------------------------------------------------ Telegram
function Send-Text([string]$text) {
    $body = @{ chat_id = $script:Chat; text = $text; parse_mode = 'HTML'; disable_web_page_preview = $true } | ConvertTo-Json -Compress
    Invoke-RestMethod -Method Post -Uri "$TgApi/bot$(Plain $Sec.telegram)/sendMessage" `
        -Body ([Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 60 | Out-Null
}
function Send-Pdf([string]$path) {
    $enc = [Text.Encoding]::UTF8
    $b = [Guid]::NewGuid().ToString('N')
    $ms = New-Object IO.MemoryStream
    $head = "--$b`r`nContent-Disposition: form-data; name=`"chat_id`"`r`n`r`n$($script:Chat)`r`n" +
        "--$b`r`nContent-Disposition: form-data; name=`"document`"; filename=`"$([IO.Path]::GetFileName($path))`"`r`n" +
        "Content-Type: application/pdf`r`n`r`n"
    $x = $enc.GetBytes($head); $ms.Write($x, 0, $x.Length)
    $x = [IO.File]::ReadAllBytes($path); $ms.Write($x, 0, $x.Length)
    $x = $enc.GetBytes("`r`n--$b--`r`n"); $ms.Write($x, 0, $x.Length)
    Invoke-RestMethod -Method Post -Uri "$TgApi/bot$(Plain $Sec.telegram)/sendDocument" `
        -ContentType "multipart/form-data; boundary=$b" -Body $ms.ToArray() -TimeoutSec 300 | Out-Null
}
function Enc([string]$s) { [Net.WebUtility]::HtmlEncode($s) }

# ------------------------------------------------------------------ what is already done
function To-Hash($o) {
    $h = @{}
    if ($o) { foreach ($p in $o.PSObject.Properties) { $h[$p.Name] = $p.Value } }
    return $h
}
# Another program (antivirus, backup...) may hold the file for a moment: try again instead of stopping.
function Retry-File([scriptblock]$do) {
    for ($i = 1; ; $i++) {
        try { return (& $do) } catch { if ($i -ge 20) { throw } ; Start-Sleep -Milliseconds 500 }
    }
}
$Done = @{}
$script:Saved = ''
function Save-Done {
    $json = $Done | ConvertTo-Json -Depth 6
    if ($json -eq $script:Saved) { return }
    $tmp = "$DoneFile.tmp"
    Retry-File { [IO.File]::WriteAllText($tmp, $json, (New-Object Text.UTF8Encoding($true))) }
    Retry-File { Move-Item -LiteralPath $tmp -Destination $DoneFile -Force -ErrorAction Stop }
    $script:Saved = $json
}

# ------------------------------------------------------------------ main
try {
    if (-not (Test-OnWifi)) { exit 0 }
    if (Test-Path -LiteralPath $DoneFile) {
        $raw = (Retry-File { [IO.File]::ReadAllText($DoneFile) }) | ConvertFrom-Json
        foreach ($p in $raw.PSObject.Properties) { $Done[$p.Name] = To-Hash $p.Value }
    }
    $results = Get-Json "$Api`?q=$(Q "name='Route_Lectures_Results' and mimeType='application/vnd.google-apps.folder' and trashed=false and 'me' in owners")&fields=files(id)&orderBy=createdTime%20desc"
    if (-not $results -or -not $results.files.Count) { Log 'results folder not found'; exit 0 }
    $resId = $results.files[0].id
    $manId = Find-InFolder $resId 'pc_manifest.json'
    if (-not $manId) { Log 'no manifest yet'; exit 0 }
    $man = Get-Json "$Api/$manId`?alt=media"
    $script:Chat = $man.chat_id
    New-Item -ItemType Directory -Force -Path $Root | Out-Null

    # Everything already under the root folder, by name + size, so nothing is downloaded twice.
    $have = @{}
    Get-ChildItem -LiteralPath $Root -Recurse -File -ErrorAction SilentlyContinue | ForEach-Object {
        $k = $_.Name.ToLowerInvariant() + '|' + $_.Length
        if (-not $have.ContainsKey($k)) { $have[$k] = $_.FullName }
        $n = 'name|' + $_.Name.ToLowerInvariant()
        if (-not $have.ContainsKey($n)) { $have[$n] = $_.FullName }
    }

    $items = @($man.items.PSObject.Properties | ForEach-Object { $_.Value } | Where-Object { $_.ready -and -not $_.gone } |
        Sort-Object { [string]$_.date })
    foreach ($it in $items) {
        if (-not (Test-OnWifi)) { break }
        try {
        $st = $Done[$it.id]
        if (-not $st) { $st = @{} ; $Done[$it.id] = $st }
        $new = New-Object System.Collections.ArrayList
        $dir = [string]$st.dir
        if ($st.files -and $dir -and -not (Test-Path -LiteralPath $dir)) {
            # He moved the lecture's folder (follow it) or deleted it (leave it deleted).
            $moved = @($it.files) | ForEach-Object { $have[(Safe $_.name).ToLowerInvariant() + '|' + $_.size] } |
                Where-Object { $_ } | Select-Object -First 1
            if (-not $moved) { continue }
            $dir = Split-Path -Parent $moved
            $st.dir = $dir
        }

        # 1. The lecture files (skip what he already has, wherever it is under the root folder).
        if (-not $st.files) {
            $plan = @()
            foreach ($f in @($it.files)) {
                $m = Get-Json "$Api/$($f.id)`?fields=name,size,mimeType&supportsAllDrives=true"
                if (-not $m) { continue }
                $google = ([string]$m.mimeType) -like 'application/vnd.google-apps*'
                $name = Safe $m.name
                if ($google -and -not $name.ToLowerInvariant().EndsWith('.pdf')) { $name += '.pdf' }
                $size = if ($m.size) { [long]$m.size } else { 0 }
                $key = if ($size -gt 0) { $name.ToLowerInvariant() + '|' + $size } else { 'name|' + $name.ToLowerInvariant() }
                $plan += [pscustomobject]@{ id = $f.id; name = $name; size = $size; google = $google; found = $have[$key] }
            }
            if (-not $dir) {
                $first = $plan | Where-Object { $_.found } | Select-Object -First 1
                $dir = if ($first) { Split-Path -Parent $first.found } else { Resolve-LessonDir $it.path }
            }
            New-Item -ItemType Directory -Force -Path $dir | Out-Null
            foreach ($p in $plan) {
                $target = Join-Path $dir $p.name
                if ($p.found -or ((Test-Path -LiteralPath $target) -and ($p.size -le 0 -or (Get-Item -LiteralPath $target).Length -eq $p.size))) { continue }
                Log "downloading a file of lecture $($it.id)"
                Save-DriveFile $p.id $target $p.size $p.google
                [void]$new.Add($p.name)
            }
            $st.dir = $dir
            $st.files = $true
            $st.files_at = (Get-Date).ToString('o')
            Save-Done
        }

        # 2. The brief beside the lecture, the difference PDF in a folder of its own (again when they're remade).
        $diffDir = Join-Path $dir 'الفرق'
        if ($it.analyze) { New-Item -ItemType Directory -Force -Path $diffDir | Out-Null }   # there before the PDF is ready
        $ver = [int]$it.extras_version
        $gotExtras = New-Object System.Collections.ArrayList
        if (@($it.extras).Count -and $ver -gt [int]$st.extras_version) {
            foreach ($x in @($it.extras)) {
                if ($x.kind -eq 'diff') { New-Item -ItemType Directory -Force -Path $diffDir | Out-Null }
                $target = Join-Path $(if ($x.kind -eq 'diff') { $diffDir } else { $dir }) (Safe $x.name)
                Save-DriveFile $x.id $target 0 $false
                [void]$gotExtras.Add($target)
            }
            $st.extras_version = $ver
            Save-Done
        }

        # 3. Tell him exactly what landed where.
        $pending = @(@($st.pending) + @($new) | Where-Object { $_ })
        $st.pending = $pending
        $waiting = $it.analyze -and -not @($it.extras).Count
        $send = $false
        if ($waiting) {
            # Wait up to 6 hours so the lecture, its brief and the difference come in one message.
            $send = $pending.Count -and -not $st.told_wait -and ((Get-Date) - [datetime]$st.files_at).TotalHours -ge 6
        } else {
            $send = $pending.Count -or $gotExtras.Count
        }
        if ($send) {
            $lines = @("✅ <b>تم تحميل:</b> $(Enc $it.title)", "📁 $(Enc $dir)")
            foreach ($n in ($pending | Select-Object -First 12)) { $lines += "• $(Enc $n)" }
            if ($pending.Count -gt 12) { $lines += "• و$($pending.Count - 12) ملفات تانية" }
            foreach ($g in $gotExtras) { $lines += "• $(Enc (Split-Path -Leaf $g))" }
            if ($gotExtras.Count -and $it.note) { $lines += ''; $lines += [string]$it.note }
            if ($waiting) { $lines += ''; $lines += 'البريف وملف الفرق لسه بيتجهزوا، وهنزّلهم جنبها أول ما يخلصوا.'; $st.told_wait = $true }
            Send-Text ($lines -join "`n")
            # The newest-lecture run already sent these PDFs on Telegram; don't send them twice.
            if ($gotExtras.Count -and [int]$it.telegram_sent_version -ne $ver) { foreach ($g in $gotExtras) { Send-Pdf $g } }
            $st.pending = @()
        }
        Save-Done
        } catch {
            # One lecture's problem doesn't hold up the others; it's tried again next time.
            if ($_.Exception.Message -eq 'wifi-lost') { throw }
            Log ("lecture $($it.id) failed: " + ($_.Exception.Message -replace '(bot)[0-9]+:[A-Za-z0-9_-]+', '$1***'))
        }
    }
} catch {
    Log ("stopped: " + ($_.Exception.Message -replace '(bot)[0-9]+:[A-Za-z0-9_-]+', '$1***'))
} finally {
    $mutex.ReleaseMutex()
}
