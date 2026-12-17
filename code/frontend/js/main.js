import { getSession, getState, post } from "./api.js";
import { h, price, setText, toast } from "./ui.js";
import { applyTheme, savedTheme } from "./theme.js";
import { takeAlerts, raise, settle, pulseAlerts } from "./alerts.js";
import { positionsPage } from "./pages/positions.js";
import { combosPage } from "./pages/combos.js";
import { activityPage } from "./pages/activity.js";
import { settingsPage } from "./pages/settings.js";
import { accountsPage } from "./pages/accounts.js";
import { terminalPage } from "./pages/terminal.js";
import { showAuth } from "./pages/auth.js";

const PAGES = {
  positions: ["My Positions", positionsPage], combos: ["My Combos", combosPage],
  terminal: ["Terminal", terminalPage], activity: ["Today Activity", activityPage], accounts: ["Accounts", accountsPage],
  settings: ["Settings", settingsPage],
};
const $ = (id) => document.getElementById(id);
let page = null, latest = null;

const ctx = {
  refresh: () => refresh(),
  fail: (result) => toast(result.error ?? "Something went wrong", true),
  simulated: () => latest?.simulated ?? false,
  practice: () => latest?.source.kind === "practice",
};

const comboCount = h("span", { class: "count hidden" });
const links = new Map(Object.entries(PAGES).map(([key, [label]]) =>
  [key, h("a", { href: `#${key}` }, label, key === "combos" ? comboCount : null)]));
$("nav").append(...links.values());

function show() {
  const name = location.hash.slice(1) in PAGES ? location.hash.slice(1) : "positions";
  for (const [key, link] of links) link.className = key === name ? "on" : "";
  const root = h("div");
  $("view").replaceChildren(root);
  page = PAGES[name][1](root, ctx);
  if (latest) page.update(latest);
}

const quotes = new Map();
function change(index) {                       // today's move of an index
  const percent = (index.last - index.close) / index.close * 100;
  return { up: percent >= 0, percent: `${percent >= 0 ? "+" : "−"}${Math.abs(percent).toFixed(2)}%` };
}

function showTicker(state) {
  const empty = !state.indices.length;
  if (empty) {
    quotes.clear();
    $("ticker").replaceChildren(h("span", { class: "muted" }, "No prices to show"));
    return;
  }
  if (!quotes.size) $("ticker").replaceChildren();
  for (const index of state.indices) {
    if (!quotes.has(index.name)) {
      const value = h("b", { class: "num" }), change = h("span", { class: "num" });
      $("ticker").append(h("div", { class: "quote" }, h("small", {}, index.name), value, change));
      quotes.set(index.name, { value, change });
    }
    const quote = quotes.get(index.name), delta = change(index);
    setText(quote.value, price(index.last));
    setText(quote.change, delta.percent, `num ${delta.up ? "up" : "down"}`);
  }
}

let busy = false, sourceKey = null;
let lastGood = Date.now();                     // last time the screen got fresh data

const clockTime = (seconds) => new Date(seconds * 1000).toLocaleTimeString("en-IN", { hour12: false });

function banner(text, warn = false) {
  $("banner").classList.toggle("hidden", !text);
  $("banner").classList.toggle("warn", warn);
  setText($("banner"), text);
}

// What the website will do when a stoploss or target is reached, in words nobody can mistake.
const BANNERS = {
  readonly: () => ["Read only: rules only record what they would do. They do NOT exit your positions. Use Zerodha to exit.", true],
  practice: () => ["Practice: when a level is reached the website only pretends to exit. Nothing is sent to Zerodha. Use Zerodha to exit.", true],
  live: (state) => [`LIVE: when a stoploss or target is reached this website sends exit orders to Zerodha by itself. To stop it, ask the account holder to switch the server to Read only.`, false],
  demo: () => ["", false],
};

// The small label beside the prices: are they live, old or missing?
function feedLabel(text, tone) {
  setText($("feed"), text, `feed ${tone}`);
}

// Greys every number so an old price can never be mistaken for a live one.
const markOld = (old) => document.body.classList.toggle("stale", old);

function showFeed(state) {
  const { health, source } = state;
  const at = health.at ? clockTime(health.at) : null;
  const old = state.connected && !health.ok;
  markOld(old);
  if (!state.connected) {
    feedLabel("NOT CONNECTED", "red");
    banner(`No prices. ${health.text} Nothing is being watched.`);
  } else if (old) {
    const age = health.at ? ` (${Math.max(0, Math.round(state.now - health.at))} s ago)` : "";
    feedLabel(at ? `OLD PRICES · ${at}` : "OLD PRICES", "red");
    banner(`Prices are OLD. Last update ${at ?? "never"}${age}. ${health.text} Rules have stopped. Check Zerodha.`);
  } else if (source.kind === "practice") {
    feedLabel("MADE-UP PRICES", "amber");
    banner("");
  } else {
    if (state.window === "closed") feedLabel(`MARKET CLOSED · ${at}`, "grey");
    else if (health.text === "Backup prices") feedLabel(`BACKUP · ${at}`, "amber");
    else feedLabel(`LIVE · ${at}`, "green");
    banner(...BANNERS[state.trading ?? "readonly"](state));
  }
}

// Says plainly which data is shown and whether anything can be exited.
function showMode(state) {
  const kind = state.source.kind;
  document.body.classList.toggle("real", kind !== "practice");
  document.body.classList.toggle("viewonly", state.me.role === "view");
  document.body.classList.toggle("offline", !state.connected);
  links.get("accounts").classList.toggle("hidden", state.me.role !== "holder");
  setText($("who"), `${state.me.name} · ${{ holder: "Account holder", full: "Full control", view: "View only" }[state.me.role]}`);
  const trading = state.trading ?? "readonly";
  const [name, text, badge] = {
    practice: ["Made-up demo", "Invented positions and prices.", "Demo"],
    zerodha: {
      readonly: [`Read only · ${state.source.client_id}`, "Real Zerodha data. No order can be sent from this website.", "Read only"],
      practice: [`Practice · ${state.source.client_id}`, "Real Zerodha data. Exits are only pretended: nothing is sent.", "Practice"],
      live: [`LIVE · ${state.source.client_id}`, `Real exit orders are sent to Zerodha when a level is reached.`, "LIVE"],
    }[trading] ?? ["Read only", "", "Read only"],
    none: ["Not connected", "Add your Zerodha account on the Accounts page.", "No account"],
  }[kind];
  setText($("mode-name"), name);
  setText($("mode-text"), text);
  setText($("mode-badge"), badge, `badge ${kind === "zerodha" && trading === "live" ? "red" : "amber"}`);
  const closed = kind === "zerodha" && state.connected && state.window === "closed";
  setText($("health"), !state.health.ok ? "Not protected" : closed ? "Market closed, rules waiting"
    : kind === "practice" ? "Rules engine running" : state.health.text, `health ${state.health.ok ? "good" : "bad"}`);
  showFeed(state);
}

// If this screen itself stops updating, say so and grey everything. After a while, shout.
function watchScreen() {
  const silent = Math.round((Date.now() - lastGood) / 1000);
  if (!latest || loggedOut || silent < 4) return;
  if (silent >= 15) raise("screen", "lost", "The website has stopped answering. Rules may not be running. Check Zerodha.");
  markOld(true);
  feedLabel("SCREEN NOT UPDATING", "red");
  setText($("health"), "Not reachable", "health bad");
  banner(`Screen not updating for ${silent} s. Prices shown are OLD and rules may not be running. Check Zerodha.`);
}

// The account holder is told about new sign-ins and wrong attempts.
let lastEvent = null;
function watchSignIns(events) {
  if (!events) return;
  const newest = events[0]?.id ?? 0;
  if (lastEvent === null) {
    const wrong = events.filter((e) => !e.ok && latest.now - e.ts < 86400).length;
    if (wrong) toast(`${wrong} wrong sign-in attempt(s) today. See Accounts.`, true);
  } else {
    for (const e of events.filter((item) => item.id > lastEvent).reverse()) {
      if (!e.ok) toast(`Wrong sign-in attempt for ${e.name}: ${e.text}`, true);
      else if (e.text.includes("igned in")) toast(`New sign-in: ${e.name}`, true);
    }
  }
  lastEvent = newest;
}

let loggedOut = false, leaving = false;

// Logged out without asking (the website was restarted, or the login changed).
function lostLogin() {
  if (leaving || loggedOut) return;
  loggedOut = true;
  $("shell").classList.add("hidden");           // no positions on a logged-out screen
  settle("screen");                             // the website is answering again
  raise("login", "login", "You have been logged out (the website was restarted or the login changed). Log in again to get alerts.",
    { label: "Log in again", run: () => location.reload() });
}

async function refresh() {
  if (busy || loggedOut) return;
  busy = true;
  try {
    const state = await getState();
    if (!state) return lostLogin();
    latest = state;
    lastGood = Date.now();
    settle("screen");
    const key = JSON.stringify([state.source, state.connected]);
    if (key !== sourceKey) {                       // different account: start the screen again
      const first = sourceKey === null;
      sourceKey = key;
      quotes.clear();
      $("ticker").replaceChildren();
      if (first && !state.connected && state.me.role === "holder") location.hash = "#accounts";
      show();
    }
    const live = latest.combos.filter((c) => c.status !== "closed");
    setText(comboCount, String(live.length), `count ${live.length ? "" : "hidden"}`);
    showMode(latest);
    watchSignIns(latest.events);
    showTicker(latest);
    takeAlerts(latest);
    page.update(latest);
  } catch (error) {
    console.error(error);
    watchScreen();
  } finally {
    busy = false;
  }
}

$("logout").addEventListener("click", async () => {
  leaving = true;
  await post("/api/logout");
  location.reload();
});

async function boot() {
  applyTheme(savedTheme());
  try {
    const session = await getSession();
    if (!session.user) {
      $("auth").classList.remove("hidden");
      return showAuth($("auth"), session);
    }
  } catch {
    $("auth").classList.remove("hidden");
    $("auth").textContent = "AlgoTrade is not running. Start it, then reload this page.";
    return;
  }
  $("shell").classList.remove("hidden");
  window.addEventListener("hashchange", () => { show(); refresh(); });
  show();
  refresh();
  new Worker("/js/pulse.js").onmessage = () => { refresh(); watchScreen(); pulseAlerts(); };
}

boot();
