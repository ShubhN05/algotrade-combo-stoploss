import { h, ask, toast, pageHead, setText } from "../ui.js";
import { post } from "../api.js";
import { THEMES, applyTheme, savedTheme } from "../theme.js";
import { testAlarm, askDesktop, desktopState } from "../alerts.js";

export function settingsPage(root, ctx) {
  const run = async (path, body, message) => {
    const result = await post(path, body);
    if (result.ok) toast(message); else ctx.fail(result);
    ctx.refresh();
  };
  const themes = h("div", { class: "themes" });
  const drawThemes = () => themes.replaceChildren(...Object.entries(THEMES).map(([key, label]) =>
    h("button", { class: `theme ${savedTheme() === key ? "on" : ""}`, onclick: () => { applyTheme(key); drawThemes(); } },
      h("div", { class: `preview ${key}` }, h("i"), h("i")), label)));
  drawThemes();
  const desktop = h("p", { class: "note" });
  const drawDesktop = () => {
    desktop.textContent = { granted: "Desktop pop-ups: allowed.", denied: "Desktop pop-ups: blocked in the browser's site settings.",
      default: "Desktop pop-ups: not allowed yet.", unsupported: "This browser has no desktop pop-ups." }[desktopState()];
  };
  drawDesktop();
  const alertButtons = h("div", { class: "row" },
    h("button", { class: "btn primary", onclick: testAlarm }, "Test the alarm"),
    h("button", { class: "btn", onclick: () => askDesktop().then(drawDesktop) }, "Allow desktop pop-ups"));
  // The most legs the website may exit in a day. Only the account holder changes it, with a password.
  const used = h("p", { class: "note" });
  const limitBox = h("input", { class: "num", inputmode: "numeric", "aria-label": "Exit orders a day", maxlength: 6 });
  const unlimited = h("input", { type: "checkbox", "aria-label": "Unlimited" });
  const syncBox = () => { limitBox.disabled = unlimited.checked; };
  unlimited.onchange = syncBox;
  async function saveLimit() {
    const typed = limitBox.value.trim();
    const limit = unlimited.checked ? "unlimited" : Number(typed);
    if (!unlimited.checked && (!/^\d+$/.test(typed) || limit < 1)) return toast("Type a whole number from 1, or tick Unlimited", true);
    let result = await post("/api/settings/exit-limit", { limit });
    while (result.code === "need_password") {
      const password = await ask("Your password", result.error, { confirm: "Confirm", input: "", secret: true });
      if (!password) return;
      result = await post("/api/settings/exit-limit", { limit, my_password: password });
    }
    if (result.ok) toast("Daily limit saved"); else ctx.fail(result);
    shown = undefined;
    ctx.refresh();
  }
  const limitControls = h("div", { class: "row" }, limitBox, h("label", { class: "note" }, unlimited, " Unlimited"),
    h("button", { class: "btn primary", onclick: saveLimit }, "Save"));
  const holderOnly = h("p", { class: "note" }, "Only the account holder can change this.");
  let shown;                                   // the limit last put into the box
  const facts = h("div", { class: "facts" });
  const fact = (label, value) => h("div", {}, h("small", {}, label), h("b", { class: "num" }, value));
  const card = (title, ...content) => h("section", { class: "card pad" }, h("h2", {}, title), content);
  root.append(pageHead("Settings", "Look, alerts, the daily exit limit and starting values."),
    h("div", { class: "stack" },
      card("Alerts", h("p", { class: "note" }, "Sound is only for a stoploss or target level being hit, or live prices not working (WebSocket). Other notices appear without sound. Keep this page open in a tab and the PC volume on. Nothing reaches you when the browser is closed."), desktop, h("br"), alertButtons),
      card("Appearance", themes),
      h("section", { class: "card pad practice-only" }, h("h2", {}, "Practice controls"), h("p", { class: "note" }, "These affect only the made-up demo data."), h("br"),
        h("div", { class: "row" },
          h("button", { class: "btn", onclick: () => run("/api/practice/market", { moving: false }, "Prices frozen") }, "Freeze prices"),
          h("button", { class: "btn", onclick: () => run("/api/practice/market", { moving: true }, "Prices moving") }, "Move prices"),
          h("button", { class: "btn danger", onclick: async () => {
            if (await ask("Reset practice data?", "All combos and activity are removed.", { confirm: "Reset", danger: true }))
              run("/api/practice/reset", {}, "Practice data reset");
          } }, "Reset practice"))),
      card("Exit orders a day", h("p", { class: "note" },
        "The most legs the website may exit by itself in one day. The first exit order of each leg counts, and tries again on the same leg do not. A combo with 4 legs uses 4. When it is reached, nothing more is sent and you are told to close on Zerodha. Changing it asks for your password."),
        used, limitControls, holderOnly),
      card("Starting values", facts)));
  return {
    update(state) {
      const holder = state.me.role === "holder";
      limitControls.classList.toggle("hidden", !holder);
      holderOnly.classList.toggle("hidden", holder);
      const limit = state.exit_limit ?? "unlimited";
      setText(used, `Used today: ${state.exit_orders_today ?? 0} of ${limit === "unlimited" ? "unlimited" : limit}.`);
      if (shown !== limit && document.activeElement !== limitBox) {      // never overwrite what is being typed
        shown = limit;
        unlimited.checked = limit === "unlimited";
        limitBox.value = limit === "unlimited" ? "" : String(limit);
        syncBox();
      }
      if (facts.children.length) return;
      facts.append(fact("Time buffer", `${state.defaults.buffer} s`),
        fact("Opening wait (real market hours)", `${state.defaults.opening_wait} s`));
    },
  };
}
