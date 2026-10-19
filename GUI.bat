@echo off
rem Cift tikla: GUI'yi gercek cihazlarla acar (konsol penceresi kalmaz).
rem Python: once conda ortami "lab-otomasyon" (KURULUM.bat), yoksa normal Python.
cd /d "%~dp0"
call "%~dp0lab\python_bul.bat"
if not defined PY (
    echo [HATA] Python bulunamadi. KURULUM.bat'i calistir ya da python.org Python'u kur.
    pause
    exit /b 1
)
if defined PYW (
    start "" "%PYW%" gui.py %*
) else (
    "%PY%" gui.py %* || pause
)
