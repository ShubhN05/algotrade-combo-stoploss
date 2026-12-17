// Small building blocks shared by all pages. Text is always inserted safely.
export function h(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (key === "class") node.className = value;
    else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
  }
  node.append(...children.flat(Infinity).filter((c) => c != null && c !== false));
  return node;
}

const TWO = { minimumFractionDigits: 2, maximumFractionDigits: 2 };   // paise, as Kite shows
export const price = (v) => v == null ? "—" : v.toLocaleString("en-IN", TWO);
const paise = (v) => Math.round(v * 100);
export const money = (v) => v == null ? "—"
  : `${paise(v) > 0 ? "+" : paise(v) < 0 ? "−" : ""}₹${price(Math.abs(v))}`;
export const tone = (v) => v == null || paise(v) === 0 ? "" : v > 0 ? "up" : "down";

export function setText(node, text, className) {
  if (node.textContent !== text) node.textContent = text;
  if (className !== undefined && node.className !== className) node.className = className;
}

export const instrument = (leg, ...before) => h("div", { class: "instrument" }, before,
  h("span", { title: leg.symbol }, leg.title ?? leg.symbol,
    h("small", {}, `${leg.quantity < 0 ? "Sold" : "Bought"}, ${leg.product}`)));

// A short colour flash when a figure moves.
export function flash(node, up) {
  node.classList.remove("flash-up", "flash-down");
  void node.offsetWidth;                        // lets the same flash run again
  node.classList.add(up ? "flash-up" : "flash-down");
}

// Today's total, booked and unbooked, at the top of Positions and Combos.
export function totals() {
  const parts = [["total", "Total today"], ["booked", "Booked (closed today)"], ["unbooked", "Unbooked (still open)"]]
    .map(([key, label]) => ({ key, value: h("b", { class: "num" }, "—"), label, seen: null }));
  const node = h("div", { class: "card totals" }, parts.map((p) => h("div", {}, h("p", {}, p.label), p.value)));
  return {
    node,
    update(state) {
      for (const part of parts) {
        const now = state[part.key];
        setText(part.value, money(now), `num ${tone(now)}`);
        if (part.seen != null && now != null && now !== part.seen) flash(part.value, now > part.seen);
        part.seen = now;
      }
    },
  };
}

export const pageHead = (title, text, ...right) => h("div", { class: "page-head" },
  h("div", {}, h("h1", {}, title), h("p", {}, text)), h("div", { class: "spacer" }), right);

export const table = (headings, rows) => h("div", { class: "scroll" }, h("table", {},
  h("thead", {}, h("tr", {}, headings.map((t) => h("th", {}, t)))), h("tbody", {}, rows)));

export function toast(message, bad = false) {
  const node = h("div", { class: bad ? "bad" : "" }, message);
  document.getElementById("toasts").append(node);
  setTimeout(() => node.remove(), 5000);
}

// Resolves to true/false, or to the typed text when an input is asked for.
export function ask(title, message, { confirm = "Confirm", input = null, danger = false, alone = false, secret = false } = {}) {
  const dialog = document.getElementById("dialog");
  if (dialog.open) return Promise.resolve(false);
  return new Promise((resolve) => {
    const field = input == null ? null : h("input", secret ? { type: "password", autocomplete: "current-password" }
      : { value: input, inputmode: "decimal" });
    const done = (ok) => { dialog.close(); resolve(ok ? (field ? field.value : true) : false); };
    dialog.replaceChildren(h("h2", {}, title), h("p", {}, message), field ?? "",
      h("div", { class: "row" },
        alone ? null : h("button", { class: "btn ghost", onclick: () => done(false) }, "Cancel"),
        h("button", { class: `btn ${danger ? "danger" : "primary"}`, onclick: () => done(true) }, confirm)));
    dialog.oncancel = () => resolve(false);
    dialog.showModal();
  });
}

// Sends a change. If the server says a level is already crossed, asks before sending it again.
// Gives null when the answer is no.
export async function sendAsking(send, body, yes) {
  const result = await send(body);
  if (result.code !== "needs_confirm") return result;
  if (!await ask("This level is already crossed", result.error, { confirm: yes, danger: true })) return null;
  return send({ ...body, confirm: true });
}

// "Chrome · Windows" from what the browser says about itself.
export const device = (agent) => {
  const browser = [["Edg/", "Edge"], ["Firefox/", "Firefox"], ["Chrome/", "Chrome"], ["Safari/", "Safari"]].find(([mark]) => agent.includes(mark));
  const system = ["Android", "iPhone", "Windows", "Mac", "Linux"].find((name) => agent.includes(name));
  return agent ? `${browser?.[1] ?? "Other"}${system ? ` · ${system}` : ""}` : "This computer";
};
