"""Fetch a static ffmpeg/ffprobe on first run when the system has no ffplay.

Most desktop distros ship ffplay. SteamOS does not, so there the plugin downloads
static builds (about 160 MB) once into ~/.local/share/ror-phone-music/bin and plays
through `ffmpeg | pw-cat` instead. Each file is checked against its sha256.
"""

import hashlib
import os
import shutil
import threading
import urllib.request

BASE = "https://github.com/eugeneware/ffmpeg-static/releases/download/b6.1.1/"
FILES = {
    "ffmpeg": ("ffmpeg-linux-x64", "e7e7fb30477f717e6f55f9180a70386c62677ef8a4d4d1a5d948f4098aa3eb99"),
    "ffprobe": ("ffprobe-linux-x64", "4f231a1960d83e403d08f7971e271707bec278a9ae18e21b8b5b03186668450d"),
}

_state = {"running": False, "error": ""}
_lock = threading.Lock()


def bin_dir(home: str) -> str:
    return os.path.join(home, ".local", "share", "ror-phone-music", "bin")


def local(home: str, name: str) -> str | None:
    path = os.path.join(bin_dir(home), name)
    return path if os.access(path, os.X_OK) else None


def status() -> str:
    with _lock:
        if _state["running"]:
            return "First run: downloading ffmpeg (about 160 MB)."
        return _state["error"]


def needed(home: str) -> bool:
    if shutil.which("ffplay") and shutil.which("ffprobe"):
        return False
    return not (local(home, "ffmpeg") and local(home, "ffprobe"))


def _download(home: str, log) -> None:
    folder = bin_dir(home)
    os.makedirs(folder, exist_ok=True)
    try:
        for name, (asset, digest) in FILES.items():
            if local(home, name):
                continue
            part = os.path.join(folder, name + ".part")
            sha = hashlib.sha256()
            with urllib.request.urlopen(BASE + asset, timeout=60) as resp, open(part, "wb") as out:
                while True:
                    chunk = resp.read(1 << 20)
                    if not chunk:
                        break
                    sha.update(chunk)
                    out.write(chunk)
            if sha.hexdigest() != digest:
                os.remove(part)
                raise ValueError(f"{name} checksum did not match")
            os.chmod(part, 0o755)
            os.replace(part, os.path.join(folder, name))
        with _lock:
            _state["error"] = ""
        log("static ffmpeg installed")
    except Exception as exc:
        with _lock:
            _state["error"] = f"ffmpeg download failed ({type(exc).__name__}). Restart Decky to retry."
        log(_state["error"])
    finally:
        with _lock:
            _state["running"] = False


def ensure(home: str, log) -> None:
    if not needed(home):
        return
    with _lock:
        if _state["running"]:
            return
        _state["running"] = True
    threading.Thread(target=_download, args=(home, log), daemon=True, name="ffmpeg-setup").start()
