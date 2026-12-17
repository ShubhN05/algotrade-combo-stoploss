import { h } from "../ui.js";
import { icon, qrCode } from "../icons.js";
import { post } from "../api.js";

const FEATURES = [
  ["combos", "Combined Stoploss"], ["target", "Take Profit"],
  ["ticks", "Time Buffer"], ["positions", "Live Positions"],
  ["accounts", "Team Access"],
];

function story() {
  return h("section", { class: "login-story" },
    h("div", { class: "login-brand" }, h("img", { src: "/assets/logo.svg", alt: "", width: "44", height: "44" }), "AlgoTrade"),
    h("div", { class: "login-middle" },
      h("span", { class: "login-pill" }, "POSITION PROTECTION TERMINAL"),
      h("h1", {}, "Guard every trade with ", h("em", {}, "one combined rule.")),
      h("div", { class: "login-features" }, FEATURES.map(([name, label]) =>
        h("div", {}, h("span", {}, icon(name, 18)), label)))),
    h("p", { class: "login-note" }, "Private platform. Authorised users only."));
}

const enter = () => {
  location.hash = "#positions";
  location.reload();
};

function errorBox() {
  const node = h("div", { class: "login-error hidden", role: "alert" });
  return { node, show: (text) => { node.textContent = text; node.classList.remove("hidden"); } };
}

const codeInput = (id) => h("input", { id, class: "login-code", inputmode: "numeric",
  autocomplete: "one-time-code", maxlength: "20", placeholder: "000000" });

// Log in only: logins are made on the server, never from this page.
export function showAuth(root, session) {
  const box = h("div", { class: "login-box" });
  root.replaceChildren(h("div", { class: "login" }, story(),
    h("section", { class: "login-side" }, box,
      h("footer", {}, `© ${new Date().getFullYear()} AlgoTrade · Private use`))));

  const screen = (title, text, ...content) => box.replaceChildren(h("h2", {}, title), h("p", {}, text), ...content);

  function loginStep(message) {
    const name = h("input", { id: "login-id", autocomplete: "username", required: true, placeholder: "Enter your login ID" });
    const password = h("input", { id: "login-password", type: "password", required: true,
      autocomplete: "current-password", placeholder: "Enter your password" });
    const reveal = h("button", { type: "button", class: "login-reveal", onclick: () => {
      const hidden = password.type === "password";
      password.type = hidden ? "text" : "password";
      reveal.textContent = hidden ? "Hide" : "Show";
    } }, "Show");
    const code = codeInput("login-code");
    const codeArea = h("div", { class: "hidden" }, h("label", { for: "login-code" }, "6-digit code from your phone"), code);
    const error = errorBox();
    const submit = h("button", { class: "login-submit", type: "submit" }, "Log in  →");
    const form = h("form", { class: "login-card", onsubmit: async (event) => {
      event.preventDefault();
      submit.disabled = true;
      const result = await post("/api/login", { name: name.value.trim(), password: password.value, code: code.value });
      submit.disabled = false;
      if (result.ok) return result.setup ? setupStep() : enter();
      if (result.code === "need_code") {
        codeArea.classList.remove("hidden");
        error.node.classList.add("hidden");
        return code.focus();
      }
      code.value = "";
      error.show(result.error ?? "Could not log in");
    } },
      h("label", { for: "login-id" }, "Login ID"), name,
      h("label", { for: "login-password" }, "Password"), h("div", { class: "login-secret" }, password, reveal),
      codeArea, error.node, submit);
    screen("Welcome back", "Log in with your AlgoTrade ID and password", form,
      h("small", {}, session.has_users
        ? "Lost your phone? Use a recovery code in the code box. Do not use your Zerodha password here."
        : "No login has been made on this computer yet. Run add-user.bat first, then reload."));
    if (message) error.show(message);
    name.focus();
  }

  async function setupStep() {
    const result = await post("/api/2fa/start");
    if (!result.ok) return loginStep(result.error);
    const code = codeInput("setup-code");
    const error = errorBox();
    const form = h("form", { class: "login-card", onsubmit: async (event) => {
      event.preventDefault();
      const done = await post("/api/2fa/confirm", { code: code.value });
      if (done.ok) return recoveryStep(done.recovery);
      if (done.error === "Log in again") return loginStep(done.error);
      code.value = "";
      error.show(done.error ?? "That did not work");
    } },
      h("ol", { class: "login-steps" },
        h("li", {}, "Open Google Authenticator or Microsoft Authenticator on your phone."),
        h("li", {}, "Tap ", h("b", {}, "+"), " and choose ", h("b", {}, "Scan a QR code"), "."),
        h("li", {}, "Point the phone at this square:")),
      h("div", { class: "login-qr" }, qrCode(result.qr)),
      h("details", { class: "login-manual" }, h("summary", {}, "Cannot scan? Type the key instead"),
        h("p", {}, "Choose “Enter a setup key”. Account name: ", h("b", {}, result.account), ". Type: time based."),
        h("code", { class: "login-key" }, result.key)),
      h("label", { for: "setup-code" }, "Then type the 6-digit code the app shows"), code,
      error.node, h("button", { class: "login-submit", type: "submit" }, "Turn on the code"));
    screen("Protect your login", "Needed once. Never share or screenshot this square or key.", form,
      h("small", {}, "You have 10 minutes. After that, log in again."));
    code.focus();
  }

  function recoveryStep(codes) {
    const saved = h("input", { type: "checkbox", id: "saved", onchange: () => { next.disabled = !saved.checked; } });
    const next = h("button", { class: "login-submit", type: "button", disabled: true, onclick: enter }, "Continue  →");
    screen("Save your recovery codes", "Shown only now. Each works once if you lose your phone.",
      h("div", { class: "login-card" },
        h("div", { class: "login-recovery" }, codes.map((c) => h("code", {}, c))),
        h("label", { class: "login-check", for: "saved" }, saved, "I have written these down somewhere safe"),
        next));
  }

  if (session.setup) setupStep(); else loginStep();
}
