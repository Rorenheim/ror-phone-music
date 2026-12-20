"""A UPnP/DLNA Media Renderer: phones on the same Wi-Fi find it and cast audio to it."""

import fcntl
import http.client
import ipaddress
import json
import os
import socket
import struct
import threading
import time
import urllib.parse
import uuid
from . import xmltiny as ET
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import player as pl

PORT = 49494
SSDP_ADDR = ("239.255.255.250", 1900)
ANNOUNCE_EVERY = 15
MAX_AGE = 120
MAX_BODY = 256 * 1024

DEVICE_TYPE = "urn:schemas-upnp-org:device:MediaRenderer:1"
SERVICES = {
    "AVTransport": "urn:schemas-upnp-org:service:AVTransport:1",
    "RenderingControl": "urn:schemas-upnp-org:service:RenderingControl:1",
    "ConnectionManager": "urn:schemas-upnp-org:service:ConnectionManager:1",
}

_MIME = ["audio/mpeg", "audio/mp3", "audio/flac", "audio/x-flac", "audio/wav", "audio/x-wav",
         "audio/wave", "audio/L16;rate=44100;channels=2", "audio/L16;rate=48000;channels=2",
         "audio/aac", "audio/x-aac", "audio/mp4", "audio/x-m4a", "audio/ogg", "audio/x-ogg",
         "audio/opus", "audio/x-ms-wma", "audio/x-aiff", "audio/aiff", "audio/x-ape",
         "application/ogg", "audio/vnd.dlna.adts", "audio/x-mpegurl", "application/x-mpegURL"]
SINK_PROTOCOLS = ",".join(f"http-get:*:{m}:*" for m in _MIME)

# ---- service descriptions ------------------------------------------------
# state variable: (type, sends events, allowed values)
_AVT_VARS = {
    "TransportState": ("string", False, ["STOPPED", "PLAYING", "PAUSED_PLAYBACK", "TRANSITIONING", "NO_MEDIA_PRESENT"]),
    "TransportStatus": ("string", False, ["OK", "ERROR_OCCURRED"]),
    "PlaybackStorageMedium": ("string", False, ["NETWORK", "NONE"]),
    "RecordStorageMedium": ("string", False, ["NOT_IMPLEMENTED"]),
    "PossiblePlaybackStorageMedia": ("string", False, None),
    "PossibleRecordStorageMedia": ("string", False, None),
    "CurrentPlayMode": ("string", False, ["NORMAL", "REPEAT_ONE", "REPEAT_ALL", "SHUFFLE"]),
    "TransportPlaySpeed": ("string", False, ["1"]),
    "RecordMediumWriteStatus": ("string", False, ["NOT_IMPLEMENTED"]),
    "CurrentRecordQualityMode": ("string", False, ["NOT_IMPLEMENTED"]),
    "PossibleRecordQualityModes": ("string", False, None),
    "NumberOfTracks": ("ui4", False, None),
    "CurrentTrack": ("ui4", False, None),
    "CurrentTrackDuration": ("string", False, None),
    "CurrentMediaDuration": ("string", False, None),
    "CurrentTrackMetaData": ("string", False, None),
    "CurrentTrackURI": ("string", False, None),
    "AVTransportURI": ("string", False, None),
    "AVTransportURIMetaData": ("string", False, None),
    "NextAVTransportURI": ("string", False, None),
    "NextAVTransportURIMetaData": ("string", False, None),
    "RelativeTimePosition": ("string", False, None),
    "AbsoluteTimePosition": ("string", False, None),
    "RelativeCounterPosition": ("i4", False, None),
    "AbsoluteCounterPosition": ("i4", False, None),
    "CurrentTransportActions": ("string", False, None),
    "LastChange": ("string", True, None),
    "A_ARG_TYPE_SeekMode": ("string", False, ["REL_TIME", "ABS_TIME", "TRACK_NR"]),
    "A_ARG_TYPE_SeekTarget": ("string", False, None),
    "A_ARG_TYPE_InstanceID": ("ui4", False, None),
}
_I = ("InstanceID", "A_ARG_TYPE_InstanceID")
# action: (inputs, outputs) as (argument, related state variable)
_AVT_ACTIONS = {
    "SetAVTransportURI": ([_I, ("CurrentURI", "AVTransportURI"), ("CurrentURIMetaData", "AVTransportURIMetaData")], []),
    "SetNextAVTransportURI": ([_I, ("NextURI", "NextAVTransportURI"), ("NextURIMetaData", "NextAVTransportURIMetaData")], []),
    "GetMediaInfo": ([_I], [("NrTracks", "NumberOfTracks"), ("MediaDuration", "CurrentMediaDuration"),
                            ("CurrentURI", "AVTransportURI"), ("CurrentURIMetaData", "AVTransportURIMetaData"),
                            ("NextURI", "NextAVTransportURI"), ("NextURIMetaData", "NextAVTransportURIMetaData"),
                            ("PlayMedium", "PlaybackStorageMedium"), ("RecordMedium", "RecordStorageMedium"),
                            ("WriteStatus", "RecordMediumWriteStatus")]),
    "GetTransportInfo": ([_I], [("CurrentTransportState", "TransportState"),
                                ("CurrentTransportStatus", "TransportStatus"), ("CurrentSpeed", "TransportPlaySpeed")]),
    "GetPositionInfo": ([_I], [("Track", "CurrentTrack"), ("TrackDuration", "CurrentTrackDuration"),
                               ("TrackMetaData", "CurrentTrackMetaData"), ("TrackURI", "CurrentTrackURI"),
                               ("RelTime", "RelativeTimePosition"), ("AbsTime", "AbsoluteTimePosition"),
                               ("RelCount", "RelativeCounterPosition"), ("AbsCount", "AbsoluteCounterPosition")]),
    "GetDeviceCapabilities": ([_I], [("PlayMedia", "PossiblePlaybackStorageMedia"),
                                     ("RecMedia", "PossibleRecordStorageMedia"),
                                     ("RecQualityModes", "PossibleRecordQualityModes")]),
    "GetTransportSettings": ([_I], [("PlayMode", "CurrentPlayMode"), ("RecQualityMode", "CurrentRecordQualityMode")]),
    "GetCurrentTransportActions": ([_I], [("Actions", "CurrentTransportActions")]),
    "Stop": ([_I], []),
    "Play": ([_I, ("Speed", "TransportPlaySpeed")], []),
    "Pause": ([_I], []),
    "Seek": ([_I, ("Unit", "A_ARG_TYPE_SeekMode"), ("Target", "A_ARG_TYPE_SeekTarget")], []),
    "Next": ([_I], []),
    "Previous": ([_I], []),
    "SetPlayMode": ([_I, ("NewPlayMode", "CurrentPlayMode")], []),
}
_RC_VARS = {
    "LastChange": ("string", True, None),
    "PresetNameList": ("string", False, None),
    "Mute": ("boolean", False, None),
    "Volume": ("ui2", False, (0, 100, 1)),
    "A_ARG_TYPE_Channel": ("string", False, ["Master"]),
    "A_ARG_TYPE_InstanceID": ("ui4", False, None),
    "A_ARG_TYPE_PresetName": ("string", False, ["FactoryDefaults"]),
}
_C = ("Channel", "A_ARG_TYPE_Channel")
_RC_ACTIONS = {
    "ListPresets": ([_I], [("CurrentPresetNameList", "PresetNameList")]),
    "SelectPreset": ([_I, ("PresetName", "A_ARG_TYPE_PresetName")], []),
    "GetMute": ([_I, _C], [("CurrentMute", "Mute")]),
    "SetMute": ([_I, _C, ("DesiredMute", "Mute")], []),
    "GetVolume": ([_I, _C], [("CurrentVolume", "Volume")]),
    "SetVolume": ([_I, _C, ("DesiredVolume", "Volume")], []),
}
_CM_VARS = {
    "SourceProtocolInfo": ("string", True, None),
    "SinkProtocolInfo": ("string", True, None),
    "CurrentConnectionIDs": ("string", True, None),
    "A_ARG_TYPE_ConnectionStatus": ("string", False, ["OK", "ContentFormatMismatch", "InsufficientBandwidth",
                                                      "UnreliableChannel", "Unknown"]),
    "A_ARG_TYPE_ConnectionManager": ("string", False, None),
    "A_ARG_TYPE_Direction": ("string", False, ["Input", "Output"]),
    "A_ARG_TYPE_ProtocolInfo": ("string", False, None),
    "A_ARG_TYPE_ConnectionID": ("i4", False, None),
    "A_ARG_TYPE_AVTransportID": ("i4", False, None),
    "A_ARG_TYPE_RcsID": ("i4", False, None),
}
_CM_ACTIONS = {
    "GetProtocolInfo": ([], [("Source", "SourceProtocolInfo"), ("Sink", "SinkProtocolInfo")]),
    "GetCurrentConnectionIDs": ([], [("ConnectionIDs", "CurrentConnectionIDs")]),
    "GetCurrentConnectionInfo": ([("ConnectionID", "A_ARG_TYPE_ConnectionID")],
                                 [("RcsID", "A_ARG_TYPE_RcsID"), ("AVTransportID", "A_ARG_TYPE_AVTransportID"),
                                  ("ProtocolInfo", "A_ARG_TYPE_ProtocolInfo"),
                                  ("PeerConnectionManager", "A_ARG_TYPE_ConnectionManager"),
                                  ("PeerConnectionID", "A_ARG_TYPE_ConnectionID"),
                                  ("Direction", "A_ARG_TYPE_Direction"), ("Status", "A_ARG_TYPE_ConnectionStatus")]),
}
_SPECS = {"AVTransport": (_AVT_VARS, _AVT_ACTIONS), "RenderingControl": (_RC_VARS, _RC_ACTIONS),
          "ConnectionManager": (_CM_VARS, _CM_ACTIONS)}


def _scpd(name: str) -> bytes:
    variables, actions = _SPECS[name]
    out = ['<?xml version="1.0" encoding="utf-8"?>\n<scpd xmlns="urn:schemas-upnp-org:service-1-0">'
           "<specVersion><major>1</major><minor>0</minor></specVersion><actionList>"]
    for action, (ins, outs) in actions.items():
        out.append(f"<action><name>{action}</name><argumentList>")
        for direction, args in (("in", ins), ("out", outs)):
            for arg, var in args:
                out.append(f"<argument><name>{arg}</name><direction>{direction}</direction>"
                           f"<relatedStateVariable>{var}</relatedStateVariable></argument>")
        out.append("</argumentList></action>")
    out.append("</actionList><serviceStateTable>")
    for var, (kind, events, allowed) in variables.items():
        out.append(f'<stateVariable sendEvents="{"yes" if events else "no"}"><name>{var}</name>'
                   f"<dataType>{kind}</dataType>")
        if isinstance(allowed, list):
            out.append("<allowedValueList>" + "".join(f"<allowedValue>{v}</allowedValue>" for v in allowed)
                       + "</allowedValueList>")
        elif isinstance(allowed, tuple):
            out.append(f"<allowedValueRange><minimum>{allowed[0]}</minimum><maximum>{allowed[1]}</maximum>"
                       f"<step>{allowed[2]}</step></allowedValueRange>")
        out.append("</stateVariable>")
    out.append("</serviceStateTable></scpd>")
    return "".join(out).encode()


def _description(name: str, udn: str) -> bytes:
    services = "".join(
        f"<service><serviceType>{st}</serviceType><serviceId>urn:upnp-org:serviceId:{sn}</serviceId>"
        f"<SCPDURL>/scpd/{sn}.xml</SCPDURL><controlURL>/control/{sn}</controlURL>"
        f"<eventSubURL>/event/{sn}</eventSubURL></service>" for sn, st in SERVICES.items())
    return ('<?xml version="1.0" encoding="utf-8"?>\n'
            '<root xmlns="urn:schemas-upnp-org:device-1-0" xmlns:dlna="urn:schemas-dlna-org:device-1-0">'
            "<specVersion><major>1</major><minor>0</minor></specVersion><device>"
            f"<deviceType>{DEVICE_TYPE}</deviceType><friendlyName>{escape(name)}</friendlyName>"
            "<manufacturer>Phone Music</manufacturer><modelDescription>Decky audio receiver</modelDescription>"
            "<modelName>Phone Music</modelName><modelNumber>1</modelNumber>"
            f"<UDN>{udn}</UDN><dlna:X_DLNADOC>DMR-1.50</dlna:X_DLNADOC>"
            f"<serviceList>{services}</serviceList></device></root>").encode()


# ---- networking helpers --------------------------------------------------
def lan_ok(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return addr.is_private or addr.is_loopback or addr.is_link_local


def _usable_lan(ip: str) -> bool:
    return bool(ip) and lan_ok(ip) and not ip.startswith("127.")


def _iface_ipv4(name: str) -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        packed = struct.pack("256s", name.encode("utf-8", "replace")[:15])
        return socket.inet_ntoa(fcntl.ioctl(sock.fileno(), 0x8915, packed)[20:24])
    except OSError:
        return ""
    finally:
        sock.close()


def primary_ip(target: str = "192.168.0.1") -> str:
    """LAN address phones should use. Empty while Wi-Fi is still coming up."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((target, 9))
        ip = s.getsockname()[0]
        if _usable_lan(ip):
            return ip
    except OSError:
        pass
    finally:
        s.close()
    try:
        names = [name for _, name in socket.if_nameindex()]
    except OSError:
        return ""
    for name in names:
        if name == "lo":
            continue
        ip = _iface_ipv4(name)
        if _usable_lan(ip):
            return ip
    return ""


class Subscriptions:
    """GENA event subscribers, so phones see play state change without polling."""

    def __init__(self, log):
        self.log = log
        self.lock = threading.Lock()
        self.subs: dict[str, dict] = {}

    def add(self, service: str, callbacks: list[str], timeout: int) -> str:
        sid = f"uuid:{uuid.uuid4()}"
        with self.lock:
            if len(self.subs) > 64:
                oldest = min(self.subs, key=lambda s: self.subs[s]["until"])
                del self.subs[oldest]
            self.subs[sid] = {"service": service, "urls": callbacks, "until": time.time() + timeout, "seq": 0}
        return sid

    def renew(self, sid: str, timeout: int) -> bool:
        with self.lock:
            sub = self.subs.get(sid)
            if sub:
                sub["until"] = time.time() + timeout
            return bool(sub)

    def remove(self, sid: str) -> None:
        with self.lock:
            self.subs.pop(sid, None)

    def send(self, service: str, body: bytes, only: str | None = None) -> None:
        now = time.time()
        with self.lock:
            for sid in [s for s, v in self.subs.items() if v["until"] < now]:
                del self.subs[sid]
            targets = []
            for sid, sub in self.subs.items():
                if sub["service"] == service and (only is None or sid == only):
                    targets.append((sid, sub["urls"], sub["seq"]))
                    sub["seq"] = (sub["seq"] + 1) % 4294967295 or 1
        for sid, urls, seq in targets:
            threading.Thread(target=self._post, args=(sid, urls, seq, body), daemon=True).start()

    def _post(self, sid, urls, seq, body) -> None:
        for url in urls:
            parts = urllib.parse.urlsplit(url)
            try:
                conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=3)
                conn.request("NOTIFY", parts.path or "/", body, {
                    "Content-Type": 'text/xml; charset="utf-8"', "NT": "upnp:event",
                    "NTS": "upnp:propchange", "SID": sid, "SEQ": str(seq)})
                conn.getresponse().read()
                conn.close()
                return
            except Exception:
                continue


def _propertyset(props: dict) -> bytes:
    inner = "".join(f"<e:property><{k}>{escape(str(v))}</{k}></e:property>" for k, v in props.items())
    return ('<?xml version="1.0" encoding="utf-8"?>'
            f'<e:propertyset xmlns:e="urn:schemas-upnp-org:event-1-0">{inner}</e:propertyset>').encode()


def _last_change(ns: str, values: dict, channel: bool = False) -> str:
    attrs = ' channel="Master"' if channel else ""
    items = "".join(f'<{k}{attrs if k in ("Volume", "Mute") else ""} val="{escape(str(v), quote=True)}"/>'
                    for k, v in values.items())
    return f'<Event xmlns="{ns}"><InstanceID val="0">{items}</InstanceID></Event>'


class SoapError(Exception):
    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code, self.text = code, text


class Renderer:
    def __init__(self, settings_dir: str, log=None):
        self.log = log or (lambda m: None)
        self.settings_path = os.path.join(settings_dir, "phone-music.json")
        os.makedirs(settings_dir, exist_ok=True)
        self.settings = self._load()
        self.udn = f"uuid:{self.settings['uuid']}"
        self.subs = Subscriptions(self.log)
        self.player = pl.Player(self.settings["volume"], log=self.log, on_change=self._changed)
        self.httpd: ThreadingHTTPServer | None = None
        self.ssdp_sock: socket.socket | None = None
        self.running = False
        self.error = ""
        self.ssdp_error = ""
        self.ip = ""
        self.port = 0
        self.last_client = ""
        self._stop = threading.Event()
        self._last_avt = None
        self._last_rc = None
        try:
            self._save()  # keep the device id stable across restarts
        except OSError:
            pass

    # ---- settings ------------------------------------------------------
    def _load(self) -> dict:
        data = {}
        try:
            with open(self.settings_path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            pass
        host = socket.gethostname().split(".")[0] or "PC"
        return {
            "uuid": data.get("uuid") or str(uuid.uuid4()),
            "name": data.get("name") or f"{host} (Phone Music)",
            "volume": int(data.get("volume", 60)),
            "enabled": bool(data.get("enabled", True)),
        }

    def _save(self) -> None:
        tmp = self.settings_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.settings, f)
        os.replace(tmp, self.settings_path)

    @property
    def name(self) -> str:
        return self.settings["name"]

    # ---- lifecycle -----------------------------------------------------
    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self.error = self.ssdp_error = ""
        self.ip = primary_ip()
        for port in (PORT, PORT + 1, PORT + 2, 0):
            try:
                self.httpd = ThreadingHTTPServer(("0.0.0.0", port), _make_handler(self))
                break
            except OSError:
                self.httpd = None
        if not self.httpd:
            self.error = "The receiver could not open a network port."
            return
        self.httpd.daemon_threads = True
        self.httpd.block_on_close = False
        self.port = self.httpd.server_address[1]
        self.running = True
        for target in (self.httpd.serve_forever, self._ssdp_listen, self._announce_loop):
            threading.Thread(target=target, daemon=True).start()
        where = f"{self.ip}:{self.port}" if self.ip else f"waiting for Wi-Fi :{self.port}"
        self.log(f"phone music renderer on {where} as {self.name!r}")

    def stop(self) -> None:
        self.player.shutdown()
        if not self.running:
            return
        self._stop.set()
        try:
            self._notify_all("ssdp:byebye")
        except Exception:
            pass
        sock, self.ssdp_sock = self.ssdp_sock, None
        if sock:
            try:
                sock.close()
            except OSError:
                pass
        httpd, self.httpd = self.httpd, None
        if httpd:
            try:
                httpd.socket.close()
            except OSError:
                pass
            finished = threading.Event()

            def halt():
                try:
                    httpd.shutdown()
                except Exception:
                    pass
                try:
                    httpd.server_close()
                except Exception:
                    pass
                finished.set()

            threading.Thread(target=halt, daemon=True).start()
            finished.wait(1.5)
        self.running = False

    def set_enabled(self, enabled: bool) -> None:
        self.settings["enabled"] = bool(enabled)
        self._save()
        if enabled:
            self.start()
        else:
            self.stop()

    def snapshot(self) -> dict:
        return {
            "running": self.running,
            "enabled": self.settings["enabled"],
            "name": self.name,
            "address": f"{self.ip}:{self.port}" if self.running and self.ip else "",
            "error": self.error,
            "ssdp_error": self.ssdp_error,
            "last_client": self.last_client,
            "player": self.player.snapshot(),
        }

    # ---- SSDP ----------------------------------------------------------
    def _targets(self) -> list[tuple[str, str]]:
        """(NT, USN) pairs this device advertises."""
        pairs = [("upnp:rootdevice", f"{self.udn}::upnp:rootdevice"), (self.udn, self.udn),
                 (DEVICE_TYPE, f"{self.udn}::{DEVICE_TYPE}")]
        pairs += [(st, f"{self.udn}::{st}") for st in SERVICES.values()]
        return pairs

    def _location(self, ip: str) -> str:
        return f"http://{ip}:{self.port}/description.xml"

    def _open_ssdp(self, ip: str) -> socket.socket | None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", SSDP_ADDR[1]))
            mreq = struct.pack("4s4s", socket.inet_aton(SSDP_ADDR[0]), socket.inet_aton(ip))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(ip))
            sock.settimeout(1.0)
            return sock
        except OSError as exc:
            try:
                sock.close()
            except OSError:
                pass
            self.ssdp_error = (f"Search replies are off ({exc.strerror or exc}); "
                               f"retrying while Game Mode or Wi-Fi finishes starting.")
            return None

    def _ssdp_listen(self) -> None:
        warned = ""
        while not self._stop.is_set():
            ip = self.ip or primary_ip()
            if ip and ip != self.ip:
                self.ip = ip
            if not ip:
                self.ssdp_error = "Waiting for Wi-Fi so phones can find this PC."
                if warned != self.ssdp_error:
                    self.log(self.ssdp_error)
                    warned = self.ssdp_error
                self._stop.wait(1.0)
                continue
            sock = self._open_ssdp(ip)
            if sock is None:
                if warned != self.ssdp_error:
                    self.log(self.ssdp_error)
                    warned = self.ssdp_error
                self._stop.wait(1.0)
                continue
            self.ssdp_sock = sock
            if self.ssdp_error or warned:
                self.log("phone music search replies are on")
            self.ssdp_error = ""
            warned = ""
            joined = ip
            while not self._stop.is_set():
                current = self.ip or primary_ip()
                if current and current != joined:
                    break
                try:
                    data, addr = sock.recvfrom(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data.startswith(b"M-SEARCH") or not lan_ok(addr[0]):
                    continue
                headers = {}
                for line in data.decode("utf-8", "replace").split("\r\n")[1:]:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        headers[k.strip().upper()] = v.strip()
                st = headers.get("ST", "")
                matches = [(nt, usn) for nt, usn in self._targets() if st in ("ssdp:all", nt)]
                if not matches:
                    continue
                reply_ip = primary_ip(addr[0]) or self.ip or joined
                if not reply_ip:
                    continue
                date = time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
                for nt, usn in matches:
                    msg = ("HTTP/1.1 200 OK\r\n"
                           f"CACHE-CONTROL: max-age={MAX_AGE}\r\nDATE: {date}\r\n"
                           f"EXT:\r\nLOCATION: {self._location(reply_ip)}\r\nSERVER: Linux/1.0 UPnP/1.0 PhoneMusic/1.0\r\n"
                           f"ST: {nt}\r\nUSN: {usn}\r\n\r\n")
                    try:
                        sock.sendto(msg.encode(), addr)
                    except OSError:
                        pass
            if self.ssdp_sock is sock:
                self.ssdp_sock = None
            try:
                sock.close()
            except OSError:
                pass

    def _notify_all(self, nts: str) -> None:
        if not self.ip:
            return
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.ip))
            for nt, usn in self._targets():
                msg = (f"NOTIFY * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nCACHE-CONTROL: max-age={MAX_AGE}\r\n"
                       f"LOCATION: {self._location(self.ip)}\r\nNT: {nt}\r\nNTS: {nts}\r\n"
                       f"SERVER: Linux/1.0 UPnP/1.0 PhoneMusic/1.0\r\nUSN: {usn}\r\n\r\n")
                s.sendto(msg.encode(), SSDP_ADDR)
        except OSError:
            pass
        finally:
            s.close()

    def _announce_loop(self) -> None:
        count = 0
        while not self._stop.is_set():
            ip = primary_ip()
            if ip and ip != self.ip:
                self.log(f"phone music address changed to {ip}")
                self.ip = ip
                sock = self.ssdp_sock
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass
            self._notify_all("ssdp:alive")
            count += 1
            # A few quick ones at start, then a steady pace.
            self._stop.wait(1.5 if count < 3 else ANNOUNCE_EVERY)

    # ---- SOAP ----------------------------------------------------------
    def soap(self, service: str, action: str, args: dict) -> dict:
        p = self.player
        if service == "AVTransport":
            if action == "SetAVTransportURI":
                if not p.set_uri(args.get("CurrentURI", ""), args.get("CurrentURIMetaData", "")):
                    raise SoapError(714, "Illegal MIME-type")
                return {}
            if action == "SetNextAVTransportURI":
                if not p.set_next(args.get("NextURI", ""), args.get("NextURIMetaData", "")):
                    raise SoapError(714, "Illegal MIME-type")
                return {}
            if action == "Play":
                if not p.play():
                    raise SoapError(701, "Transition not available")
                return {}
            if action == "Pause":
                p.pause()
                return {}
            if action == "Stop":
                p.stop()
                return {}
            if action == "Seek":
                unit, target = args.get("Unit", ""), args.get("Target", "")
                if unit not in ("REL_TIME", "ABS_TIME"):
                    raise SoapError(710, "Seek mode not supported")
                seconds = pl.parse_time(target)
                if seconds is None or not p.seek(seconds):
                    raise SoapError(711, "Illegal seek target")
                return {}
            if action in ("Next", "Previous"):
                raise SoapError(701, "Transition not available")
            if action == "SetPlayMode":
                if args.get("NewPlayMode") != "NORMAL":
                    raise SoapError(712, "Play mode not supported")
                return {}
            snap = p.snapshot()
            dur = pl.fmt_time(snap["duration"]) if snap["duration"] else "0:00:00"
            if action == "GetTransportInfo":
                return {"CurrentTransportState": snap["state"],
                        "CurrentTransportStatus": "ERROR_OCCURRED" if snap["error"] else "OK",
                        "CurrentSpeed": "1"}
            if action == "GetPositionInfo":
                rel = pl.fmt_time(snap["position"]) if snap["uri"] else "0:00:00"
                return {"Track": 1 if snap["uri"] else 0, "TrackDuration": dur, "TrackMetaData": p.meta,
                        "TrackURI": snap["uri"], "RelTime": rel, "AbsTime": rel,
                        "RelCount": 2147483647, "AbsCount": 2147483647}
            if action == "GetMediaInfo":
                return {"NrTracks": 1 if snap["uri"] else 0, "MediaDuration": dur, "CurrentURI": snap["uri"],
                        "CurrentURIMetaData": p.meta, "NextURI": p.next_uri, "NextURIMetaData": p.next_meta,
                        "PlayMedium": "NETWORK" if snap["uri"] else "NONE",
                        "RecordMedium": "NOT_IMPLEMENTED", "WriteStatus": "NOT_IMPLEMENTED"}
            if action == "GetDeviceCapabilities":
                return {"PlayMedia": "NETWORK", "RecMedia": "NOT_IMPLEMENTED", "RecQualityModes": "NOT_IMPLEMENTED"}
            if action == "GetTransportSettings":
                return {"PlayMode": "NORMAL", "RecQualityMode": "NOT_IMPLEMENTED"}
            if action == "GetCurrentTransportActions":
                return {"Actions": self._actions(snap["state"])}
        elif service == "RenderingControl":
            if action == "GetVolume":
                return {"CurrentVolume": p.volume}
            if action == "SetVolume":
                try:
                    p.set_volume(int(args.get("DesiredVolume", "")))
                except ValueError:
                    raise SoapError(402, "Invalid Args")
                return {}
            if action == "GetMute":
                return {"CurrentMute": "1" if p.muted else "0"}
            if action == "SetMute":
                p.set_mute(args.get("DesiredMute", "0").lower() in ("1", "true", "yes"))
                return {}
            if action == "ListPresets":
                return {"CurrentPresetNameList": "FactoryDefaults"}
            if action == "SelectPreset":
                return {}
        elif service == "ConnectionManager":
            if action == "GetProtocolInfo":
                return {"Source": "", "Sink": SINK_PROTOCOLS}
            if action == "GetCurrentConnectionIDs":
                return {"ConnectionIDs": "0"}
            if action == "GetCurrentConnectionInfo":
                return {"RcsID": 0, "AVTransportID": 0, "ProtocolInfo": "", "PeerConnectionManager": "",
                        "PeerConnectionID": -1, "Direction": "Input", "Status": "OK"}
        raise SoapError(401, "Invalid Action")

    @staticmethod
    def _actions(state: str) -> str:
        return {"PLAYING": "Pause,Stop,Seek", "PAUSED_PLAYBACK": "Play,Stop,Seek",
                "STOPPED": "Play,Seek"}.get(state, "")

    # ---- events --------------------------------------------------------
    def event_body(self, service: str) -> bytes:
        p = self.player
        snap = p.snapshot()
        if service == "AVTransport":
            dur = pl.fmt_time(snap["duration"]) if snap["duration"] else "0:00:00"
            values = {"TransportState": snap["state"],
                      "TransportStatus": "ERROR_OCCURRED" if snap["error"] else "OK",
                      "TransportPlaySpeed": "1", "CurrentPlayMode": "NORMAL",
                      "NumberOfTracks": 1 if snap["uri"] else 0, "CurrentTrack": 1 if snap["uri"] else 0,
                      "AVTransportURI": snap["uri"], "CurrentTrackURI": snap["uri"],
                      "AVTransportURIMetaData": p.meta, "CurrentTrackMetaData": p.meta,
                      "NextAVTransportURI": p.next_uri, "NextAVTransportURIMetaData": p.next_meta,
                      "CurrentTrackDuration": dur, "CurrentMediaDuration": dur,
                      "PlaybackStorageMedium": "NETWORK" if snap["uri"] else "NONE",
                      "CurrentTransportActions": self._actions(snap["state"])}
            return _propertyset({"LastChange": _last_change("urn:schemas-upnp-org:metadata-1-0/AVT/", values)})
        if service == "RenderingControl":
            values = {"Volume": p.volume, "Mute": "1" if p.muted else "0", "PresetNameList": "FactoryDefaults"}
            return _propertyset({"LastChange": _last_change("urn:schemas-upnp-org:metadata-1-0/RCS/", values, True)})
        return _propertyset({"SourceProtocolInfo": "", "SinkProtocolInfo": SINK_PROTOCOLS,
                             "CurrentConnectionIDs": "0"})

    def _changed(self) -> None:
        snap = self.player.snapshot()
        avt = (snap["state"], snap["uri"], snap["duration"], snap["has_next"], snap["error"])
        rc = (snap["volume"], snap["muted"])
        if avt != self._last_avt:
            self._last_avt = avt
            self.subs.send("AVTransport", self.event_body("AVTransport"))
        if rc != self._last_rc:
            self._last_rc = rc
            self.subs.send("RenderingControl", self.event_body("RenderingControl"))
            if rc[0] != self.settings["volume"]:
                self.settings["volume"] = rc[0]
                try:
                    self._save()
                except OSError:
                    pass


def _make_handler(renderer: Renderer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "PhoneMusic/1.0"
        timeout = 30

        def log_message(self, fmt, *args):
            return

        def _reply(self, code: int, body: bytes = b"", ctype: str = 'text/xml; charset="utf-8"', extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if body and self.command != "HEAD":
                self.wfile.write(body)

        def _allowed(self) -> bool:
            if lan_ok(self.client_address[0]):
                return True
            self._reply(403, b"", "text/plain")
            return False

        def do_GET(self):
            if not self._allowed():
                return
            path = self.path.split("?", 1)[0]
            if path == "/description.xml":
                return self._reply(200, _description(renderer.name, renderer.udn))
            if path.startswith("/scpd/") and path.endswith(".xml") and path[6:-4] in SERVICES:
                return self._reply(200, _scpd(path[6:-4]))
            self._reply(404, b"", "text/plain")

        do_HEAD = do_GET

        def _body(self) -> bytes | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                self.close_connection = True
                self._reply(413, b"", "text/plain")
                return None
            return self.rfile.read(length) if length else b""

        def do_POST(self):
            if not self._allowed():
                return
            body = self._body()
            if body is None:
                return
            service = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            if service not in SERVICES or not self.path.startswith("/control/"):
                return self._reply(404, b"", "text/plain")
            if b"<!DOCTYPE" in body or b"<!ENTITY" in body:
                return self._fault(401, "Invalid Action")
            try:
                root = ET.fromstring(body)
                body_el = next(el for el in root if el.tag.endswith("Body"))
                call = list(body_el)[0]
                action = call.tag.rsplit("}", 1)[-1]
                args = {el.tag.rsplit("}", 1)[-1]: (el.text or "") for el in call}
            except Exception:
                return self._fault(401, "Invalid Action")
            renderer.last_client = self.client_address[0]
            try:
                result = renderer.soap(service, action, args)
            except SoapError as err:
                return self._fault(err.code, err.text)
            except Exception as exc:
                renderer.log(f"phone music {action} failed: {type(exc).__name__}: {exc}")
                return self._fault(501, "Action Failed")
            out = "".join(f"<{k}>{escape(str(v), quote=False)}</{k}>" for k, v in result.items())
            st = SERVICES[service]
            xml = ('<?xml version="1.0" encoding="utf-8"?>'
                   '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                   's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                   f'<u:{action}Response xmlns:u="{st}">{out}</u:{action}Response></s:Body></s:Envelope>')
            self._reply(200, xml.encode(), extra={"EXT": ""})

        def _fault(self, code: int, text: str):
            xml = ('<?xml version="1.0" encoding="utf-8"?>'
                   '<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                   's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body><s:Fault>'
                   "<faultcode>s:Client</faultcode><faultstring>UPnPError</faultstring><detail>"
                   '<UPnPError xmlns="urn:schemas-upnp-org:control-1-0">'
                   f"<errorCode>{code}</errorCode><errorDescription>{escape(text)}</errorDescription>"
                   "</UPnPError></detail></s:Fault></s:Body></s:Envelope>")
            self._reply(500, xml.encode())

        def _timeout(self) -> int:
            raw = self.headers.get("TIMEOUT", "Second-1800")
            try:
                return max(60, min(int(raw.split("-", 1)[1]), 7200))
            except (IndexError, ValueError):
                return 1800

        def do_SUBSCRIBE(self):
            if not self._allowed():
                return
            if self._body() is None:
                return
            service = self.path.split("?", 1)[0].rsplit("/", 1)[-1]
            if service not in SERVICES:
                return self._reply(404, b"", "text/plain")
            timeout = self._timeout()
            sid = self.headers.get("SID")
            if sid:
                if not renderer.subs.renew(sid, timeout):
                    return self._reply(412, b"", "text/plain")
            else:
                urls = [u.strip("<> ") for u in self.headers.get("CALLBACK", "").split(">") if u.strip("<> ")]
                # Only send events to devices on this network.
                urls = [u for u in urls if u.startswith("http://")
                        and lan_ok(urllib.parse.urlsplit(u).hostname or "")][:3]
                if not urls or self.headers.get("NT") != "upnp:event":
                    return self._reply(412, b"", "text/plain")
                sid = renderer.subs.add(service, urls, timeout)
                # The first event goes out after the client has the SID.
                threading.Timer(0.3, lambda: renderer.subs.send(
                    service, renderer.event_body(service), only=sid)).start()
            self._reply(200, b"", "text/plain", {"SID": sid, "TIMEOUT": f"Second-{timeout}",
                                                 "SERVER": "Linux/1.0 UPnP/1.0 PhoneMusic/1.0"})

        def do_UNSUBSCRIBE(self):
            if not self._allowed():
                return
            if self._body() is None:
                return
            renderer.subs.remove(self.headers.get("SID", ""))
            self._reply(200, b"", "text/plain")

    return Handler
