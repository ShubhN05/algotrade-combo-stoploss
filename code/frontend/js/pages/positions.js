import { h, money, price, tone, setText, instrument, table, totals } from "../ui.js";
import { icon } from "../icons.js";
import { post } from "../api.js";
import { selectedPnl } from "../selection_logic.js";

const FOLDERS = ["NIFTY", "BANKNIFTY", "SENSEX", "Other indices", "Stocks", "Holdings"];

export function positionsPage(root, ctx) {
  const selected = new Set(), closedFolders = new Set(["Holdings"]);
  let signature = "", cells = new Map(), sums = new Map(), open = [];
  const today = totals(), summary = h("p", { class: "hint" });
  const folders = h("div", { class: "stack" });
  const count = h("b"), figure = h("b", { class: "num" });
  const picked = h("span", { class: "picked" }, "P&L ", figure);
  const combine = h("button", { class: "btn primary", onclick: async () => {
    const result = await post("/api/combine", { legs: [...selected] });
    if (!result.ok) return ctx.fail(result);
    selected.clear();
    location.hash = "#combos";
  } });
  const clear = h("button", { class: "btn ghost", onclick: () => { selected.clear(); signature = ""; ctx.refresh(); } }, "Clear");
  const bar = h("div", { class: "card selection hidden" }, count, picked, h("div", { class: "spacer" }), clear, combine);
  root.append(today.node, summary, folders, h("br"), bar);

  const showSelection = () => {
    bar.classList.toggle("hidden", !selected.size);
    setText(combine, selected.size === 1 ? "Protect this leg" : "Combine selected");
    setText(count, `${selected.size} leg${selected.size === 1 ? "" : "s"} selected`);
    const sum = selectedPnl(open, selected);
    setText(figure, money(sum), `num ${tone(sum)}`);
  };

  // What is really protecting a leg: only a combo with a stoploss that is being watched.
  function guard(owner) {
    if (!owner) return h("span", { class: "tag bare" }, "No stoploss");
    const [words, kind] = owner.settings.stoploss == null ? ["No stoploss", "bare"]
      : ["paused", "triggered", "confirm entry"].includes(owner.status) ? ["Not watching", "bare"]
        : [owner.name, "safe"];
    return h("a", { class: `tag ${kind}`, href: "#combos", title: `In ${owner.name}` }, words);
  }

  function row(leg, state) {
    const holding = leg.segment === "HOLDING";
    const owner = state.combos.find((c) => c.id === leg.combo);
    const box = holding || owner || !leg.can_exit ? h("span", { class: "no-box" }) : h("input", { type: "checkbox",
      "aria-label": `Select ${leg.title ?? leg.symbol}`, checked: selected.has(leg.key),
      onchange: (e) => {
        if (e.target.checked) selected.add(leg.key); else selected.delete(leg.key);
        showSelection();
      } });
    const cell = (label, extra = "") => h("td", { class: `num ${extra}`, "data-label": label });
    const last = cell("Last price"), pnl = cell("Unbooked P&L"), done = cell("Booked P&L");
    cells.set(leg.key, { last, pnl, done });
    return h("tr", {},
      h("td", {}, instrument(leg, box)),
      h("td", { class: "num", "data-label": "Qty" }, String(leg.quantity)),
      h("td", { class: "num muted", "data-label": "Avg price" }, price(leg.entry)), last, pnl, done,
      h("td", { class: "guard" }, holding || !leg.can_exit ? h("span", { class: "tag" }, "View only") : guard(owner)));
  }

  const legTable = (legs, state) => table(["Instrument", "Qty", "Avg price", "Last price", "Unbooked P&L", "Booked P&L", "Stoploss"],
    legs.map((leg) => row(leg, state)));

  // Positions fully closed today: only their booked profit or loss is left.
  function closedFolder(rows) {
    const sum = rows.reduce((s, r) => s + r.booked, 0);
    const box = h("details", { class: "card folder closed-today", open: !closedFolders.has("Closed today") },
      h("summary", {}, icon("chevron", 15), h("h2", {}, "Closed today"), h("span", { class: "badge" }, `${rows.length}`),
        h("span", { class: `total num ${tone(sum)}` }, money(sum))),
      table(["Instrument", "Booked P&L"], rows.map((r) => h("tr", {},
        h("td", {}, h("div", { class: "instrument" }, h("span", { class: "no-box" }), h("span", { title: r.symbol }, r.title ?? r.symbol, h("small", {}, r.product)))),
        h("td", { class: `num ${tone(r.booked)}`, "data-label": "Booked P&L" }, money(r.booked))))));
    box.addEventListener("toggle", () => {
      if (box.open) closedFolders.delete("Closed today"); else closedFolders.add("Closed today");
    });
    return box;
  }

  function build(state, all) {
    cells = new Map();
    sums = new Map();
    folders.replaceChildren(...FOLDERS.flatMap((name) => {
      const legs = all.filter((l) => l.folder === name);
      if (!legs.length) return [];
      const sum = h("span", { class: "total num" });
      sums.set(name, { sum, keys: legs.map((l) => l.key) });
      const subs = [...new Set(legs.map((l) => l.subfolder))];
      const body = subs.map((sub) => [sub ? h("div", { class: "sub" }, sub) : null,
        legTable(legs.filter((l) => l.subfolder === sub), state)]);
      const box = h("details", { class: "card folder", open: !closedFolders.has(name) },
        h("summary", {}, icon("chevron", 15), h("h2", {}, name),
          h("span", { class: "badge" }, `${legs.length}`), sum), body);
      box.addEventListener("toggle", () => {
        if (box.open) closedFolders.delete(name); else closedFolders.add(name);
      });
      return [box];
    }));
    if (!all.length) folders.append(h("div", { class: "card empty" }, icon("positions", 30),
      state.connected ? "No open positions." : "Not connected to Zerodha, so there is nothing to show.",
      state.connected || state.me.role !== "holder" ? null : h("a", { class: "btn primary", href: "#accounts" }, "Go to Accounts")));
    if (state.closed_today.length) folders.append(closedFolder(state.closed_today));
  }

  return {
    update(state) {
      const all = [...state.positions, ...state.holdings];
      for (const key of selected)
        if (!state.positions.some((l) => l.key === key && l.combo == null)) selected.delete(key);
      const next = JSON.stringify([all.map((l) => [l.key, l.quantity, l.entry, l.combo]),
        state.combos.map((c) => [c.id, c.name, c.status, c.settings.stoploss]), state.closed_today, state.connected]);
      if (next !== signature) { signature = next; build(state, all); }
      open = state.positions;
      showSelection();
      const byKey = new Map(all.map((l) => [l.key, l]));
      for (const [key, cell] of cells) {
        const leg = byKey.get(key);
        setText(cell.last, price(leg.price));
        setText(cell.pnl, money(leg.pnl), `num ${tone(leg.pnl)}`);
        setText(cell.done, money(leg.booked), `num ${tone(leg.booked) || "muted"}`);
      }
      for (const { sum, keys } of sums.values()) {
        const value = keys.reduce((s, k) => s + (byKey.get(k)?.pnl ?? 0) + (byKey.get(k)?.booked ?? 0), 0);
        setText(sum, money(value), `total num ${tone(value)}`);
      }
      today.update(state);
      const bare = state.positions.filter((l) => l.can_exit).filter((l) => {
        const owner = state.combos.find((c) => c.id === l.combo);
        return !owner || owner.settings.stoploss == null || ["paused", "triggered", "confirm entry"].includes(owner.status);
      }).length;
      setText(summary, !state.connected ? "Not connected to Zerodha."
        : `Open positions: ${state.positions.length}. Tick legs to protect them, then combine.`
          + (bare ? ` ${bare} ${bare === 1 ? "leg has" : "legs have"} no working stoploss.` : ""),
        `hint ${bare ? "warnline" : ""}`);
    },
  };
}
