$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$startScript = Join-Path $PSScriptRoot "Start-Jarvis.ps1"
$startup = [Environment]::GetFolderPath("Startup")
$shortcutPath = Join-Path $startup "J.A.R.V.I.S. locale.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = Join-Path $PSHOME "powershell.exe"
$shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File `"$startScript`""
$shortcut.WorkingDirectory = $projectRoot
$shortcut.Description = "Avvia J.A.R.V.I.S. solo su questo computer"
$shortcut.Save()
Write-Host "J.A.R.V.I.S. si avviera' al prossimo accesso a Windows e aprira' localhost."
