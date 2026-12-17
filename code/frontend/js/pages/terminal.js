import { h, pageHead, table, setText } from "../ui.js";
import { icon } from "../icons.js";
import { getDiagnostics } from "../api.js";
import { priceWords } from "../price_status.js";

const show = (value, unit = "") => value == null ? "—" : `${value.toLocaleString("en-IN")}${unit}`;
const time = (seconds) => new Date(seconds * 1000).toLocaleTimeString("en-IN", { hour12: false });

function readings(names) {
  const cells = new Map(names.map((name) => [name, h("b", { class: "num" }, "—")]));
  return {
    node: h("div", { class: "meter-grid" }, names.map((name) => h("div", {}, h("small", {}, name), cells.get(name)))),
    set: (name, text, tone = "") => setText(cells.get(name), text, `num ${tone}`),
  };
}

// What is being sent to and received from Zerodha, and how fast.
export function terminalPage(root) {
  const socketState = h("span", { class: "badge" }, "…"), source = h("span", { class: "badge" });
  const socket = readings(["Connected for", "Instruments followed", "Messages (last minute)", "Price updates (last minute)",
    "Last message", "Reconnects", "Data received", "Last problem"]);
  const speed = readings(["WebSocket round trip", "Price age (±1 s)", "Zerodha request (average)", "Rules check", "Browser to website"]);
  const requests = h("div"), console_ = h("div", { class: "console" });
  const note = h("p", { class: "note" });
  const section = (title, ...content) => h("section", { class: "card pad" }, h("div", { class: "section-head" }, h("h2", {}, title), content[0]), content.slice(1));
  const empty = h("div", { class: "card empty hidden" }, icon("terminal", 30), "Not connected to Zerodha, so there is nothing to measure.");
  const nowBadge = h("span", { class: "badge" }), nowText = h("p", {}), nowDetail = h("p", { class: "note" });
  const body = h("div", { class: "stack" },
    section("Right now", nowBadge, nowText, nowDetail),
    section("WebSocket (live prices)", socketState, source, socket.node),
    section("Speed", null, speed.node),
    section("Requests to Zerodha", null, requests, note),
    section("Live log", null, console_));
  root.append(pageHead("Terminal", "Connection, request limits and speed. Updates every second."), empty, body);

  function draw(data) {
    const z = data.zerodha;
    empty.classList.toggle("hidden", !!z);
    body.classList.toggle("hidden", !z);
    if (!z) return;
    const feed = z.feed;
    const words = priceWords(z.price_status);
    setText(nowBadge, words.title, `badge dot ${words.tone}`);
    setText(nowText, words.text);
    setText(nowDetail, words.detail);
    setText(socketState, feed.connected ? "Connected" : "Not connected", `badge dot ${feed.connected ? "green" : "red"}`);
    setText(source, `Prices from: ${{ feed: "the WebSocket", "backup requests": "price requests (backup)" }[z.price_source] ?? z.price_source}`, `badge ${z.price_source === "backup requests" ? "amber" : "blue"}`);
    socket.set("Connected for", feed.connected_seconds == null ? "—" : `${Math.floor(feed.connected_seconds / 60)}m ${feed.connected_seconds % 60}s`);
    socket.set("Instruments followed", `${z.counts.subscribed} of 3,000`);
    socket.set("Messages (last minute)", show(feed.messages_last_minute));
    socket.set("Price updates (last minute)", show(feed.ticks_last_minute));
    socket.set("Last message", show(feed.seconds_since_message, " s ago"), feed.seconds_since_message > 5 ? "down" : "");
    socket.set("Reconnects", show(feed.disconnects), feed.disconnects ? "down" : "up");
    socket.set("Data received", show(feed.kilobytes, " KB"));
    socket.set("Last problem", feed.last_problem || "None");

    const timed = z.requests.filter((r) => r.average_ms != null && r.name !== "Instrument list" && r.today);
    const total = timed.reduce((s, r) => s + r.today, 0);
    const average = total ? Math.round(timed.reduce((s, r) => s + r.average_ms * r.today, 0) / total) : null;
    speed.set("WebSocket round trip", show(feed.ping_ms, " ms"));
    speed.set("Price age (±1 s)", show(feed.price_delay_seconds, " s"));
    speed.set("Zerodha request (average)", show(average, " ms"));
    speed.set("Rules check", `${show(data.rules_loop_ms, " ms")} every ${data.rules_every_ms} ms`);
    speed.set("Browser to website", show(data.browser_ms, " ms"));

    requests.replaceChildren(table(["Type", "Now / limit per second", "Peak per second", "Last minute", "Today", "Last", "Average", "Errors"],
      z.requests.map((r) => h("tr", {},
        h("td", {}, r.name),
        h("td", { class: `num ${r.last_second > r.limit_per_second ? "down" : ""}` }, `${r.last_second} / ${r.limit_per_second}`),
        h("td", { class: "num" }, show(r.peak_per_second)),
        h("td", { class: "num" }, show(r.last_minute)),
        h("td", { class: "num" }, show(r.today)),
        h("td", { class: "num muted" }, show(r.last_ms, " ms")),
        h("td", { class: "num muted" }, show(r.average_ms, " ms")),
        h("td", { class: `num ${r.errors ? "down" : "muted"}` }, show(r.errors))))));
    setText(note, `Live prices through the WebSocket use no request limit. Positions and trades are read every ${z.positions_every} s, holdings every ${z.holdings_every} s. A backup price request (all instruments in one) is used only when the live feed is quiet.`);
    console_.replaceChildren(...z.log.map((entry) => h("div", { class: entry.ok ? "" : "bad" },
      entry.status == null ? `${time(entry.ts)}  ${entry.path}`
        : `${time(entry.ts)}  ${entry.path.padEnd(24)} ${entry.status || "no reply"}  ${entry.ms} ms`)));
  }

  let timer = null;
  async function poll() {
    if (!root.isConnected) return clearInterval(timer);       // left the page
    try {
      draw(await getDiagnostics());
    } catch {
      setText(socketState, "Screen not updating", "badge dot red");
    }
  }
  timer = setInterval(poll, 1000);
  setTimeout(poll, 0);
  return { update() {} };
}
