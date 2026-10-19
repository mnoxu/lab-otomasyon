@echo off
rem Cift tikla: degisiklikleri test eder, commit atar, arkadasin degisikliklerini alir, GitHub'a gonderir.
rem Sira: testler -> aciklama sor -> commit -> pull (rebase) -> push. Bir adim hata verirse durur, hicbir sey kaybolmaz.
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
title Lab Otomasyon - GitHub'a gonder

where git >nul 2>nul || (echo [HATA] git kurulu degil: https://git-scm.com & goto :fail)

rem Ilk kullanimda isim / e-posta (commit'lerde gorunur)
git config user.name >nul 2>nul || (
    set /p GITNAME=Adin ^(commit'lerde gorunur^):
    git config user.name "!GITNAME!"
)
git config user.email >nul 2>nul || (
    set /p GITMAIL=E-posta adresin:
    git config user.email "!GITMAIL!"
)

echo.
echo === Degisen dosyalar ===
git status --short
git status --porcelain | findstr . >nul || (
    echo Commit edilecek degisiklik yok. Sadece GitHub ile esitleniyor...
    goto :sync
)

echo.
call "%~dp0lab\python_bul.bat"
if not defined PY (echo [HATA] Python bulunamadi ^(KURULUM.bat^); testler calismadan gonderilmez. & goto :fail)
echo === Testler calisiyor (test_sim.py, ~1 dk; %PYKAYNAK%) ===
"%PY%" test_sim.py > "%TEMP%\lab_test_sim.log" 2>&1
if errorlevel 1 (
    echo.
    powershell -NoProfile -Command "Get-Content -Tail 25 '%TEMP%\lab_test_sim.log'"
    echo.
    echo [HATA] TESTLER GECMEDI. Hicbir sey gonderilmedi. Yukaridaki hatayi duzelt ^(ya da Claude'a sor^).
    goto :fail
)
echo Testler gecti.

echo.
set "MSG="
set /p MSG=Ne degistirdin? Kisa aciklama yaz, Enter:
if not defined MSG set "MSG=Guncelleme %date% %time:~0,5%"

git add -A
rem Guvenlik: Telegram token'i (ya da benzeri) asla GitHub'a gitmesin
git grep --cached -q -E "[0-9]{8,10}:[A-Za-z0-9_-]{35}"
if not errorlevel 1 (
    git reset -q
    echo [HATA] Gonderilecek dosyalarda Telegram token'ina benzeyen bir sey var! Gonderilmedi.
    echo Token sadece lab\gizli.py icinde olmali ^(o dosya git'e girmez^).
    goto :fail
)
git commit -q -m "!MSG!" || (echo [HATA] commit atilamadi. & goto :fail)
echo Commit atildi: !MSG!

:sync
echo.
echo === Arkadasinin degisiklikleri aliniyor (pull) ===
git pull --rebase -q
if errorlevel 1 (
    git rebase --abort >nul 2>nul
    echo [HATA] Ayni yerde ikiniz de degisiklik yapmissiniz ^(cakisma^).
    echo Senin commit'in bilgisayarinda duruyor, kaybolmadi; ama gonderilmedi. Claude'a "git cakismasi var" de.
    goto :fail
)

echo === GitHub'a gonderiliyor (push) ===
git push -q
if errorlevel 1 (echo [HATA] Gonderilemedi: internet / GitHub girisi? & goto :fail)

echo.
echo TAMAM - GitHub ile esit. Son kayitlar:
git log --oneline -5
echo.
pause
exit /b 0

:fail
echo.
pause
exit /b 1
