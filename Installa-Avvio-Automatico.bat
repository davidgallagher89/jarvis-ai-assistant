@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-windows-startup.ps1"
if errorlevel 1 (
    echo.
    echo Installazione non riuscita. Leggi l'errore qui sopra.
    pause
    exit /b 1
)
echo.
echo Jarvis si avviera' al prossimo accesso a Windows.
pause
