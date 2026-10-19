@echo off
rem Cift tikla: GUI'yi gercek cihazlarla acar (konsol penceresi kalmaz).
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw gui.py %*) || (python gui.py %* || pause)
