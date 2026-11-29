$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$backupDirectory = "G:\Il mio Drive\Jarvis Backups"
$keyDirectory = Join-Path $env:LOCALAPPDATA "Jarvis"
$keyPath = Join-Path $keyDirectory "backup-key.dpapi"
$taskName = "Jarvis Daily Encrypted Backup"

if (-not (Test-Path -LiteralPath "G:\Il mio Drive")) {
    throw "Google Drive non è disponibile in G:\Il mio Drive."
}
if (-not (Test-Path -LiteralPath (Join-Path $keyDirectory "gemini-key.dpapi"))) {
    throw "Chiave Gemini locale non trovata. Verifica la configurazione di Jarvis."
}

$existingTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
$createdBackupKey = $false
if (-not (Test-Path -LiteralPath $keyPath)) {
    if ($existingTask) {
        throw "Attività di backup esistente senza password configurata; verifica manualmente prima di proseguire."
    }

    $password = Read-Host "Crea una password di backup (minimo 14 caratteri; conservala per il ripristino su Mac)" -AsSecureString
    if ($password.Length -lt 14) {
        $password.Dispose()
        throw "Password troppo corta. Nessuna attività è stata installata."
    }
    $confirmation = Read-Host "Ripeti la password di backup" -AsSecureString
    $passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($password)
    $confirmationPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($confirmation)
    try {
        $passwordText = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
        $confirmationText = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($confirmationPointer)
        if ($passwordText -cne $confirmationText) {
            throw "Le password non coincidono. Nessuna attività è stata installata."
        }
        $encrypted = ConvertFrom-SecureString -SecureString $password
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($confirmationPointer)
        $password.Dispose()
        $confirmation.Dispose()
        Remove-Variable passwordText,confirmationText -ErrorAction SilentlyContinue
    }

    Set-Content -LiteralPath $keyPath -Value $encrypted -Encoding UTF8
    $createdBackupKey = $true
}

New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null

$powerShell = Join-Path $PSHOME "powershell.exe"
$runner = Join-Path $PSScriptRoot "Invoke-Jarvis-DriveBackup.ps1"
$action = New-ScheduledTaskAction -Execute $powerShell `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$runner`"" `
    -WorkingDirectory $projectRoot
$dailyTrigger = New-ScheduledTaskTrigger -Daily -At "5:30PM"
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" `
    -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

try {
    Register-ScheduledTask -TaskName $taskName -Action $action `
        -Trigger $dailyTrigger -Principal $principal `
        -Settings $settings -Description "Backup Jarvis cifrato su Google Drive, una volta al giorno; conserva le ultime 30 copie." `
        -Force -ErrorAction Stop | Out-Null
}
catch {
    if ($createdBackupKey) {
        Remove-Item -LiteralPath $keyPath -ErrorAction SilentlyContinue
    }
    throw
}

Write-Host "Backup automatico installato. Verrà eseguito ogni giorno alle 17:30."
Write-Host "Destinazione: $backupDirectory (backup AES-256-GCM; massimo 30 copie)."
Write-Host "Conserva la password scelta: serve per il ripristino e non può essere recuperata da Google Drive."
Start-ScheduledTask -TaskName $taskName
Write-Host "Primo backup avviato; i successivi partiranno ogni giorno alle 17:30."
