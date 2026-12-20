# Ror Phone Music

A [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin that
turns your PC or Steam Deck into a Wi-Fi music receiver. Cast music from your
Android phone and it plays on the PC. You control it from the Quick Access menu.

It shows up on your network as a UPnP / DLNA media renderer, so any app that
can cast to DLNA devices can use it.

## Features

- Shows up on Wi-Fi automatically (UPnP discovery).
- Now Playing: cover art, title, artist, album, progress.
- Play / Pause, Stop and volume, from the phone or the Quick Access menu.
- Gapless "next track" when the phone app supports it.
- Works in Game Mode and on the desktop.
- Pure Python backend, no extra packages to install.

## Using it

1. Put the phone on the same Wi-Fi as the PC.
2. Install a casting app on the phone, for example **BubbleUPnP** for music
   stored on the phone.
3. In the app, pick **"&lt;your PC name&gt; (Phone Music)"** as the player or
   renderer and play something.

To send sound from *any* app, use an Android app that captures phone audio
and casts it to DLNA renderers.

### What it does not do

- **Google Cast / Chromecast.** Google Cast receivers must hold a
  Google-signed device certificate, so no software receiver on a PC can work
  with the Cast button in Android apps. This plugin does not try to.
- **Spotify Connect** and **AirPlay** are not built in.

## Installing

The plugin is not on the Decky Plugin Store. Install it manually:

**From a release zip:** in Decky, open *Settings → Developer*, turn on
Developer Mode, then use *Install Plugin from URL* with the zip link from the
[Releases](../../releases) page.

**From source:**

```sh
git clone https://github.com/Rorenheim/ror-phone-music
cd ror-phone-music
./install.sh   # copies into ~/homebrew/plugins and restarts Decky (asks for sudo)
```

### Requirements

- Decky Loader (API version 1 or later).
- `ffplay` (FFmpeg) and PipeWire. Most desktop distributions ship both. If
  `ffplay` is missing, as on SteamOS, the plugin downloads static
  `ffmpeg`/`ffprobe` builds (about 160 MB) once on first run. See
  [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Network: TCP port 49494 (or the next free one) and UDP 1900 for discovery.

## Security

- The receiver only accepts requests from private-network (LAN) addresses.
- It only plays `http://` and `https://` streams. FFmpeg is limited to
  network protocols, so a stream cannot make it open local files.
- Event callbacks are only sent to LAN addresses.
- Anyone on your Wi-Fi can play audio on the PC while the receiver is on.
  Turn it off from the Quick Access menu when you don't want that.

## How this was made

Most of this code was written with the help of an AI assistant (Claude by
Anthropic) and was tested by the author on a desktop Linux PC. That is also why it is
not submitted to the Decky Plugin Store, whose rules exclude plugins written
mainly with generative AI.

## License

BSD 3-Clause, see [LICENSE](LICENSE). Some parts are under other licenses;
see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
[LICENSES/](LICENSES/).

This project is not affiliated with Valve, Google, the Open Connectivity
Foundation, the Digital Living Network Alliance or the Decky Loader team.
