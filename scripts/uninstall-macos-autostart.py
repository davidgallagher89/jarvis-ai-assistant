import os
import subprocess
import sys
from pathlib import Path


LABEL = "com.jarvis.local"
PLIST_PATH = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def main():
    if sys.platform != "darwin":
        raise SystemExit("Questo script va eseguito solo su macOS.")
    subprocess.run(
        ["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{LABEL}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    PLIST_PATH.unlink(missing_ok=True)
    print("Avvio automatico macOS rimosso.")


if __name__ == "__main__":
    main()
