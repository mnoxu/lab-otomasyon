@echo off
rem Cift tikla: giris penceresini acar (atto / bfdr, sonra Gercek / Simulasyon).
rem Python: once conda ortami "lab-otomasyon" (KURULUM.bat), yoksa normal Python.
cd /d "%~dp0"
call "%~dp0lab\python_bul.bat"
if not defined PY (
    echo [HATA] Python bulunamadi. KURULUM.bat'i calistir ya da python.org Python'u kur.
    pause
    exit /b 1
)
if defined PYW (
    start "" "%PYW%" giris.py %*
) else (
    "%PY%" giris.py %* || pause
)
