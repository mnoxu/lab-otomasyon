@echo off
rem Diger .bat'lar cagirir:  call "%~dp0lab\python_bul.bat"   ->  PY (python.exe) ve PYW (pythonw.exe) ayarlanir.
rem Once conda ortami "lab-otomasyon" (KURULUM.bat kurar); yoksa PATH'teki normal Python.
set "PY="
set "PYW="
set "ENVDIR="
for %%P in ("%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%LOCALAPPDATA%\anaconda3" "%LOCALAPPDATA%\miniconda3" "C:\ProgramData\anaconda3" "C:\ProgramData\miniconda3" "C:\anaconda3" "C:\miniconda3" "%USERPROFILE%\.conda") do (
    if not defined ENVDIR if exist "%%~P\envs\lab-otomasyon\python.exe" set "ENVDIR=%%~P\envs\lab-otomasyon"
)
if defined ENVDIR goto :conda_env

rem Bilinmeyen bir yerdeki conda: ortam listesinden bul
where conda >nul 2>nul || goto :plain
for /f "tokens=1,* delims= " %%A in ('conda env list 2^>nul ^| findstr /b /c:"lab-otomasyon "') do set "ENVDIR=%%B"
if not defined ENVDIR goto :plain
for /f "tokens=* delims=* " %%D in ("%ENVDIR%") do set "ENVDIR=%%D"
if not exist "%ENVDIR%\python.exe" goto :plain

:conda_env
rem Ortami "activate" etmeden kullan: DLL'lerin bulunmasi icin conda'nin ekledigi klasorler PATH'in basina
set "PATH=%ENVDIR%;%ENVDIR%\Library\mingw-w64\bin;%ENVDIR%\Library\usr\bin;%ENVDIR%\Library\bin;%ENVDIR%\Scripts;%ENVDIR%\bin;%PATH%"
set "PY=%ENVDIR%\python.exe"
set "PYW=%ENVDIR%\pythonw.exe"
set "PYKAYNAK=conda ortami lab-otomasyon"
goto :eof

:plain
where python >nul 2>nul || goto :eof
set "PY=python"
set "PYKAYNAK=PATH'teki Python"
where pythonw >nul 2>nul && set "PYW=pythonw"
goto :eof
