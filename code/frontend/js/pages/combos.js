import { h, money, price, tone, setText, instrument, table, totals, flash, toast, ask, sendAsking } from "../ui.js";
import { icon } from "../icons.js";
import { post } from "../api.js";
import { near, bar, passed, rowMode, cancelDoes, canRemove } from "../combo_logic.js";

// One line per combo. Words under the name, and the colour of the line.
const STATUS = {
  watching: ["", "Watching"], counting: ["counting", "Past the level"], paused: ["waiting", "Not watching. Press Apply"],
  "no rule": ["waiting", "No levels yet"], "waiting for prices": ["waiting", "Waiting for prices"],
  "confirm entry": ["trouble", "Check the entry price"],
  exiting: ["counting", "Exiting now"],
  "order waiting": ["trouble", "Position closed. An old order is still waiting. Cancel it on Zerodha"], "exit incomplete": ["trouble", "Exit not complete. Close it on Zerodha"],
  closed: ["closed", "Closed"],
  triggered: ["trouble", "Would have exited. Press Apply to watch again"], "market closed": ["", "Market closed"],
};
const FIELDS = [["stoploss", "Stoploss"], ["target", "Target"], ["buffer", "Buffer (s)"]];

// Zero is the black line in the middle. A loss fills the left (red), a gain the right (green).
function createBar() {
  const fill = h("span", { class: "fill" }), zero = h("span", { class: "zero" }), room = h("p", { class: "room num" });
  const track = h("div", { class: "bar" }, fill, zero);
  const node = h("div", { class: "stand" }, track, room);
  return {
    node,
    update(pnl, settings) {
      const { stoploss, target } = settings;
      const shape = bar(pnl, settings);
      track.classList.toggle("hidden", !shape);
      if (shape) {
        const half = shape.share / 2;                                      // percent of the whole bar
        fill.style.left = `${shape.side === "left" ? 50 - half : 50}%`;
        fill.style.width = `${shape.side ? half : 0}%`;
        fill.className = `fill ${shape.side === "left" ? "down" : "up"}`;
      }
      const side = (level, words) => level == null ? `${words} off` : pnl == null ? ""
        : `₹${price(Math.abs(level - pnl))} ${passed(pnl, level, words.toLowerCase()) ? "past" : "to"} ${words.toLowerCase()}`;
      setText(room, [side(stoploss, "Stoploss"), side(target, "Target")].filter(Boolean).join(", "));
    },
  };
}

function createCombo(combo, ctx) {
  let current = combo, version = null, legSignature = "", cells = [], open = false, seen = null, editing = false;
  const url = (action) => `/api/combo/${current.id}/${action}`;
  const send = async (action, body = {}, yes = "Go ahead anyway") => {
    const result = await sendAsking((data) => post(url(action), data), body, yes);
    if (result && !result.ok) ctx.fail(result);
    ctx.refresh();
  };

  const title = h("h2"), status = h("p", { class: "state" });
  const expand = h("button", { class: "expand", type: "button", "aria-expanded": "false",
    title: "Legs and more" }, icon("chevron", 14), title);
  const timerFill = h("i"), timer = h("span", { class: "timer hidden" }, timerFill);
  const confirmEntry = h("button", { class: "btn small primary hidden",
    onclick: () => send("confirm", {}, "Confirm and arm anyway") }, "Confirm entry price");
  const pnl = h("b", { class: "pnl num" });
  const bar = createBar();
  const inputs = {};
  const fields = FIELDS.map(([key, label]) => {
    inputs[key] = h("input", { class: "num", inputmode: "decimal", placeholder: "Off", "aria-label": label,
      oninput: (e) => e.target.classList.add("changed"),
      onkeydown: (e) => { if (e.key === "Enter" && rowMode(current.status, current.settings, editing) !== "locked") apply(); } });
    return h("label", { class: "level" }, h("span", {}, label), inputs[key]);
  });

  async function apply() {
    const changes = {};
    for (const [key, label] of FIELDS) {
      const text = inputs[key].value.trim().replace(/[,₹]/g, "").replace("−", "-");
      if (text === "" && key !== "buffer") changes[key] = null;
      else if (text === "" || !Number.isFinite(Number(text))) return toast(`${label}: type a number`, true);
      else changes[key] = Number(text);
    }
    const sentVersion = version;
    let result = await post(url("rule"), { changes, version: sentVersion });
    if (result.code === "needs_confirm") {
      if (!await ask("This level is already crossed", result.error, { confirm: "Apply anyway", danger: true })) return;
      result = await post(url("rule"), { changes, version: sentVersion, confirm: true });
    }
    if (result.ok) toast(`${current.name} updated`); else ctx.fail(result);
    if (result.ok || result.code === "conflict") { version = null; editing = false; }   // reload the saved values
    render();
    ctx.refresh();
  }

  // Saved levels are locked behind Edit. While editing: Apply saves, Cancel leaves the old values.
  function render() {
    const mode = rowMode(current.status, current.settings, editing), locked = mode === "locked";
    for (const input of Object.values(inputs)) input.readOnly = locked;
    node.classList.toggle("locked", locked);
    setText(applyButton, locked ? "Edit" : "Apply", `btn apply ${locked ? "" : "primary"}`);
    cancelButton.classList.toggle("hidden", !cancelDoes(current.status, current.settings, editing));
    removeButton.classList.toggle("hidden", !canRemove(current.status, editing));
  }
  const edit = () => { editing = true; render(); inputs.stoploss.focus(); };
  const cancel = async () => {
    if (cancelDoes(current.status, current.settings, editing) === "remove") {
      // Only a booked amount can be lost by removing, so only then ask first.
      if (!current.booked || await ask(`Remove ${current.name}?`,
        "Its booked P&L record is removed.", { confirm: "Remove" })) send("breakup");
      return;
    }
    editing = false; version = null; render(); ctx.refresh();      // old values come back
  };

  const applyButton = h("button", { class: "btn primary apply", onclick: () =>
    rowMode(current.status, current.settings, editing) === "locked" ? edit() : apply() }, "Apply");
  const cancelButton = h("button", { class: "btn cancel hidden", onclick: cancel }, "Cancel");
  const removeButton = h("button", { class: "btn small danger remove hidden", onclick: async () => {
    if (await ask(`Remove ${current.name} and its stoploss?`,
      "The position stays open on Zerodha with no protection. No order is sent."
      + (current.booked ? " Its booked P&L record is removed." : ""),
      { confirm: "Remove", danger: true })) send("breakup");
  } }, "Remove");
  const actions = h("div", { class: "actions" }, cancelButton, applyButton, removeButton);
  const breakUp = h("button", { class: "btn", onclick: async () => {
    if (current.status === "closed" || await ask(`Break up ${current.name}?`,
      "Open legs become unprotected and its booked P&L record is removed.", { confirm: "Break up" })) send("breakup");
  } });
  const sums = h("p", { class: "note num" }), legs = h("div", { class: "legs" });
  const more = h("div", { class: "more hidden" }, h("div", { class: "more-top" }, sums, h("div", { class: "spacer" }), breakUp), legs);
  const note = h("div", { class: "alert hidden" });
  const node = h("article", { class: "combo" },
    h("div", { class: "line" }, h("div", { class: "name" }, expand, status, timer, confirmEntry), pnl, bar.node,
      fields, actions),
    note, more);

  const show = (yes) => {
    open = yes;
    more.classList.toggle("hidden", !open);
    node.classList.toggle("open", open);
    expand.setAttribute("aria-expanded", String(open));
  };
  expand.addEventListener("click", () => show(!open));

  function buildLegs() {
    cells = current.legs.map((leg) => {
      const cell = (label, extra = "") => h("td", { class: `num ${extra}`, "data-label": label });
      const last = cell("Last price"), value = cell("P&L");
      const editEntry = h("button", { class: "entry num", title: "Edit entry price", onclick: async () => {
        const text = await ask("Edit entry price", leg.title ?? leg.symbol, { input: String(leg.entry), confirm: "Save" });
        if (text !== false) send("entry", { leg: leg.key, price: Number(text) });
      } }, price(leg.entry));
      const simulate = (label, half) => h("button", { class: "btn small ghost", title: "Practice only: pretend you traded this on Zerodha",
        onclick: async () => {
          const result = await post("/api/practice/close", { leg: leg.key, half });
          if (!result.ok) ctx.fail(result);
          ctx.refresh();
        } }, label);
      return { last, value, row: h("tr", {}, h("td", {}, instrument(leg)),
        h("td", { class: "num", "data-label": "Qty" }, String(leg.quantity)),
        h("td", { "data-label": "Avg price" }, editEntry), last, value,
        h("td", { class: "practice-cell", "data-label": "Simulate close" }, simulate("Half", true), simulate("All", false))) };
    });
    legs.replaceChildren(table(["Instrument", "Qty", "Avg price", "Last price", "P&L", "Simulate close"],
      cells.map((c) => c.row)));
  }

  return {
    node,
    update(next) {
      current = next;
      const closed = next.status === "closed", s = next.settings;
      const [kind, words] = STATUS[next.status] ?? ["", next.status];
      const close = ["watching", "counting"].includes(next.status) && near(next.pnl, s.stoploss);
      node.className = `combo ${kind} ${close ? "near" : ""} ${open ? "open" : ""}`;
      setText(title, next.name);
      const count = closed ? "" : `, ${next.legs.length} leg${next.legs.length === 1 ? "" : "s"}`;
      setText(status, (next.status === "counting" ? `Past the level ${next.held.toFixed(1)} s of ${s.buffer} s`
        : close ? "Close to stoploss" : words) + count);
      timer.classList.toggle("hidden", next.status !== "counting" || !s.buffer);
      timerFill.style.width = `${s.buffer ? Math.min(100, (next.held ?? 0) / s.buffer * 100) : 0}%`;
      setText(pnl, money(next.pnl), `pnl num ${tone(next.pnl)}`);
      if (seen !== null && next.pnl != null && next.pnl !== seen) flash(pnl, next.pnl > seen);
      seen = next.pnl;
      setText(sums, closed ? "Booked P&L of this closed combo"
        : `Booked ${money(next.booked)}, unbooked ${money(next.unbooked)}. Last traded prices are used.`);
      const signature = JSON.stringify(next.legs.map((l) => [l.key, l.quantity, l.entry]));
      if (signature !== legSignature) { legSignature = signature; buildLegs(); }
      next.legs.forEach((leg, i) => {
        setText(cells[i].last, price(leg.price));
        setText(cells[i].value, money(leg.pnl), `num ${tone(leg.pnl)}`);
      });
      if (version !== next.version) {          // never overwrite what is being typed
        version = next.version;
        editing = false;                      // new saved values (maybe from a team member): locked again
        for (const [key] of FIELDS) {
          inputs[key].value = s[key] ?? "";
          inputs[key].classList.remove("changed");
        }
      }
      bar.update(next.pnl, s);
      setText(note, next.alert ?? "", `alert ${next.alert ? "" : "hidden"}`);
      const asksEntry = next.status === "confirm entry";
      if (asksEntry && confirmEntry.classList.contains("hidden")) show(true);   // the price to check is inside
      confirmEntry.classList.toggle("hidden", !asksEntry);
      for (const part of [bar.node, ...fields, actions, legs]) part.classList.toggle("hidden", closed);
      render();
      setText(breakUp, closed ? "Remove" : "Break up");
    },
  };
}

export function combosPage(root, ctx) {
  const sum = totals(), summary = h("p", { class: "hint" });
  const titles = h("div", { class: "line titles" }, ["Combo", "P&L", "Between stoploss and target", "Stoploss", "Target", "Buffer (s)", ""]
    .map((words) => h("span", {}, words)));
  const list = h("div"), sheet = h("div", { class: "card sheet" }, titles, list), combos = new Map();
  const empty = h("div", { class: "card empty" }, icon("combos", 32), h("h2", {}, "No combos yet"),
    "Choose legs on My Positions and combine them to set a stoploss.",
    h("a", { class: "btn primary", href: "#positions" }, "Go to My Positions"));
  root.append(sum.node, summary, empty, sheet);
  return {
    update(state) {
      for (const [id, item] of combos)
        if (!state.combos.some((c) => c.id === id)) { item.node.remove(); combos.delete(id); }
      const ordered = [...state.combos].sort((a, b) =>
        (a.status === "closed") - (b.status === "closed") || b.id - a.id);
      ordered.forEach((combo, index) => {
        if (!combos.has(combo.id)) combos.set(combo.id, createCombo(combo, ctx));
        const item = combos.get(combo.id);
        item.update(combo);
        if (list.children[index] !== item.node) list.insertBefore(item.node, list.children[index] ?? null);
      });
      empty.classList.toggle("hidden", state.combos.length > 0);
      sheet.classList.toggle("hidden", !state.combos.length);
      sum.update(state);
      const working = state.health.ok ? state.combos.filter((c) => ["watching", "counting"].includes(c.status)).length : 0;
      const loose = state.positions.filter((l) => l.combo == null).length;
      setText(summary, !state.connected ? "Not connected to Zerodha."
        : `Rules watching: ${working}. Legs not in any combo: ${loose}. Change any value, then press Apply.`);
    },
  };
}
