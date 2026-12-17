// Loud alerts on every page: popup, sound, flashing tab title and desktop notification.
import { h } from "./ui.js";
import { fresh, headline, quietened } from "./alert_logic.js";
import { chime, REPEAT_MS, BELL_GAP_MS } from "./chime.js";

const $ = (id) => document.getElementById(id);
let audio = null, seen = 0, key = null, server = [], newest = 0, quiet = [];
let lastSound = 0, bells = 0, announced = new Set(), signature = "";
const local = new Map();                   // alarms the screen raises by itself

// ----- sound: browsers allow it only after you have clicked or typed on the page -----

export const soundReady = () => audio?.state === "running";

function unlock() {
  audio ??= new AudioContext();
  if (audio.state !== "running") audio.resume().then(render);
}
for (const type of ["pointerdown", "keydown"]) window.addEventListener(type, unlock, { capture: true });

function ring() {
  if (!soundReady()) return false;
  chime(audio, audio.currentTime);
  return true;
}

// ----- desktop notification, only if you allowed it in Settings -----

export const desktopState = () => "Notification" in window ? Notification.permission : "unsupported";
export const askDesktop = () => "Notification" in window ? Notification.requestPermission() : Promise.resolve("unsupported");

function notify(item) {
  if (desktopState() !== "granted") return;
  try {
    new Notification(`AlgoTrade: ${headline([item]).title}`, { body: item.text, requireInteraction: true });
  } catch { /* some browsers allow these only from a background service */ }
}

// ----- what is waiting to be acknowledged -----

const waiting = () => [...server, ...[...local.values()].filter((a) => !a.acknowledged)];

export function takeAlerts(state) {
  const next = `algotrade.seen.${state.source.kind}.${state.source.id ?? ""}`;
  if (next !== key) {                      // another account has its own list
    key = next;
    seen = Number(localStorage.getItem(key) ?? 0);
  }
  quiet = JSON.parse(localStorage.getItem(`${key}.quiet`) ?? "[]");
  const all = state.alerts ?? [];
  newest = Math.max(0, ...all.map((a) => a.id));
  if (state.connected && newest < seen) seen = 0;       // the saved data was started afresh
  server = fresh(all, seen, state.now, quiet);
  render();
}

export function raise(name, kind, text, action = null) {
  if (local.has(name)) return;
  local.set(name, { id: Infinity, name, kind, text, action, ts: Date.now() / 1000 });
  render();
}

export function settle(name) {
  if (local.delete(name)) render();
}

function acknowledge() {
  seen = Math.max(seen, newest);
  quiet = quietened(server, quiet);
  if (key) {
    localStorage.setItem(key, String(seen));
    localStorage.setItem(`${key}.quiet`, JSON.stringify(quiet));
  }
  server = [];
  for (const item of local.values()) item.acknowledged = true;
  render();
}

const clock = (seconds) => new Date(seconds * 1000).toLocaleTimeString("en-IN", { hour12: false });

function render() {
  const panel = $("alarm"), list = waiting();
  $("sound").classList.toggle("hidden", soundReady());
  const next = JSON.stringify([list.map((a) => [a.name ?? a.id, a.text]), soundReady()]);
  if (next === signature) return;
  signature = next;
  panel.classList.toggle("hidden", !list.length);
  if (!list.length) {
    document.title = "AlgoTrade";
    return;
  }
  const { title, tone, loud } = headline(list);
  const action = list.find((a) => a.action)?.action;
  panel.className = `alarm ${tone}`;
  const parts = [h("h2", {}, title),
    h("ul", {}, [...list].sort((a, b) => b.ts - a.ts)           // newest first
      .map((a) => h("li", {}, h("time", { class: "num" }, clock(a.ts)), h("span", {}, a.text)))),
    soundReady() || !loud ? null : h("p", {}, "The browser has blocked the sound. Click anywhere to hear alerts."),
    h("div", { class: "row" }, action ? h("button", { class: "btn primary", onclick: action.run }, action.label)
      : [h("button", { class: "btn", onclick: () => { location.hash = "#combos"; } }, "Open My Combos"),
        h("button", { class: "btn primary", onclick: acknowledge }, "I have seen this")])];
  panel.replaceChildren(...parts.filter(Boolean));
  for (const item of list) {
    const mark = `${key}:${item.name ?? item.id}`;
    if (announced.has(mark)) continue;
    announced.add(mark);
    notify(item);
    lastSound = 0;                          // if it is a loud one, sound at once
    if (item.kind === "feed") bells = 0;    // the WebSocket bell rings its few seconds afresh
  }
}

// Called a few times a second: repeats the sound and flashes the tab title until acknowledged.
// The WebSocket alarm is the exception: its bell rings 5 seconds and stops, the popup stays.
export function pulseAlerts() {
  const list = waiting();
  render();
  if (!list.length) return;
  const { title, loud, bell } = headline(list);
  document.title = loud && Math.floor(Date.now() / 1000) % 2 ? `🔴 ${title}` : "AlgoTrade";
  if (!loud || (bell != null && bells >= bell)) return;           // a bell stops by itself after its seconds
  if (Date.now() - lastSound >= (bell == null ? REPEAT_MS : BELL_GAP_MS) && ring()) {
    lastSound = Date.now();
    bells += 1;
  }
}

export function testAlarm() {
  local.delete("test");
  announced.delete(`${key}:test`);
  raise("test", "test", "This is a test alarm. A real one stays and repeats until you press “I have seen this”.");
}
