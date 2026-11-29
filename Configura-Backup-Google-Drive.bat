@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-drive-backup.ps1"
if errorlevel 1 (
    echo.
    echo Configurazione non riuscita. Leggi l'errore qui sopra.
    pause
    exit /b 1
)
echo.
echo Configurazione completata.
pause
