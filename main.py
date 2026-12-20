import asyncio
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

try:
    from backend.renderer import Renderer
except Exception as exc:
    Renderer = None
    _IMPORT_ERROR = f"Ror Phone Music could not load ({type(exc).__name__}: {exc}). Decky is still running."
else:
    _IMPORT_ERROR = ""


def _log(message: str) -> None:
    try:
        import decky
        decky.logger.info(message)
    except Exception:
        pass


def _log_exc(message: str) -> None:
    try:
        import decky
        decky.logger.exception(message)
    except Exception:
        pass


def _settings_dir() -> str:
    path = os.environ.get("DECKY_PLUGIN_SETTINGS_DIR")
    if path:
        return path
    home = os.environ.get("DECKY_USER_HOME") or os.path.expanduser("~")
    return os.path.join(home, ".config", "phone-music")


def _arg(value, key, default=None):
    if isinstance(value, dict):
        return value.get(key, default)
    return default if value is None else value


def _failed() -> dict:
    return {"ok": False, "error": "Ror Phone Music hit an error. Decky is still running.", "data": None}


class Plugin:
    def __init__(self):
        self.renderer = None

    async def _main(self):
        try:
            if Renderer is None:
                _log(_IMPORT_ERROR)
                return None
            try:
                from backend import ffmpeg_setup
                from backend.player import _desktop_user
                ffmpeg_setup.ensure(_desktop_user()[2], _log)
            except Exception:
                _log_exc("ffmpeg setup could not start")
            self.renderer = Renderer(_settings_dir(), log=_log)
            if self.renderer.settings["enabled"]:
                await asyncio.to_thread(self.renderer.start)
        except Exception:
            _log_exc("phone music start failed")
        return None

    async def _unload(self):
        try:
            if self.renderer is not None:
                # Stop on this thread. Decky's unload can outlive the worker pool,
                # and a session switch into Game Mode must release the ports.
                self.renderer.stop()
            _log("phone music stopped")
        except Exception:
            _log_exc("phone music unload failed")
        return None

    async def _uninstall(self):
        try:
            os.remove(os.path.join(_settings_dir(), "phone-music.json"))
        except OSError:
            pass
        return None

    async def _migration(self):
        return None

    def _state(self) -> dict:
        if self.renderer is None:
            return {"ok": False, "error": _IMPORT_ERROR or "Ror Phone Music is still starting.", "data": None}
        return {"ok": True, "error": None, "data": self.renderer.snapshot()}

    async def _run(self, work):
        try:
            if self.renderer is not None:
                await asyncio.to_thread(work, self.renderer)
            return self._state()
        except Exception:
            _log_exc("phone music action failed")
            return _failed()

    async def get_state(self):
        try:
            return self._state()
        except Exception:
            _log_exc("get_state failed")
            return _failed()

    async def play_pause(self):
        return await self._run(lambda r: r.player.toggle())

    async def stop(self):
        return await self._run(lambda r: r.player.stop())

    async def set_volume(self, volume=60):
        level = _arg(volume, "volume", 60)
        return await self._run(lambda r: r.player.set_volume(int(level)))

    async def set_enabled(self, enabled=True):
        on = _arg(enabled, "enabled", True)
        on = on if isinstance(on, bool) else str(on).lower() in ("1", "true", "yes", "on")
        return await self._run(lambda r: r.set_enabled(on))
