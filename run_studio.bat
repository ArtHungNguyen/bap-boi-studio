@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\streamlit.exe" (
    echo [Loi] Chua tim thay moi truong ao .venv. Hay cai dat theo README.md truoc.
    pause
    exit /b 1
)
echo Dang khoi dong Bap Boi Studio tai http://localhost:8501 ...
".venv\Scripts\streamlit.exe" run app.py
pause
