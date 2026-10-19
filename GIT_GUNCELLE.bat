@echo off
rem Cift tikla: GitHub'daki en son hali indirir (arkadasinin degisiklikleri). Hicbir sey gondermez.
rem Senin henuz commit etmedigin degisiklikler korunur (autostash).
chcp 65001 >nul
cd /d "%~dp0"
title Lab Otomasyon - GitHub'dan guncelle

where git >nul 2>nul || (echo [HATA] git kurulu degil: https://git-scm.com & goto :end)
git pull --rebase --autostash
if errorlevel 1 (
    git rebase --abort >nul 2>nul
    echo.
    echo [HATA] Guncellenemedi ^(cakisma ya da internet^). Dosyalarin yerinde. Claude'a sor.
    goto :end
)
echo.
echo TAMAM - en son hal indirildi. Son kayitlar:
git log --oneline -5

:end
echo.
pause
