"use strict";

// Bit order must match BUTTONS in xboxvirt/protocol.py.
const BUTTONS = ["A", "B", "X", "Y", "LB", "RB", "BACK", "START", "GUIDE",
                 "LS", "RS", "UP", "DOWN", "LEFT", "RIGHT"];
const BIT = Object.fromEntries(BUTTONS.map((name, i) => [name, 1 << i]));

const $ = (id) => document.getElementById(id);
const store = {
  get(key, fallback) {
    try { const v = localStorage.getItem("xboxvirt." + key); return v === null ? fallback : JSON.parse(v); }
    catch (e) { return fallback; }
  },
  set(key, value) { try { localStorage.setItem("xboxvirt." + key, JSON.stringify(value)); } catch (e) {} },
};

const settings = {
  tilt: store.get("tilt", false),
  tiltRange: store.get("tiltRange", 30),
  tiltInvert: store.get("tiltInvert", false),
  tiltZero: store.get("tiltZero", 0),
  float: store.get("float", false),
  haptics: store.get("haptics", true),
  rumble: store.get("rumble", true),
  dead: store.get("dead", 8),
};

// ---------------------------------------------------------------- pairing

function takeTokenFromUrl() {
  const hash = new URLSearchParams(location.hash.slice(1));
  const t = hash.get("t");
  if (t) {
    store.set("token", t);
    history.replaceState(null, "", location.pathname);  // keep the secret out of history
  }
  return store.get("token", null);
}

let clientId = store.get("client", null);
if (!clientId) {
  clientId = Math.random().toString(36).slice(2) + Date.now().toString(36);
  store.set("client", clientId);
}

// ---------------------------------------------------------------- state

const state = { b: 0, lx: 0, ly: 0, rx: 0, ry: 0, lt: 0, rt: 0 };
let tiltX = 0;
let dirty = true;
let ws = null;
let secret = takeTokenFromUrl();
let retryDelay = 500;
let connected = false;
let pingSent = 0;

function setStatus(text) { $("status-text").textContent = text; }

function showConnect(text, askPin) {
  $("pad").hidden = true;
  $("connect").hidden = false;
  $("play").hidden = true;
  $("pin-form").hidden = !askPin;
  setStatus(text);
  if (askPin) $("pin").focus();
}

// ---------------------------------------------------------------- socket

function connect() {
  if (!secret) { showConnect("Scan the QR code on your PC, or type its code.", true); return; }
  const url = (location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws";
  setStatus("Connecting…");
  const sock = new WebSocket(url);
  ws = sock;
  sock.onopen = () => sock.send(JSON.stringify({ t: "hello", token: secret, client: clientId }));
  sock.onmessage = (ev) => {
    let msg;
    try { msg = JSON.parse(ev.data); } catch (e) { return; }
    if (msg.t === "welcome") {
      connected = true;
      retryDelay = 500;
      $("player").textContent = "P" + msg.player;
      if (msg.token) { secret = msg.token; store.set("token", msg.token); }
      if ($("pad").hidden) {
        $("pin-form").hidden = true;
        $("play").hidden = false;
        setStatus("Paired as player " + msg.player + ".");
      }
      dirty = true;
      keepAwake();
    } else if (msg.t === "denied") {
      sock.denied = msg.reason || "Refused";
    } else if (msg.t === "rumble") {
      rumble(msg.strong, msg.weak, msg.ms);
    } else if (msg.t === "pong") {
      $("ping").textContent = Math.round(performance.now() - pingSent) + " ms";
    }
  };
  sock.onclose = () => {
    if (ws !== sock) return;
    connected = false;
    ws = null;
    if (sock.denied) {
      if (/code/i.test(sock.denied) && !/many/i.test(sock.denied)) {
        store.set("token", null);
        secret = null;
      }
      showConnect(sock.denied + ".", !secret);
      if (secret) setTimeout(connect, 5000);
      return;
    }
    $("ping").textContent = "offline";
    if ($("pad").hidden) setStatus("Can't reach your PC. Is xboxvirt running? Retrying…");
    setTimeout(connect, retryDelay);
    retryDelay = Math.min(retryDelay * 2, 5000);
  };
}

function send(obj) {
  if (ws && connected && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
}

function flush() {
  if (dirty && connected) {
    const lx = stickL.active || !settings.tilt ? state.lx : tiltX;
    send({ t: "s", b: state.b, lx: round(lx), ly: round(state.ly),
           rx: round(state.rx), ry: round(state.ry), lt: state.lt, rt: state.rt });
    dirty = false;
  }
  requestAnimationFrame(flush);
}
const round = (v) => Math.round(v * 1000) / 1000;

setInterval(() => {
  if (connected) { pingSent = performance.now(); send({ t: "ping", id: 1 }); }
}, 2000);

document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    releaseAll();
    send({ t: "release" });
  } else {
    keepAwake();
    if (!ws) connect();
  }
});

// ---------------------------------------------------------------- feedback

let rumbleTimer = null;
function rumble(strong, weak, ms) {
  if (!settings.rumble || !navigator.vibrate) return;
  clearInterval(rumbleTimer);
  const level = Math.max(strong || 0, (weak || 0) * 0.6);
  if (!ms || level < 0.05) { navigator.vibrate(0); return; }
  // Phones can only buzz on/off, so fake strength with a short on/off pattern.
  const on = Math.max(4, Math.round(20 * level)), off = 20 - Math.min(20, on);
  const total = Math.min(ms, 5000);
  const pattern = [];
  for (let t = 0; t < total; t += on + off) { pattern.push(on, off); }
  navigator.vibrate(off <= 0 ? total : pattern);
}

function tap() {
  if (settings.haptics && navigator.vibrate) navigator.vibrate(8);
}

let wakeLock = null;
async function keepAwake() {
  try {
    if ("wakeLock" in navigator && !wakeLock && !$("pad").hidden) {
      wakeLock = await navigator.wakeLock.request("screen");
      wakeLock.addEventListener("release", () => { wakeLock = null; });
    }
  } catch (e) { /* not allowed: fine */ }
}

// ---------------------------------------------------------------- sticks

class Stick {
  constructor(zone, side) {
    this.zone = zone;
    this.side = side;
    this.base = zone.querySelector(".stick-base");
    this.knob = zone.querySelector(".stick-knob");
    this.touch = null;
    this.cx = 0; this.cy = 0;
    this.active = false;
  }
  start(t) {
    this.touch = t.identifier;
    this.active = true;
    this.zone.classList.add("active");
    const z = this.zone.getBoundingClientRect();
    if (settings.float) {
      this.base.style.left = (t.clientX - z.left) + "px";
      this.base.style.top = (t.clientY - z.top) + "px";
    }
    const b = this.base.getBoundingClientRect();
    this.cx = b.left + b.width / 2;
    this.cy = b.top + b.height / 2;
    this.radius = b.width / 2;
    this.move(t);
  }
  move(t) {
    let dx = (t.clientX - this.cx) / this.radius;
    let dy = (t.clientY - this.cy) / this.radius;
    const len = Math.hypot(dx, dy);
    if (len > 1) { dx /= len; dy /= len; }
    this.knob.style.transform = `translate(${dx * this.radius * 0.6}px, ${dy * this.radius * 0.6}px)`;
    // radial dead zone, rescaled so movement starts smoothly at its edge
    const dead = settings.dead / 100, m = Math.min(1, len);
    const f = m <= dead ? 0 : (m - dead) / (1 - dead) / m;
    this.set(dx * f, dy * f);
  }
  end() {
    this.touch = null;
    this.active = false;
    this.zone.classList.remove("active");
    this.knob.style.transform = "";
    if (settings.float) { this.base.style.left = ""; this.base.style.top = ""; }
    this.set(0, 0);
  }
  set(x, y) {
    const k = this.side;
    if (state[k + "x"] !== x || state[k + "y"] !== y) {
      state[k + "x"] = x; state[k + "y"] = y; dirty = true;
    }
  }
}
const stickL = new Stick($("zone-l"), "l");
const stickR = new Stick($("zone-r"), "r");
const sticks = [stickL, stickR];

// ---------------------------------------------------------------- touches

const buttonEls = Array.from(document.querySelectorAll("[data-btn]"));
let held = new Set();

function buttonAt(x, y) {
  const el = document.elementFromPoint(x, y);
  const btn = el && el.closest("[data-btn]");
  return btn ? btn.dataset.btn : null;
}

function updateButtons(touches) {
  const now = new Set();
  for (const t of touches) {
    if (sticks.some((s) => s.touch === t.identifier)) continue;
    const name = buttonAt(t.clientX, t.clientY);
    if (name) now.add(name);
  }
  let b = 0, lt = 0, rt = 0;
  for (const name of now) {
    if (name === "LT") lt = 1;
    else if (name === "RT") rt = 1;
    else b |= BIT[name];
  }
  for (const name of now) if (!held.has(name)) { tap(); break; }
  for (const el of buttonEls) el.classList.toggle("on", now.has(el.dataset.btn));
  held = now;
  if (b !== state.b || lt !== state.lt || rt !== state.rt) {
    state.b = b; state.lt = lt; state.rt = rt; dirty = true;
  }
}

function onTouch(ev) {
  if (!$("settings").open) ev.preventDefault();
  if (ev.type === "touchstart") {
    for (const t of ev.changedTouches) {
      const el = document.elementFromPoint(t.clientX, t.clientY);
      if (el && el.closest("[data-btn]")) continue;  // buttons beat stick zones
      const zone = el && el.closest("[data-stick]");
      const stick = zone && sticks.find((s) => s.zone === zone);
      if (stick && stick.touch === null) stick.start(t);
    }
  } else if (ev.type === "touchmove") {
    for (const t of ev.changedTouches) {
      const stick = sticks.find((s) => s.touch === t.identifier);
      if (stick) stick.move(t);
    }
  } else {
    for (const t of ev.changedTouches) {
      const stick = sticks.find((s) => s.touch === t.identifier);
      if (stick) stick.end();
    }
  }
  updateButtons(ev.touches);
}

const padEl = $("pad");
for (const type of ["touchstart", "touchmove", "touchend", "touchcancel"]) {
  padEl.addEventListener(type, onTouch, { passive: false });
}
padEl.addEventListener("contextmenu", (e) => e.preventDefault());
// iOS Safari: stop pinch-zoom and double-tap zoom while playing.
for (const type of ["gesturestart", "gesturechange", "dblclick"]) {
  document.addEventListener(type, (e) => { if (!$("pad").hidden) e.preventDefault(); }, { passive: false });
}

// Mouse support, handy for testing on the PC itself.
let mouseDown = false;
padEl.addEventListener("mousedown", (e) => { mouseDown = true; onMouse(e, "touchstart"); });
window.addEventListener("mousemove", (e) => { if (mouseDown) onMouse(e, "touchmove"); });
window.addEventListener("mouseup", (e) => { if (mouseDown) { mouseDown = false; onMouse(e, "touchend"); } });
function onMouse(e, type) {
  if (e.target.closest && e.target.closest("dialog, .hud")) return;
  const t = { identifier: "mouse", clientX: e.clientX, clientY: e.clientY };
  onTouch({ type, changedTouches: [t], touches: type === "touchend" ? [] : [t], preventDefault() {} });
}

function releaseAll() {
  for (const s of sticks) if (s.active) s.end();
  updateButtons([]);
  tiltX = 0;
  dirty = true;
}

// ---------------------------------------------------------------- tilt

let lastBeta = 0;
function orientationAngle() {
  if (screen.orientation && typeof screen.orientation.angle === "number") return screen.orientation.angle;
  return typeof window.orientation === "number" ? window.orientation : 90;
}
window.addEventListener("deviceorientation", (e) => {
  if (e.beta === null) return;
  // Held sideways, turning the phone like a wheel changes beta.
  lastBeta = e.beta;
  if (!settings.tilt) return;
  let angle = e.beta - settings.tiltZero;
  if (orientationAngle() === 270 || orientationAngle() === -90) angle = -angle;
  if (settings.tiltInvert) angle = -angle;
  const v = Math.max(-1, Math.min(1, angle / settings.tiltRange));
  const x = Math.abs(v) < 0.03 ? 0 : v;
  if (Math.abs(x - tiltX) > 0.002) { tiltX = x; dirty = true; }
});

async function enableMotion() {
  // iOS asks for permission; Android does not.
  if (typeof DeviceOrientationEvent !== "undefined" &&
      typeof DeviceOrientationEvent.requestPermission === "function") {
    try { await DeviceOrientationEvent.requestPermission(); } catch (e) {}
  }
}

// ---------------------------------------------------------------- settings UI

function bindSettings() {
  const pairs = [["opt-tilt", "tilt"], ["opt-tilt-invert", "tiltInvert"], ["opt-float", "float"],
                 ["opt-haptics", "haptics"], ["opt-rumble", "rumble"]];
  for (const [id, key] of pairs) {
    const el = $(id);
    el.checked = settings[key];
    el.addEventListener("change", () => {
      settings[key] = el.checked; store.set(key, el.checked);
      if (key === "tilt") { if (el.checked) enableMotion(); tiltX = 0; dirty = true; }
    });
  }
  const ranges = [["opt-tilt-range", "tiltRange", "tilt-range-out"], ["opt-dead", "dead", "dead-out"]];
  for (const [id, key, out] of ranges) {
    const el = $(id);
    el.value = settings[key];
    $(out).textContent = settings[key];
    el.addEventListener("input", () => {
      settings[key] = Number(el.value); store.set(key, settings[key]); $(out).textContent = el.value;
    });
  }
  $("calibrate").addEventListener("click", () => {
    settings.tiltZero = lastBeta; store.set("tiltZero", lastBeta); tap();
  });
  $("fullscreen").addEventListener("click", goFullscreen);
  $("unpair").addEventListener("click", () => {
    store.set("token", null); secret = null;
    $("settings").close();
    if (ws) ws.close();
    showConnect("Unpaired. Scan the QR code or type the code to pair again.", true);
  });
  $("settings-btn").addEventListener("click", openSettings);
  $("settings-btn").addEventListener("touchstart", (e) => e.stopPropagation(), { passive: true });
  $("settings-btn").addEventListener("touchend", (e) => {
    e.stopPropagation(); e.preventDefault(); openSettings();
  });
}

function openSettings() {
  releaseAll();
  if (!$("settings").open) $("settings").showModal();
}

async function goFullscreen() {
  try {
    if (!document.fullscreenElement && document.documentElement.requestFullscreen) {
      await document.documentElement.requestFullscreen({ navigationUI: "hide" });
    }
    if (screen.orientation && screen.orientation.lock) await screen.orientation.lock("landscape");
  } catch (e) { /* not supported here: the rotate hint still works */ }
}

// ---------------------------------------------------------------- start

$("pin-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const pin = $("pin").value.trim();
  if (!/^\d{6}$/.test(pin)) return;
  secret = pin;
  if (ws) ws.close();
  connect();
});

$("play").addEventListener("click", async () => {
  // iOS only shows the motion permission prompt straight from a tap, so ask
  // before anything else is awaited.
  const motion = settings.tilt ? enableMotion() : null;
  await goFullscreen();
  if (motion) await motion;
  $("connect").hidden = true;
  $("pad").hidden = false;
  keepAwake();
  dirty = true;
});

// Phones without vibration (iPhone): hide the vibration options.
if (!("vibrate" in navigator)) {
  for (const id of ["opt-haptics", "opt-rumble"]) $(id).closest("label").hidden = true;
}
// No Fullscreen API on iPhone: Add to Home Screen gives fullscreen instead.
if (!document.documentElement.requestFullscreen) $("fullscreen").hidden = true;

bindSettings();
connect();
requestAnimationFrame(flush);
