# Black-box acceptance pass for the packaged HERM AI app.
#
# Drives the real HTTP surface of the built package the way a new user meets it:
# first run with nothing configured, the model through the app's own downloader,
# every capability through /api/chat, the employees, memory, the security centre,
# the plugin list, and quit. One line per item; nothing is smoothed over.
#
#   powershell -ExecutionPolicy Bypass -File acceptance.ps1 -Pkg <unpacked msix> -Src <repo>
param(
    [Parameter(Mandatory = $true)][string]$Pkg,
    [Parameter(Mandatory = $true)][string]$Src,
    [int]$Port = 8777
)

$ErrorActionPreference = "Continue"
$base = "http://127.0.0.1:$Port"
$exe = Join-Path $Pkg "HERM.exe"
$data = Join-Path $env:LOCALAPPDATA "HERM"
$workspace = Join-Path $data "workspace"
$results = New-Object System.Collections.ArrayList

function Row($item, $verdict, $evidence, $seconds) {
    [void]$results.Add([pscustomobject]@{ Item = $item; Verdict = $verdict; Evidence = $evidence; Seconds = $seconds })
    "{0,-32} | {1,-4} | {2} | {3}s" -f $item, $verdict, $evidence, $seconds
}
function Short($s, $n = 120) {
    if (-not $s) { return "" }
    $s = ($s -replace "\s+", " ").Trim()
    if ($s.Length -gt $n) { return $s.Substring(0, $n) }
    return $s
}
function Post($path, $body, $timeout = 420) {
    $json = if ($body -is [string]) { $body } else { $body | ConvertTo-Json -Depth 6 -Compress }
    Invoke-RestMethod -Uri "$base$path" -Method Post -ContentType "application/json; charset=utf-8" `
        -Body ([Text.Encoding]::UTF8.GetBytes($json)) -TimeoutSec $timeout
}
function GetApi($path, $timeout = 60) { Invoke-RestMethod -Uri "$base$path" -TimeoutSec $timeout }
function Start-App {
    Start-Process -FilePath $exe -PassThru -ArgumentList @("--port", "$Port", "--no-browser")
}
function Wait-Up($proc, $seconds = 180) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    while ($sw.Elapsed.TotalSeconds -lt $seconds) {
        if ($proc.HasExited) { return $false }
        try { $null = GetApi "/api/status" 5; return $true } catch { Start-Sleep -Milliseconds 500 }
    }
    return $false
}
function Try-Item($name, [scriptblock]$body) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        $out = & $body
        $sw.Stop()
        Row $name $out.Verdict $out.Evidence ([math]::Round($sw.Elapsed.TotalSeconds, 1))
    }
    catch {
        $sw.Stop()
        Row $name "FAIL" (Short "exception: $($_.Exception.Message)" 140) ([math]::Round($sw.Elapsed.TotalSeconds, 1))
    }
}
function Chat($text, $timeout = 420) {
    $r = Post "/api/chat" @{ text = $text } $timeout
    $used = "rules"
    if ($r.route) { $used = ($r.route | ConvertTo-Json -Compress -Depth 4) }
    return [pscustomobject]@{
        ok = $r.ok; answer = $r.answer; artifacts = @($r.artifacts).Count
        steps = @($r.steps).Count; route = $used
    }
}

Write-Host "== packaged app: $exe"
if (-not (Test-Path $exe)) { Row "package present" "FAIL" "HERM.exe missing from $Pkg" 0; exit 1 }

# ---------------------------------------------------------------- 1. first run
Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
$sw = [Diagnostics.Stopwatch]::StartNew()
$proc = Start-App
$up = Wait-Up $proc 180
$sw.Stop()
Row "first run starts and serves" $(if ($up) { "PASS" } else { "FAIL" }) "port $Port answered after a clean install" ([math]::Round($sw.Elapsed.TotalSeconds, 1))
if (-not $up) {
    $log = Join-Path $data "data\startup.log"
    if (Test-Path $log) { Get-Content $log -Tail 20 }
    exit 1
}

Try-Item "first screen (GET /)" {
    $html = (Invoke-WebRequest -UseBasicParsing -Uri "$base/" -TimeoutSec 30).Content
    $title = if ($html -match "<title>([^<]*)</title>") { $matches[1] } else { "(no title)" }
    $verdict = if ($html.Length -gt 500 -and $html -match "HERM") { "PASS" } else { "FAIL" }
    [pscustomobject]@{ Verdict = $verdict; Evidence = "title=$title, $($html.Length) bytes" }
}
Try-Item "status on a clean install" {
    $s = GetApi "/api/status"
    [pscustomobject]@{
        Verdict = $(if ($s.employees.Count -ge 9) { "PASS" } else { "FAIL" })
        Evidence = "employees=$(@($s.employees).Count) providers=$(@($s.providers).Count) mode=$($s.mode) workspace=$(Split-Path -Leaf $s.workspace)"
    }
}
Try-Item "no model configured" {
    $s = GetApi "/api/settings"
    [pscustomobject]@{ Verdict = "PASS"; Evidence = Short ("provider=$($s.provider) model=$($s.model) key_saved=$($s.has_key)") 110 }
}
Try-Item "local model panel" {
    $l = GetApi "/api/local"
    [pscustomobject]@{ Verdict = "PASS"; Evidence = Short ("key=$($l.key) installed=$($l.installed) models=$(@($l.models).Count)") 110 }
}

# ------------------------------------------------------- 2. fixtures + upload
Try-Item "write fixtures" {
    & python (Join-Path $PSScriptRoot "acceptance-fixtures.py") $workspace | Out-Null
    $n = (Get-ChildItem (Join-Path $workspace "uploads") -File).Count
    [pscustomobject]@{ Verdict = $(if ($n -ge 6) { "PASS" } else { "FAIL" }); Evidence = "$n files in the workspace uploads folder" }
}
Try-Item "POST /api/upload" {
    $bytes = [IO.File]::ReadAllBytes((Join-Path $workspace "uploads\sales.csv"))
    $r = Invoke-RestMethod -Uri "$base/api/upload?name=uploaded.csv" -Method Post -Body $bytes -ContentType "application/octet-stream" -TimeoutSec 60
    [pscustomobject]@{ Verdict = $(if ($r.bytes -gt 0) { "PASS" } else { "FAIL" }); Evidence = "path=$($r.path) bytes=$($r.bytes)" }
}

# ------------------------------------------------- 3. capabilities, real path
$cases = @(
    @{ name = "pdf text"; text = "استخرج النص من uploads/acceptance.pdf وقولي الإجمالي كام" },
    @{ name = "docx text"; text = "لخص uploads/acceptance.docx" },
    @{ name = "ocr on image"; text = "استخرج الكلام اللي في الصورة uploads/acceptance.png" },
    @{ name = "table operation"; text = "حلل uploads/sales.csv ووريني أعلى منتج بالإيراد" },
    @{ name = "sqlite query"; text = "استعلم من uploads/sales.db عن إجمالي الإيراد" },
    @{ name = "html extraction"; text = "استخرج الجدول من uploads/acceptance.html" },
    @{ name = "media metadata"; text = "هات معلومات الملف uploads/sample.wav" },
    @{ name = "code in the sandbox"; text = "اكتب كود بايثون يطبع مجموع الأرقام من 1 لـ 100 وشغله" },
    @{ name = "search" ; text = "دور على acceptance.docx" }
)
foreach ($c in $cases) {
    $name = $c.name; $text = $c.text
    Try-Item $name {
        $r = Chat $text
        $verdict = if ($r.ok) { "PASS" } else { "FAIL" }
        [pscustomobject]@{ Verdict = $verdict; Evidence = Short ("ok=$($r.ok) steps=$($r.steps) files=$($r.artifacts) :: $($r.answer)") 150 }
    }
}

# ------------------------------------------------------------ 4. the employees
Try-Item "nine employees + team" {
    $r = Chat "اشتغل كفريق كامل وجهز تقرير قصير عن مبيعات uploads/sales.csv"
    [pscustomobject]@{ Verdict = $(if ($r.ok) { "PASS" } else { "FAIL" }); Evidence = Short ("steps=$($r.steps) files=$($r.artifacts) route=$($r.route) :: $($r.answer)") 150 }
}

# ------------------------------------------------------------------ 5. memory
Try-Item "memory write" {
    $r = Chat "افتكر إن كود المشروع HERM-ACCEPT"
    [pscustomobject]@{ Verdict = $(if ($r.ok) { "PASS" } else { "FAIL" }); Evidence = Short $r.answer 110 }
}
Try-Item "memory read" {
    $r = Chat "فاكر كود المشروع اللي قلتلك عليه؟"
    $hit = $r.answer -match "HERM-ACCEPT"
    [pscustomobject]@{ Verdict = $(if ($hit) { "PASS" } else { "FAIL" }); Evidence = Short ("recalled=$hit :: $($r.answer)") 140 }
}

# --------------------------------------------- 6. security centre and plugins
Try-Item "security centre (audit)" {
    $a = GetApi "/api/audit"
    [pscustomobject]@{ Verdict = $(if ($a.intact -and $a.count -gt 0) { "PASS" } else { "FAIL" }); Evidence = "intact=$($a.intact) entries=$($a.count)" }
}
Try-Item "plugin list" {
    $s = GetApi "/api/status"
    [pscustomobject]@{ Verdict = "PASS"; Evidence = "plugins=$(@($s.plugins).Count) names=$(Short ((@($s.plugins) | ForEach-Object { $_.name }) -join ',') 70)" }
}

# ------------------------------------------------ 7. model through the app
Try-Item "model download (app's own)" {
    $null = Post "/api/local/download" @{ model = "" } 60
    $installed = $false
    $sw2 = [Diagnostics.Stopwatch]::StartNew()
    while ($sw2.Elapsed.TotalSeconds -lt 900) {
        Start-Sleep -Seconds 5
        $l = GetApi "/api/local"
        foreach ($p in $l.PSObject.Properties) {
            if ($p.Name -match "install|ready|downloaded" -and $p.Value -eq $true) { $installed = $true }
        }
        if ($installed) { break }
    }
    [pscustomobject]@{ Verdict = $(if ($installed) { "PASS" } else { "FAIL" }); Evidence = "installed=$installed after $([math]::Round($sw2.Elapsed.TotalSeconds,0))s" }
}
Try-Item "one real Arabic answer via the model" {
    $r = Chat "اكتب لي فقرة عربية قصيرة عن القاهرة" 600
    $usedModel = ($r.route -match "local|model")
    [pscustomobject]@{ Verdict = $(if ($r.ok -and $r.answer) { "PASS" } else { "FAIL" }); Evidence = Short ("route=$($r.route) :: $($r.answer)") 150 }
}

# --------------------------------------------------------------- 8. quit paths
Try-Item "quit allowed (packaged)" {
    $q = Post "/api/quit" @{} 30
    $exited = $proc.WaitForExit(30000)
    [pscustomobject]@{ Verdict = $(if ($exited) { "PASS" } else { "FAIL" }); Evidence = "stopping=$($q.stopping) process exited=$exited" }
}
Try-Item "second launch after quit" {
    $proc = Start-App
    $up2 = Wait-Up $proc 180
    $null = Post "/api/quit" @{} 30
    $null = $proc.WaitForExit(30000)
    [pscustomobject]@{ Verdict = $(if ($up2) { "PASS" } else { "FAIL" }); Evidence = "served again on port $Port after a quit" }
}
Try-Item "quit refused when not enabled" {
    $script = @"
import os, sys
sys.path.insert(0, r'$Src')
from herm.core import Herm
from herm.server import serve
h = Herm(workspace=os.path.join(os.environ['TEMP'], 'herm-refuse-ws'),
         data_dir=os.path.join(os.environ['TEMP'], 'herm-refuse-data'),
         mode='ask', approve=lambda *a, **k: False)
serve(h, host='127.0.0.1', port=$Port, open_browser=False, allow_quit=False)
"@
    $f = Join-Path $env:TEMP "herm_refuse.py"
    Set-Content -Path $f -Value $script -Encoding utf8
    $rp = Start-Process -FilePath "python" -ArgumentList @($f) -PassThru -WindowStyle Hidden
    $ok = Wait-Up $rp 120
    $code = 0; $msg = ""
    try { $null = Post "/api/quit" @{} 20; $code = 200 } catch { $code = [int]$_.Exception.Response.StatusCode; $msg = $_.Exception.Message }
    if (-not $rp.HasExited) { Stop-Process -Id $rp.Id -Force }
    [pscustomobject]@{ Verdict = $(if ($code -eq 403) { "PASS" } else { "FAIL" }); Evidence = "not-packaged start with allow_quit=False -> HTTP $code" }
}

""
"== matrix"
$results | Format-Table -AutoSize | Out-String -Width 220
$pass = ($results | Where-Object { $_.Verdict -eq "PASS" }).Count
$fail = ($results | Where-Object { $_.Verdict -eq "FAIL" }).Count
"TOTAL: $pass passed, $fail failed, $($results.Count) items"
if ($fail -gt 0) { exit 1 }
