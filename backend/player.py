"""Plays one cast stream at a time with ffplay and tracks its state."""

import json
import os
import pwd
import shlex
import shutil
import signal
import subprocess
import threading
import time
from . import xmltiny as ET

STOPPED = "STOPPED"
PLAYING = "PLAYING"
PAUSED = "PAUSED_PLAYBACK"
TRANSITIONING = "TRANSITIONING"
NO_MEDIA = "NO_MEDIA_PRESENT"

# Past this pause length the source may have dropped the connection, so resume restarts.
_LONG_PAUSE = 30.0
_ALLOWED_SCHEMES = ("http://", "https://")


def fmt_time(seconds) -> str:
    if seconds is None:
        return "0:00:00"
    seconds = max(0, int(seconds))
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def parse_time(text) -> float | None:
    if not text or not isinstance(text, str):
        return None
    try:
        parts = [float(p) for p in text.strip().split(":")]
    except ValueError:
        return None
    total = 0.0
    for part in parts:
        total = total * 60 + part
    return total


def parse_didl(text: str) -> dict:
    """Title, artist, album, art and duration from DIDL-Lite metadata."""
    info = {"title": "", "artist": "", "album": "", "art": "", "duration": None}
    if not text or "<" not in text or len(text) > 200_000:
        return info
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return info
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        value = (el.text or "").strip()
        if tag == "title" and value and not info["title"]:
            info["title"] = value
        elif tag in ("artist", "creator", "albumArtist") and value and not info["artist"]:
            info["artist"] = value
        elif tag == "album" and value and not info["album"]:
            info["album"] = value
        elif tag == "albumArtURI" and value.startswith(_ALLOWED_SCHEMES) and not info["art"]:
            info["art"] = value
        elif tag == "res" and info["duration"] is None:
            info["duration"] = parse_time(el.get("duration"))
    return info


def _desktop_user():
    """uid, gid and home of the person logged in, for when Decky runs us as root."""
    for key in ("DECKY_USER_HOME", "HOME"):
        home = os.environ.get(key)
        if home and home != "/root" and os.path.isdir(home):
            st = os.stat(home)
            return st.st_uid, st.st_gid, home
    try:
        pw = pwd.getpwuid(1000)
        return pw.pw_uid, pw.pw_gid, pw.pw_dir
    except KeyError:
        return os.getuid(), os.getgid(), os.path.expanduser("~")


def child_env() -> tuple[dict, dict]:
    """Environment and extra Popen args for system tools."""
    env = dict(os.environ)
    # Decky is a PyInstaller build: its library path breaks system binaries.
    original = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if original:
        env["LD_LIBRARY_PATH"] = original
    else:
        env.pop("LD_LIBRARY_PATH", None)
    for key in ("PYTHONHOME", "PYTHONPATH", "SSL_CERT_FILE"):
        env.pop(key, None)
    uid, gid, home = _desktop_user()
    extra = {}
    if os.geteuid() == 0 and uid != 0:
        extra = {"user": uid, "group": gid}
        env["HOME"] = home
    runtime = f"/run/user/{uid if os.geteuid() == 0 else os.getuid()}"
    if os.path.isdir(runtime):
        env["XDG_RUNTIME_DIR"] = runtime
    elif not os.path.isdir(env.get("XDG_RUNTIME_DIR", "")):
        env["XDG_RUNTIME_DIR"] = runtime
    runtime = env["XDG_RUNTIME_DIR"]
    pulse = os.path.join(runtime, "pulse", "native")
    if os.path.exists(pulse):
        env["PULSE_SERVER"] = "unix:" + pulse
    # Audio only. Do not attach ffplay to Gamescope, Xwayland, or the desktop compositor.
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "GAMESCOPE_WAYLAND_DISPLAY"):
        env.pop(key, None)
    env["SDL_APP_NAME"] = "Phone Music"
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "pulse"
    env["PULSE_PROP"] = "media.role=music application.name='Phone Music'"
    return env, extra


def gamescope_running() -> bool:
    """True while the Game Mode compositor is up."""
    try:
        entries = os.listdir("/proc")
    except OSError:
        return False
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/comm", encoding="utf-8", errors="replace") as handle:
                name = handle.read().strip()
        except OSError:
            continue
        if name in ("gamescope", "gamescope-wl"):
            return True
    return False


def wait_for_audio(env: dict, timeout: float = 8.0) -> None:
    """Game Mode can start Decky before PipeWire is ready."""
    runtime = env.get("XDG_RUNTIME_DIR", "")
    pulse = os.path.join(runtime, "pulse", "native")
    pipewire = os.path.join(runtime, "pipewire-0")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if os.path.exists(pulse) or os.path.exists(pipewire):
            return
        time.sleep(0.2)


class Player:
    def __init__(self, volume: int = 60, log=None, on_change=None):
        self.log = log or (lambda m: None)
        self.on_change = on_change or (lambda: None)
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.gen = 0
        self.state = NO_MEDIA
        self.uri = ""
        self.meta = ""
        self.info = parse_didl("")
        self.next_uri = ""
        self.next_meta = ""
        self.volume = max(0, min(100, int(volume)))
        self.muted = False
        self.offset = 0.0
        self.started = 0.0
        self.paused_at = 0.0
        self.error = ""
        self.spawn_volume = 100
        self.pipe_mode = False
        self._resolve_tools()

    def _resolve_tools(self) -> None:
        """System ffplay when present, else the static ffmpeg piped into pw-cat."""
        from . import ffmpeg_setup
        home = _desktop_user()[2]
        self.ffplay = shutil.which("ffplay")
        self.ffmpeg = shutil.which("ffmpeg") or ffmpeg_setup.local(home, "ffmpeg")
        self.ffprobe = shutil.which("ffprobe") or ffmpeg_setup.local(home, "ffprobe") or "/usr/bin/ffprobe"
        self.pwcat = shutil.which("pw-cat") or "/usr/bin/pw-cat"

    # ---- control -------------------------------------------------------
    def set_uri(self, uri: str, meta: str = "") -> bool:
        if not isinstance(uri, str) or not uri.startswith(_ALLOWED_SCHEMES):
            return False
        wait_for_audio(child_env()[0])
        with self.lock:
            was_playing = self.state in (PLAYING, TRANSITIONING)
            self._kill()
            self.uri, self.meta = uri, meta or ""
            self.info = parse_didl(self.meta)
            self.next_uri = self.next_meta = ""
            self.offset = 0.0
            self.error = ""
            self.state = STOPPED
            if was_playing:
                # Control points expect a new track to keep playing when one was.
                self._spawn(0.0)
        self._probe_later()
        self.on_change()
        return True

    def set_next(self, uri: str, meta: str = "") -> bool:
        if uri and not uri.startswith(_ALLOWED_SCHEMES):
            return False
        with self.lock:
            self.next_uri, self.next_meta = uri or "", meta or ""
        self.on_change()
        return True

    def play(self) -> bool:
        wait_for_audio(child_env()[0])
        with self.lock:
            if not self.uri:
                return False
            if self.state == PAUSED and self.proc and self.proc.poll() is None:
                paused_for = time.monotonic() - self.paused_at
                if paused_for < _LONG_PAUSE and self.proc and self.proc.poll() is None:
                    self.started += paused_for
                    self._signal(signal.SIGCONT)
                    self.state = PLAYING
                else:
                    pos = self.offset + (self.paused_at - self.started) if self.info["duration"] else 0.0
                    self._kill()
                    self._spawn(pos)
            elif self.state != PLAYING:
                self._spawn(self.offset if self.state == PAUSED else 0.0)
        self.on_change()
        return True

    def pause(self) -> bool:
        with self.lock:
            if self.state != PLAYING or not self.proc:
                return False
            self._signal(signal.SIGSTOP)
            self.paused_at = time.monotonic()
            self.state = PAUSED
        self.on_change()
        return True

    def toggle(self) -> bool:
        return self.pause() if self.state == PLAYING else self.play()

    def stop(self) -> bool:
        with self.lock:
            self._kill()
            self.offset = 0.0
            self.state = STOPPED if self.uri else NO_MEDIA
        self.on_change()
        return True

    def seek(self, seconds: float) -> bool:
        wait_for_audio(child_env()[0])
        with self.lock:
            if not self.uri:
                return False
            seconds = max(0.0, seconds)
            if self.info["duration"]:
                seconds = min(seconds, self.info["duration"])
            if self.state in (PLAYING, TRANSITIONING):
                self._kill()
                self._spawn(seconds)
            else:
                self._kill()
                self.offset = seconds
                self.started = self.paused_at = time.monotonic()
                self.state = PAUSED if self.state == PAUSED else STOPPED
        self.on_change()
        return True

    def set_volume(self, volume: int) -> None:
        with self.lock:
            self.volume = max(0, min(100, int(volume)))
        self._apply_volume()
        self.on_change()

    def set_mute(self, muted: bool) -> None:
        with self.lock:
            self.muted = bool(muted)
        self._apply_volume()
        self.on_change()

    def shutdown(self) -> None:
        with self.lock:
            self._kill()
            self.state = NO_MEDIA

    # ---- reading -------------------------------------------------------
    def position(self) -> float:
        with self.lock:
            if self.state == PLAYING:
                pos = self.offset + time.monotonic() - self.started
            elif self.state == PAUSED and self.proc:
                pos = self.offset + self.paused_at - self.started
            else:
                pos = self.offset
            dur = self.info["duration"]
            return min(pos, dur) if dur else pos

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "state": self.state,
                "uri": self.uri,
                "title": self.info["title"],
                "artist": self.info["artist"],
                "album": self.info["album"],
                "art": self.info["art"],
                "duration": self.info["duration"],
                "position": self.position(),
                "volume": self.volume,
                "muted": self.muted,
                "has_next": bool(self.next_uri),
                "error": self.error,
            }

    # ---- internals -----------------------------------------------------
    def _spawn(self, start: float) -> None:
        env, extra = child_env()
        # ffplay's own volume and the live PipeWire volume multiply, so remember the start level.
        self.spawn_volume = max(1, 0 if self.muted else self.volume)
        if not self.ffplay and not self.ffmpeg:
            self._resolve_tools()
        seek = ["-ss", f"{start:.2f}"] if start > 0.5 else []
        # Keep a stream from pulling in local files (an HLS playlist could name one).
        source = ["-protocol_whitelist", "http,https,tcp,tls,crypto,httpproxy", "-i", self.uri]
        pipe_ready = bool(self.ffmpeg and self.pwcat and os.path.exists(self.pwcat))
        # Gamescope has no normal desktop display. PipeWire playback does not need one.
        use_pipe = pipe_ready and (self.pipe_mode or gamescope_running() or not self.ffplay)
        if self.ffplay and not use_pipe:
            cmd = [self.ffplay, "-nodisp", "-autoexit", "-vn", "-sn", "-loglevel", "error",
                   "-volume", str(self.spawn_volume), *seek, *source]
        elif pipe_ready:
            # Decode to WAV and hand it to PipeWire; both run in one process group,
            # so pause (SIGSTOP) and stop (killpg) reach both.
            decode = [self.ffmpeg, "-nostdin", "-loglevel", "error", *seek, *source, "-vn", "-sn",
                      "-af", f"volume={self.spawn_volume / 100:.2f}",
                      "-f", "wav", "-ar", "48000", "-ac", "2", "-"]
            play = [self.pwcat, "--playback", "-P", '{ media.role = "Music" application.name = "Phone Music" }', "-"]
            cmd = ["/bin/sh", "-c", shlex.join(decode) + " | " + shlex.join(play)]
        else:
            self.proc = None
            self.state = STOPPED
            from . import ffmpeg_setup
            self.error = ffmpeg_setup.status() or "ffmpeg is still downloading. Try again in a minute."
            self.log(self.error)
            return
        self.gen += 1
        gen = self.gen
        try:
            self.proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                         start_new_session=True, **extra)
        except Exception as exc:
            self.proc = None
            self.state = STOPPED
            self.error = f"Could not start ffplay ({type(exc).__name__})."
            self.log(self.error)
            return
        self.offset = start
        self.started = time.monotonic()
        self.state = PLAYING
        self.error = ""
        threading.Thread(target=self._watch, args=(self.proc, gen), daemon=True).start()
        threading.Timer(0.8, self._apply_volume).start()

    def _watch(self, proc: subprocess.Popen, gen: int) -> None:
        try:
            err = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
        except Exception:
            err = ""
        code = proc.wait()
        retry_at = None
        changed = False
        with self.lock:
            if gen != self.gen:
                return  # we replaced or killed it on purpose
            self.proc = None
            ran = time.monotonic() - self.started
            if code != 0 and ran < 3:
                self.error = (err.strip().splitlines() or ["The stream did not play."])[-1][:200]
                self.log(f"player exited {code}: {self.error}")
                if (not self.pipe_mode and self.ffmpeg and self.pwcat and os.path.exists(self.pwcat)
                        and self.uri):
                    self.pipe_mode = True
                    self.log("retrying playback through PipeWire")
                    retry_at = self.offset
            if retry_at is None and self.next_uri:
                self.uri, self.meta = self.next_uri, self.next_meta
                self.info = parse_didl(self.meta)
                self.next_uri = self.next_meta = ""
                self._spawn(0.0)
                threading.Thread(target=self._probe, daemon=True).start()
                changed = True
            elif retry_at is None:
                self.offset = 0.0
                self.state = STOPPED
                changed = True
        if retry_at is not None:
            wait_for_audio(child_env()[0])
            with self.lock:
                if gen == self.gen and self.uri and self.state == PLAYING:
                    self._spawn(retry_at)
                    changed = True
        if changed:
            self.on_change()

    def _kill(self) -> None:
        self.gen += 1
        proc, self.proc = self.proc, None
        if not proc or proc.poll() is not None:
            return
        try:
            os.killpg(proc.pid, signal.SIGCONT)
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=2)
        except Exception:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                pass

    def _signal(self, sig) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, sig)
            except Exception:
                pass

    def _probe_later(self) -> None:
        if self.info["duration"] is None:
            threading.Thread(target=self._probe, daemon=True).start()

    def _probe(self) -> None:
        with self.lock:
            uri = self.uri
            if not uri or self.info["duration"] is not None:
                return
        env, extra = child_env()
        try:
            out = subprocess.run(
                [self.ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json",
                 "-protocol_whitelist", "http,https,tcp,tls,crypto,httpproxy", uri],
                env=env, capture_output=True, timeout=8, **extra).stdout
            dur = float(json.loads(out or b"{}").get("format", {}).get("duration"))
        except Exception:
            return
        with self.lock:
            if self.uri == uri and self.info["duration"] is None and dur > 0:
                self.info["duration"] = dur
        self.on_change()

    def _apply_volume(self) -> None:
        """Change the live stream's volume through PipeWire's pulse layer."""
        with self.lock:
            proc = self.proc
            level = 0 if self.muted else self.volume
            scale = round(level * 100 / max(1, self.spawn_volume))
        if not proc or proc.poll() is not None:
            return
        env, extra = child_env()
        try:
            out = subprocess.run(["pactl", "-f", "json", "list", "sink-inputs"], env=env,
                                 capture_output=True, timeout=3, **extra).stdout
            for item in json.loads(out or b"[]"):
                props = item.get("properties", {})
                # SDL's PipeWire output carries no pid, only the name from SDL_APP_NAME.
                if (str(props.get("application.process.id")) == str(proc.pid)
                        or props.get("application.name") == "Phone Music"):
                    subprocess.run(["pactl", "set-sink-input-volume", str(item["index"]), f"{scale}%"],
                                   env=env, capture_output=True, timeout=3, **extra)
        except Exception:
            pass
