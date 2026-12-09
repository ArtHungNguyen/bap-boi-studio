param(
    [switch]$SkipInno
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$StageRoot = Join-Path $ProjectRoot "build_stage\BapBoiStudio"
$CacheDir = Join-Path $PSScriptRoot "cache"
$DistDir = Join-Path $ProjectRoot "dist"
$VenvSitePackages = Join-Path $ProjectRoot ".venv\Lib\site-packages"
$PythonEmbedUrl = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
$PythonEmbedZip = Join-Path $CacheDir "python-3.12.10-embed-amd64.zip"

Write-Host "=== 1. Don dep thu muc dong goi build_stage ==="
if (Test-Path $StageRoot) {
    Remove-Item -Path $StageRoot -Recurse -Force
}
New-Item -ItemType Directory -Path $StageRoot -Force | Out-Null
New-Item -ItemType Directory -Path $CacheDir -Force | Out-Null
New-Item -ItemType Directory -Path $DistDir -Force | Out-Null

$RuntimeDir = Join-Path $StageRoot "runtime"
$BinDir = Join-Path $StageRoot "bin"
New-Item -ItemType Directory -Path $RuntimeDir -Force | Out-Null
New-Item -ItemType Directory -Path $BinDir -Force | Out-Null

Write-Host "=== 2. Tai & giai nen Python 3.12.10 Embeddable ==="
if (-not (Test-Path $PythonEmbedZip)) {
    Invoke-WebRequest -Uri $PythonEmbedUrl -OutFile $PythonEmbedZip -UseBasicParsing
}
Expand-Archive -Path $PythonEmbedZip -DestinationPath $RuntimeDir -Force

$PthContent = @"
python312.zip
.
..
Lib\site-packages
import site
"@
$PthPath = Join-Path $RuntimeDir "python312._pth"
[System.IO.File]::WriteAllText($PthPath, $PthContent, [System.Text.UTF8Encoding]::new($false))

foreach ($dllName in @("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll")) {
    $sysDll = Join-Path $env:SystemRoot "System32\$dllName"
    if (Test-Path $sysDll) {
        Copy-Item -Path $sysDll -Destination (Join-Path $RuntimeDir $dllName) -Force
    }
}

Write-Host "=== 3. Sao chep site-packages tu .venv ==="
if (-not (Test-Path $VenvSitePackages)) {
    throw "Khong tim thay .venv\Lib\site-packages tai $VenvSitePackages"
}
$DestSitePackages = Join-Path $RuntimeDir "Lib\site-packages"
New-Item -ItemType Directory -Path $DestSitePackages -Force | Out-Null
& robocopy $VenvSitePackages $DestSitePackages /E /XD __pycache__ /XF *.pyc *.pyo /NFL /NDL /NJH /NJS /NC /NS /NP
if ($LASTEXITCODE -ge 8) {
    throw "Robocopy site-packages that bai voi ma loi $LASTEXITCODE"
}
$global:LASTEXITCODE = 0

Write-Host "=== 4. Sao chep FFmpeg & FFprobe ==="
$ffmpegExe = (Get-Command ffmpeg -ErrorAction SilentlyContinue | Select-Object -First 1).Source
if (-not $ffmpegExe) {
    $ffmpegExe = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan.FFmpeg*" -Recurse -Filter "ffmpeg.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $ffmpegExe -or -not (Test-Path $ffmpegExe)) {
    throw "Khong tim thay ffmpeg.exe de dong goi."
}
$ffBinSrc = Split-Path -Parent $ffmpegExe
Copy-Item -Path (Join-Path $ffBinSrc "ffmpeg.exe") -Destination (Join-Path $BinDir "ffmpeg.exe") -Force
Copy-Item -Path (Join-Path $ffBinSrc "ffprobe.exe") -Destination (Join-Path $BinDir "ffprobe.exe") -Force

Write-Host "=== 5. Sao chep ma nguon & tai nguyen Bap Boi Studio ==="
foreach ($fileName in @("app.py", ".env.example", "GEMINI.md", "README.md", "requirements.txt")) {
    $srcFile = Join-Path $ProjectRoot $fileName
    if (Test-Path $srcFile) {
        Copy-Item -Path $srcFile -Destination (Join-Path $StageRoot $fileName) -Force
    }
}

& robocopy (Join-Path $ProjectRoot "src") (Join-Path $StageRoot "src") /E /XD __pycache__ /XF *.pyc *.pyo /NFL /NDL /NJH /NJS /NC /NS /NP
if ($LASTEXITCODE -ge 8) { throw "Robocopy src that bai: $LASTEXITCODE" }

& robocopy (Join-Path $ProjectRoot "assets") (Join-Path $StageRoot "assets") /E /NFL /NDL /NJH /NJS /NC /NS /NP
if ($LASTEXITCODE -ge 8) { throw "Robocopy assets that bai: $LASTEXITCODE" }

& robocopy (Join-Path $ProjectRoot ".streamlit") (Join-Path $StageRoot ".streamlit") /E /NFL /NDL /NJH /NJS /NC /NS /NP
if ($LASTEXITCODE -ge 8) { throw "Robocopy .streamlit that bai: $LASTEXITCODE" }
$global:LASTEXITCODE = 0

$StageEpisodes = Join-Path $StageRoot "episodes"
New-Item -ItemType Directory -Path $StageEpisodes -Force | Out-Null
$EpReadme = Join-Path $ProjectRoot "episodes\README.txt"
if (Test-Path $EpReadme) {
    Copy-Item -Path $EpReadme -Destination (Join-Path $StageEpisodes "README.txt") -Force
}

Write-Host "=== 6. Bien dich BapBoiStudio.exe launcher ==="
$CscExe = "C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if (-not (Test-Path $CscExe)) {
    throw "Khong tim thay C# compiler tai $CscExe"
}
$LauncherCs = Join-Path $PSScriptRoot "launcher.cs"
$LauncherExe = Join-Path $StageRoot "BapBoiStudio.exe"
& $CscExe /nologo /platform:x64 /optimize+ "/out:$LauncherExe" $LauncherCs
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $LauncherExe)) {
    throw "Bien dich launcher.cs that bai."
}

if ($SkipInno) {
    Write-Host "=== Bo qua buoc Inno Setup (-SkipInno). Thu muc dong goi san sang tai: $StageRoot ==="
    exit 0
}

Write-Host "=== 7. Dong goi bo cai dat Inno Setup (.exe) ==="
$IssPath = Join-Path $PSScriptRoot "BapBoiStudio.iss"
# Dam bao file .iss luu dang UTF-8 with BOM de Inno Setup doc tieng Viet chuan
$issText = Get-Content -Path $IssPath -Raw -Encoding UTF8
[System.IO.File]::WriteAllText($IssPath, $issText, [System.Text.UTF8Encoding]::new($true))

$IsccCandidates = @(
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
)
$IsccExe = $IsccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $IsccExe) {
    throw "Khong tim thay ISCC.exe (Inno Setup 6)."
}

& $IsccExe $IssPath
if ($LASTEXITCODE -ne 0) {
    throw "ISCC.exe that bai voi ma loi $LASTEXITCODE"
}

$SetupExe = Join-Path $DistDir "BapBoiStudio_Setup.exe"
$SizeMB = [math]::Round((Get-Item $SetupExe).Length / 1MB, 1)
Write-Host "=== HOAN TAT! Bo cai dat tai: $SetupExe ($SizeMB MB) ==="
