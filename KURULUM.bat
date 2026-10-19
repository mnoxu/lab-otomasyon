@echo off
rem Cift tikla (her bilgisayarda bir kez, paketler degisince tekrar): Anaconda/Miniconda ile
rem "lab-otomasyon" ortamini kurar ya da gunceller, paketleri ve testleri dener.
rem Anaconda yoksa: python.org Python'u ile  python -m pip install -r requirements.txt  yeterli.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
title Lab Otomasyon - Kurulum

set "CONDA="
for %%P in ("%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%LOCALAPPDATA%\anaconda3" "%LOCALAPPDATA%\miniconda3" "C:\ProgramData\anaconda3" "C:\ProgramData\miniconda3" "C:\anaconda3" "C:\miniconda3") do (
    if not defined CONDA if exist "%%~P\condabin\conda.bat" set "CONDA=%%~P\condabin\conda.bat"
)
if not defined CONDA (
    where conda >nul 2>nul && set "CONDA=conda"
)
if not defined CONDA (
    echo [HATA] Anaconda / Miniconda bulunamadi.
    echo Ya Miniconda kur: https://docs.conda.io/en/latest/miniconda.html
    echo ya da python.org Python'u ile:  python -m pip install -r requirements.txt
    goto :fail
)
echo Conda: %CONDA%
echo.

call "%CONDA%" env list | findstr /b /c:"lab-otomasyon " >nul
if errorlevel 1 (
    echo === Ortam olusturuluyor: lab-otomasyon ^(ilk seferde birkac dakika, ~1 GB indirir^) ===
    call "%CONDA%" env create -f environment.yml
) else (
    echo === Ortam guncelleniyor: lab-otomasyon ===
    call "%CONDA%" env update -n lab-otomasyon -f environment.yml --prune
)
if errorlevel 1 (echo [HATA] conda ortami kurulamadi; yukaridaki mesaja bak. & goto :fail)

call "%~dp0lab\python_bul.bat"
if not defined PY (echo [HATA] Ortam kuruldu ama python bulunamadi. & goto :fail)
echo.
echo Python: %PY%  ^(%PYKAYNAK%^)
"%PY%" -c "import PySide6.QtCore, numpy, pyqtgraph, pyvisa, pyvisa_py, socketio; print('Paketler tamam: PySide6', PySide6.__version__)"
if errorlevel 1 (echo [HATA] Paketler yuklenemedi. & goto :fail)

if not exist "lab\gizli.py" (
    copy "lab\gizli_ornek.py" "lab\gizli.py" >nul
    echo lab\gizli.py olusturuldu ^(bos: Telegram kapali; istersen token'i yaz^).
)

echo.
echo === Simulasyon testleri ^(test_sim.py, ~1 dk^) ===
"%PY%" test_sim.py > "%TEMP%\lab_test_sim.log" 2>&1
if errorlevel 1 (
    powershell -NoProfile -Command "Get-Content -Tail 25 '%TEMP%\lab_test_sim.log'"
    echo [HATA] Testler gecmedi.
    goto :fail
)
echo Testler gecti.
echo.
echo KURULUM TAMAM. GUI_SIMULASYON.bat ya da GUI.bat ile ac.
pause
exit /b 0

:fail
echo.
pause
exit /b 1
