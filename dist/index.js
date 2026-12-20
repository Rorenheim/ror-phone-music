const manifest = {"name": "Ror Phone Music"};
const API_VERSION = 2;
const internalAPIConnection = window.__DECKY_SECRET_INTERNALS_DO_NOT_USE_OR_YOU_WILL_BE_FIRED_deckyLoaderAPIInit;
if (!internalAPIConnection) {
  throw new Error("[@decky/api]: Failed to connect to the loader as the loader API was not initialized.");
}
let api;
try {
  api = internalAPIConnection.connect(API_VERSION, manifest.name);
} catch (error) {
  api = internalAPIConnection.connect(1, manifest.name);
}
const callable = api.callable;
const definePlugin = (fn) => (...args) => fn(...args);
const { ButtonItem, PanelSection, PanelSectionRow, SliderField, ToggleField, staticClasses } = window.DFL;
const { Component, createElement, useEffect, useRef, useState } = window.SP_REACT;

const getState = callable("get_state");
const playPause = callable("play_pause");
const stopPlayback = callable("stop");
const setVolume = callable("set_volume");
const setEnabled = callable("set_enabled");
const titleClass = staticClasses && staticClasses.Title ? staticClasses.Title : "";
let poll = 0;

class Boundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error: error instanceof Error ? error.message : String(error) };
  }
  render() {
    if (this.state.error) {
      return createElement(PanelSection, { title: "Ror Phone Music" },
        createElement(PanelSectionRow, null, createElement("div", null, "Ror Phone Music hit an error and stopped. Decky is still running.")),
        createElement(PanelSectionRow, null, createElement("div", null, this.state.error)));
    }
    return this.props.children;
  }
}

function Icon() {
  return createElement("svg", { viewBox: "0 0 24 24", width: "1em", height: "1em", fill: "currentColor" },
    createElement("path", { d: "M12 3v10.55A4 4 0 1 0 14 17V7h4V3h-6z" }));
}

function block(text, style) {
  return createElement(PanelSectionRow, null,
    createElement("div", { style: Object.assign({ fontSize: "13px", lineHeight: "1.4", padding: "2px 0" }, style || {}) }, text));
}

function clock(seconds) {
  if (typeof seconds !== "number" || !isFinite(seconds) || seconds < 0) return "";
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, "0");
  return h ? h + ":" + String(m).padStart(2, "0") + ":" + sec : m + ":" + sec;
}

const STATE_TEXT = {
  PLAYING: "Playing",
  PAUSED_PLAYBACK: "Paused",
  STOPPED: "Stopped",
  TRANSITIONING: "Loading",
  NO_MEDIA_PRESENT: "Waiting for your phone",
};

function Content() {
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [artFailed, setArtFailed] = useState("");
  const dragging = useRef(0);

  useEffect(() => {
    let alive = true;
    const run = async () => {
      try {
        const next = await getState();
        if (alive && Date.now() > dragging.current) setResult(next);
      } catch (error) {
        console.error("Ror Phone Music", error);
      }
    };
    run();
    poll = window.setInterval(run, 1000);
    return () => {
      alive = false;
      window.clearInterval(poll);
      poll = 0;
    };
  }, []);

  const runAction = async (work) => {
    if (busy) return;
    setBusy(true);
    try {
      const next = await work();
      if (next) setResult(next);
    } catch (error) {
      console.error("Ror Phone Music", error);
    } finally {
      setBusy(false);
    }
  };

  const data = result && result.ok ? result.data : null;
  const rows = [];
  if (!result) rows.push(block("Starting the receiver."));
  else if (!result.ok) rows.push(block(result.error || "Ror Phone Music is unavailable. Decky is still running."));

  if (data) {
    rows.push(createElement(ToggleField, {
      label: "Receiver",
      description: data.running ? (data.address ? "Visible on Wi-Fi as \u201c" + data.name + "\u201d" : "Waiting for Wi-Fi") : "Phones cannot see this PC",
      checked: !!data.enabled,
      disabled: busy,
      onChange: (on) => runAction(() => setEnabled(on)),
    }));
    if (data.error) rows.push(block(data.error));
  }

  const nowRows = [];
  if (data && data.running) {
    const p = data.player || {};
    const state = STATE_TEXT[p.state] || p.state || "";
    if (p.uri) {
      if (p.art && artFailed !== p.art) {
        nowRows.push(createElement(PanelSectionRow, null,
          createElement("div", { style: { display: "flex", justifyContent: "center", padding: "4px 0" } },
            createElement("img", {
              src: p.art,
              width: 160,
              height: 160,
              draggable: false,
              style: { objectFit: "cover", borderRadius: "4px" },
              onError: () => setArtFailed(p.art),
            }))));
      }
      nowRows.push(block(p.title || "Untitled", { fontWeight: "bold", fontSize: "15px", overflowWrap: "anywhere" }));
      const sub = [p.artist, p.album].filter(Boolean).join(" \u2014 ");
      if (sub) nowRows.push(block(sub, { opacity: 0.8, overflowWrap: "anywhere" }));
      const time = clock(p.position) + (p.duration ? " / " + clock(p.duration) : "");
      nowRows.push(block(state + (time ? "  \u00b7  " + time : "")));
      if (p.duration) {
        const pct = Math.max(0, Math.min(100, (p.position / p.duration) * 100));
        nowRows.push(createElement(PanelSectionRow, null,
          createElement("div", { style: { height: "4px", background: "rgba(255,255,255,0.15)", borderRadius: "2px", margin: "4px 0" } },
            createElement("div", { style: { width: pct + "%", height: "100%", background: "#1a9fff", borderRadius: "2px" } }))));
      }
      if (p.error) nowRows.push(block("The phone's stream did not play: " + p.error));
      nowRows.push(createElement(ButtonItem, {
        layout: "below",
        disabled: busy || p.state === "NO_MEDIA_PRESENT",
        onClick: () => runAction(() => playPause()),
      }, p.state === "PLAYING" ? "Pause" : "Play"));
      nowRows.push(createElement(ButtonItem, {
        layout: "below",
        disabled: busy || p.state === "STOPPED",
        onClick: () => runAction(() => stopPlayback()),
      }, "Stop"));
    } else {
      nowRows.push(block(state));
    }
    nowRows.push(createElement(SliderField, {
      label: "Volume",
      value: typeof p.volume === "number" ? p.volume : 60,
      min: 0,
      max: 100,
      step: 5,
      showValue: true,
      onChange: (value) => {
        dragging.current = Date.now() + 1500;
        setVolume(value).then((next) => { if (next) setResult(next); }).catch((error) => console.error("Ror Phone Music", error));
      },
    }));
  }

  const helpRows = [];
  if (data && data.running) {
    helpRows.push(block("1. Put the phone on the same Wi-Fi as this PC."));
    helpRows.push(block("2. In a casting app (for example BubbleUPnP), open the player or renderer list and pick \u201c" + data.name + "\u201d."));
    helpRows.push(block("3. Play a song. To send sound from any app, use an audio-casting app that supports DLNA."));
    if (data.address) helpRows.push(block("Address: " + data.address, { opacity: 0.7, userSelect: "text" }));
    if (data.ssdp_error) helpRows.push(block(data.ssdp_error, { opacity: 0.7 }));
  }

  return createElement("div", null,
    createElement(PanelSection, { title: "Receiver" }, rows),
    nowRows.length ? createElement(PanelSection, { title: "Now playing" }, nowRows) : null,
    helpRows.length ? createElement(PanelSection, { title: "How to cast" }, helpRows) : null);
}

let plugin;
try {
  plugin = definePlugin(() => ({
    name: "Ror Phone Music",
    titleView: createElement("div", { className: titleClass }, "Ror Phone Music"),
    content: createElement(Boundary, null, createElement(Content)),
    icon: createElement(Icon),
    onDismount() {
      try {
        if (poll) window.clearInterval(poll);
        poll = 0;
      } catch (error) {
        console.error("Ror Phone Music unload", error);
      }
    },
  }));
} catch (error) {
  console.error("Ror Phone Music failed to start", error);
  plugin = definePlugin(() => ({
    name: "Ror Phone Music",
    content: createElement("div", null, "Ror Phone Music failed to start. Decky is still running."),
    icon: createElement(Icon),
    onDismount() {},
  }));
}

export default plugin;
