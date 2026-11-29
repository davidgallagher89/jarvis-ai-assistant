import os
import plistlib
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LABEL = "com.jarvis.local"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG_PATH = Path.home() / "Library" / "Logs" / "Jarvis"


def main():
    if sys.platform != "darwin":
        raise SystemExit("Questo script va eseguito solo su macOS.")
    start_script = ROOT / "scripts" / "Start-Jarvis-macos.sh"
    if not start_script.is_file():
        raise SystemExit("Script di avvio macOS non trovato.")
    if not Path("/usr/bin/security").is_file():
        raise SystemExit("Portachiavi macOS non disponibile.")
    start_script.chmod(0o700)
    LOG_PATH.mkdir(parents=True, exist_ok=True)
    PLIST_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": LABEL,
        "ProgramArguments": ["/bin/bash", str(start_script)],
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
        "StandardOutPath": str(LOG_PATH / "server.log"),
        "StandardErrorPath": str(LOG_PATH / "server-error.log"),
    }
    temporary = PLIST_PATH.with_suffix(".plist.tmp")
    with temporary.open("wb") as file:
        plistlib.dump(payload, file, sort_keys=True)
    temporary.replace(PLIST_PATH)
    uid = os.getuid()
    subprocess.run(
        ["/bin/launchctl", "bootout", f"gui/{uid}/{LABEL}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    subprocess.run(
        ["/bin/launchctl", "bootstrap", f"gui/{uid}", str(PLIST_PATH)],
        check=True,
    )
    print("J.A.R.V.I.S. si avviera' al prossimo login e aprira' localhost.")
    print(f"LaunchAgent: {PLIST_PATH}")


if __name__ == "__main__":
    main()
