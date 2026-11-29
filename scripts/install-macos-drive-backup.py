import json
import plistlib
import os
import shutil
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LABEL = "com.jarvis.local.drive-backup"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG_DIRECTORY = Path.home() / "Library" / "Logs" / "Jarvis"


def main():
    if sys.platform != "darwin":
        raise SystemExit("Questo comando va eseguito solo su macOS.")
    python = shutil.which("python3")
    if not python or not shutil.which("node"):
        raise SystemExit("Installa Python 3 e Node.js prima di configurare i backup.")
    if not (ROOT / "scripts" / "macos-drive-ops.py").is_file():
        raise SystemExit("Script backup macOS non trovato.")
    configuration = (
        Path.home()
        / "Library"
        / "Application Support"
        / "Jarvis"
        / "backup-config.json"
    )
    if not configuration.is_file():
        raise SystemExit("Configura prima Google Drive con configure-macos-drive-backup.py.")
    settings = json.loads(configuration.read_text(encoding="utf-8"))
    backup_directory = Path(settings.get("backupDirectory", "")).expanduser()
    if not backup_directory.is_dir():
        raise SystemExit(f"Google Drive non disponibile: {backup_directory}")
    password = subprocess.run(
        [
            "/usr/bin/security",
            "find-generic-password",
            "-a",
            os.environ["USER"],
            "-s",
            "com.jarvis.local.backup",
            "-w",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if password.returncode or len(password.stdout.rstrip("\r\n")) < 14:
        raise SystemExit("Password backup mancante o non valida nel Portachiavi macOS.")

    LOG_DIRECTORY.mkdir(parents=True, exist_ok=True)
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": LABEL,
        "ProgramArguments": [
            python,
            str(ROOT / "scripts" / "macos-drive-ops.py"),
            "backup",
        ],
        "StartCalendarInterval": {"Hour": 17, "Minute": 30},
        "ProcessType": "Background",
        "StandardOutPath": str(LOG_DIRECTORY / "drive-backup.log"),
        "StandardErrorPath": str(LOG_DIRECTORY / "drive-backup-error.log"),
    }
    temporary = PLIST_PATH.with_suffix(".plist.tmp")
    with temporary.open("wb") as file:
        plistlib.dump(payload, file, sort_keys=True)
    temporary.replace(PLIST_PATH)

    domain = f"gui/{__import__('os').getuid()}"
    subprocess.run(
        ["/bin/launchctl", "bootout", f"{domain}/{LABEL}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    subprocess.run(
        ["/bin/launchctl", "bootstrap", domain, str(PLIST_PATH)],
        check=True,
    )
    print("Backup cifrato programmato ogni giorno alle 17:30.")
    print(f"Log: {LOG_DIRECTORY}")


if __name__ == "__main__":
    main()
