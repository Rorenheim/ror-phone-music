# Third-party notices

Ror Phone Music's own code is under the BSD 3-Clause License (see `LICENSE`).
This file lists everything else it contains, uses, or downloads.

## Included in this repository

### @decky/api loader connection code (LGPL-2.1)

The first lines of `dist/index.js` (the `manifest`, `API_VERSION`,
`internalAPIConnection`, `callable` and `definePlugin` setup) are adapted from
the build output of [`@decky/api`](https://github.com/SteamDeckHomebrew/decky-frontend-lib)
by the Steam Deck Homebrew team, licensed under the
GNU Lesser General Public License v2.1. The full text is in
`LICENSES/LGPL-2.1.txt`. That part is kept in plain, unminified source, so
it can be changed or replaced.

## Used at runtime, not included

These are provided by the system or by Decky Loader. This repository does not
copy or redistribute them.

| Component | Used for | License | Source |
|---|---|---|---|
| Decky Loader | Runs the plugin, provides its Python runtime | GPL-2.0 | https://github.com/SteamDeckHomebrew/decky-loader |
| `@decky/ui` (`window.DFL`) | Quick Access menu components, supplied by Decky Loader | LGPL-2.1 | https://github.com/SteamDeckHomebrew/decky-frontend-lib |
| React (`window.SP_REACT`) | UI, supplied by the Steam client | MIT | https://github.com/facebook/react |
| Python standard library | Backend | PSF License | https://www.python.org |
| FFmpeg (`ffplay`, `ffmpeg`, `ffprobe`) | Decoding and playing streams, run as separate programs | LGPL-2.1+ or GPL-2.0+/GPL-3.0, depending on the build | https://ffmpeg.org |
| PipeWire (`pw-cat`) and `pactl` | Audio output and per-stream volume, run as separate programs | MIT / LGPL-2.1+ | https://pipewire.org |

## Downloaded at first run on some systems

If the system has no `ffplay`, which is the case on SteamOS, the plugin
downloads two static FFmpeg programs once into
`~/.local/share/ror-phone-music/bin`, directly from:

- https://github.com/eugeneware/ffmpeg-static/releases/tag/b6.1.1
  (`ffmpeg-linux-x64`, `ffprobe-linux-x64`)

These are FFmpeg 7.0.2 static builds by John Van Sickle
(https://johnvansickle.com/ffmpeg/), licensed under the
**GNU General Public License v3.0**. They include GPL components such as
libx264 and libx265. The license text and build details are published with
the release (`linux-x64.LICENSE`, `linux-x64.README`), and FFmpeg's source
code is at https://ffmpeg.org/download.html.

The plugin checks each file against a fixed SHA-256 checksum before using
it. It runs them only as separate programs and does not link to them.

## Protocols

The receiver implements the UPnP Device Architecture and the UPnP AV
MediaRenderer, AVTransport, RenderingControl and ConnectionManager service
specifications, published by the Open Connectivity Foundation. No code from
other UPnP implementations is included.

## Trademarks

UPnP is a trademark of the Open Connectivity Foundation. DLNA is a trademark
of the Digital Living Network Alliance. Google Cast, Chromecast, Android and
YouTube are trademarks of Google LLC. Spotify is a trademark of Spotify AB.
AirPlay is a trademark of Apple Inc. Steam and Steam Deck are trademarks of
Valve Corporation. BubbleUPnP is a product of Bubblesoft. All other names
belong to their owners.

This project is not affiliated with, endorsed by, or certified by any of
them. In particular, it is not a DLNA Certified device and does not
implement Google Cast.
