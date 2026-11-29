$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
$keyPath = Join-Path $env:LOCALAPPDATA "Jarvis\gemini-key.dpapi"

if (Test-Path -LiteralPath $keyPath) {
    $encrypted = Get-Content -LiteralPath $keyPath -Raw
    $secure = ConvertTo-SecureString -String $encrypted.Trim()
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $env:JARVIS_GEMINI_API_KEY = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
    }
    finally {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
        $secure.Dispose()
    }
}

$backupKeyPath = Join-Path $env:LOCALAPPDATA "Jarvis\backup-key.dpapi"
$backupDirectory = "G:\Il mio Drive\Jarvis Backups"
$syncLogPath = Join-Path $env:LOCALAPPDATA "Jarvis\drive-sync.log"
if ((Test-Path -LiteralPath $backupKeyPath) -and
    (Test-Path -LiteralPath $backupDirectory) -and
    (Get-Command node -ErrorAction SilentlyContinue)) {
    $encryptedBackupPassword = Get-Content -LiteralPath $backupKeyPath -Raw
    $secureBackupPassword = ConvertTo-SecureString -String $encryptedBackupPassword.Trim()
    $backupPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureBackupPassword)
    try {
        $env:JARVIS_BACKUP_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($backupPointer)
        $env:JARVIS_BACKUP_DIRECTORY = $backupDirectory
        $syncOutput = & node (Join-Path $PSScriptRoot "sync-drive-backup.js") 2>&1
        $syncExitCode = $LASTEXITCODE
        New-Item -ItemType Directory -Path (Split-Path -Parent $syncLogPath) -Force | Out-Null
        $syncOutput | Tee-Object -FilePath $syncLogPath -Append | ForEach-Object { Write-Output $_ }
        if ($syncExitCode -ne 0) {
            $message = "Ripristino Drive non riuscito; J.A.R.V.I.S. si avvia con i dati locali."
            Add-Content -LiteralPath $syncLogPath -Value $message -Encoding UTF8
            Write-Warning $message
        }
    }
    catch {
        $message = "Ripristino Drive non riuscito: $($_.Exception.Message)"
        if (Test-Path -LiteralPath (Split-Path -Parent $syncLogPath)) {
            Add-Content -LiteralPath $syncLogPath -Value $message -Encoding UTF8
        }
        Write-Warning $message
    }
    finally {
        Remove-Item Env:JARVIS_BACKUP_PASSWORD -ErrorAction SilentlyContinue
        Remove-Item Env:JARVIS_BACKUP_DIRECTORY -ErrorAction SilentlyContinue
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($backupPointer)
        $secureBackupPassword.Dispose()
    }
}
elseif (Test-Path -LiteralPath $backupKeyPath) {
    $message = "Google Drive o Node.js non disponibile; avvio con i dati locali senza sincronizzare."
    New-Item -ItemType Directory -Path (Split-Path -Parent $syncLogPath) -Force | Out-Null
    Add-Content -LiteralPath $syncLogPath -Value $message -Encoding UTF8
    Write-Warning $message
}

$env:JARVIS_OPEN_BROWSER = "1"
Push-Location $projectRoot
try {
    python .\local_server.py
}
finally {
    Remove-Item Env:JARVIS_GEMINI_API_KEY -ErrorAction SilentlyContinue
    Remove-Item Env:JARVIS_OPEN_BROWSER -ErrorAction SilentlyContinue
    Pop-Location
}
