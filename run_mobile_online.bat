@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\streamlit.exe" (
    echo [Loi] Chua tim thay moi truong ao .venv.
    pause
    exit /b 1
)

set "CF_EXE="
where cloudflared >nul 2>nul
if %errorlevel%==0 (
    set "CF_EXE=cloudflared"
) else if exist "%ProgramFiles(x86)%\cloudflared\cloudflared.exe" (
    set "CF_EXE=%ProgramFiles(x86)%\cloudflared\cloudflared.exe"
) else if exist "%ProgramFiles%\cloudflared\cloudflared.exe" (
    set "CF_EXE=%ProgramFiles%\cloudflared\cloudflared.exe"
) else (
    for /f "delims=" %%i in ('dir /b /s "%LOCALAPPDATA%\Microsoft\WinGet\Packages\Cloudflare.cloudflared*\cloudflared.exe" 2^>nul') do (
        set "CF_EXE=%%i"
    )
)

if "%CF_EXE%"=="" (
    echo [Loi] Chua tim thay cloudflared.exe. Hay cai dat bang: winget install -e --id Cloudflare.cloudflared
    pause
    exit /b 1
)

echo [1/2] Dang kiem tra & khoi dong Bap Boi Studio tai cong 8501...
powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8501/_stcore/health' -UseBasicParsing -TimeoutSec 1; exit 0 } catch { exit 1 }"
if %errorlevel% neq 0 (
    start "Bap Boi Studio Server" /min cmd /c "cd /d "%~dp0" && ".venv\Scripts\streamlit.exe" run app.py --server.port 8501 --server.headless true --browser.gatherUsageStats false"
    timeout /t 4 >nul
)

echo.
echo ============================================================================
echo [2/2] Dang tao duong link truy cap ONLINE cho dien thoai...
echo       Hay copy duong link dang https://xxxx.trycloudflare.com ben duoi
echo       va mo tren trinh duyet dien thoai (4G/5G/Wi-Fi deu vao duoc).
echo       (Giu nguyen cua so nay mo trong luc dung tren dien thoai!)
echo ============================================================================
echo.
"%CF_EXE%" tunnel --url http://localhost:8501
pause
