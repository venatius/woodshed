"""Starts Woodshed. Used by 'Start Woodshed.bat'."""
import os
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).parent
BRAVE = Path(os.environ.get("ProgramFiles", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe"


def show(url):
    """Brave when it is installed, otherwise the usual browser."""
    if BRAVE.exists():
        subprocess.Popen([str(BRAVE), url])
    else:
        webbrowser.open(url)


os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

if __name__ == "__main__":
    from engine.server import PORT, main
    url = f"http://localhost:{PORT}"
    with socket.socket() as s:
        busy = s.connect_ex(("127.0.0.1", PORT)) == 0
    if busy:
        print("Woodshed is already running.")
        show(url)
    else:
        if "--no-browser" not in sys.argv:
            threading.Timer(1.5, show, (url,)).start()
        print(f"Woodshed is running at {url}\nKeep this window open. Close it to stop.")
        main()
