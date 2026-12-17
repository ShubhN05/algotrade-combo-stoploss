import { h, ask, toast, pageHead, setText, table, device } from "../ui.js";
import { post } from "../api.js";

export function accountsPage(root, ctx) {
  const run = async (path, body, message) => {
    let result = await post(path, body);
    while (result.code === "need_password") {
      const typed = await ask("Your password", result.error, { confirm: "Confirm", input: "", secret: true });
      if (!typed) return result;
      result = await post(path, { ...body, my_password: typed });
    }
    if (!result.ok) ctx.fail(result);
    else if (message) toast(message);
    ctx.refresh();
    return result;
  };
  const zerodhaLogin = async (id) => {
    const result = await post("/api/accounts/login", { id });
    if (!result.ok) return ctx.fail(result);
    location.href = result.url;                 // Zerodha's own login page
  };
  const input = (label, attrs = {}) => {
    const node = h("input", { autocomplete: "off", spellcheck: "false", "aria-label": label, ...attrs });
    return { node, field: h("div", { class: "field" }, h("label", {}, label), node) };
  };
  const card = (title, ...content) => h("section", { class: "card pad" }, h("h2", {}, title), content);

  const notice = h("div", { class: "card pad hidden" });
  const status = h("p", { class: "note" });
  const list = h("div", { class: "list" }), people = h("div", { class: "list" });
  const signIns = h("div", { class: "scroll" });

  const label = input("Short name", { placeholder: "My account" });
  const client = input("Zerodha client ID", { placeholder: "AB1234" });
  const key = input("API key");
  const secret = input("API secret", { type: "password", autocomplete: "new-password" });
  const addAccount = h("form", { class: "editor plain", onsubmit: async (event) => {
    event.preventDefault();
    const result = await run("/api/accounts/add", { label: label.node.value, client_id: client.node.value,
      api_key: key.node.value, api_secret: secret.node.value }, "Account saved. Now log in with Zerodha.");
    if (result.ok) for (const f of [label, client, key, secret]) f.node.value = "";
  } }, label.field, client.field, key.field, secret.field, h("button", { class: "btn primary", type: "submit" }, "Save account"));

  const userName = input("Username");
  const userPassword = input("Password (12 or more)", { type: "password", autocomplete: "new-password" });
  const role = h("select", {}, h("option", { value: "view" }, "View only"), h("option", { value: "full" }, "Full control"));
  const addUser = h("form", { class: "editor plain", onsubmit: async (event) => {
    event.preventDefault();
    const result = await run("/api/users/add", { name: userName.node.value.trim(), password: userPassword.node.value, role: role.value }, "User added");
    if (result.ok) { userName.node.value = ""; userPassword.node.value = ""; }
  } }, userName.field, userPassword.field, h("div", { class: "field" }, h("label", {}, "Can"), role),
    h("button", { class: "btn primary", type: "submit" }, "Add user"));

  root.append(pageHead("Accounts", "Which Zerodha account the website reads, and who may open the website."),
    h("div", { class: "stack" }, notice,
      card("Data source", status, list),
      card("Add a Zerodha account (once per account)",
        h("p", { class: "note" }, "Create an app at developers.kite.trade with this redirect URL:"),
        h("code", { class: "code" }, `${location.origin}/zerodha/callback`),
        h("p", { class: "note" }, "Then paste its API key and secret below. The secret is saved encrypted on the computer that runs the website and is never shown again. Your Zerodha password is never typed here."),
        addAccount),
      card("Website users", people, addUser),
      card("Sign-ins", h("p", { class: "note" }, "Today's sign-ins and wrong attempts. If you do not recognise one, change your password."), signIns)));

  function drawAccounts(state) {
    const source = state.source;
    const row = (title, text, active, ...buttons) => h("div", { class: "item" },
      h("div", {}, h("b", {}, title), h("small", {}, text)),
      active ? h("span", { class: "badge green dot" }, "In use") : null, h("div", { class: "spacer" }), buttons);
    const demo = !state.demo ? [] : [row("Made-up demo", "Invented positions and prices", source.kind === "practice",
      source.kind === "practice" ? null : h("button", { class: "btn", onclick: () => run("/api/accounts/use", { id: null }) }, "Use"))];
    const none = state.demo || state.accounts.length ? [] : [h("p", { class: "note" }, "No account saved yet. Add one below.")];
    list.replaceChildren(...demo, ...none,
      ...state.accounts.map((account) => {
        const active = source.id === account.id;
        return row(account.label, `Zerodha ${account.client_id}`, active,
          active ? null : h("button", { class: "btn", onclick: () => run("/api/accounts/use", { id: account.id }) }, "Use"),
          h("button", { class: "btn primary", onclick: () => zerodhaLogin(account.id) }, "Login with Zerodha"),
          h("button", { class: "btn ghost", onclick: async () => {
            if (await ask(`Remove ${account.label}?`, "Its saved API key and secret are deleted.", { confirm: "Remove", danger: true }))
              run("/api/accounts/remove", { id: account.id }, "Account removed");
          } }, "Remove"));
      }));
  }

  function drawUsers(state) {
    people.replaceChildren(...state.users.map((user) => {
      const select = h("select", { "aria-label": `Role of ${user.name}`, onchange: (e) => run("/api/users/role", { name: user.name, role: e.target.value }, "Saved") },
        h("option", { value: "view" }, "View only"), h("option", { value: "full" }, "Full control"));
      select.value = user.role;
      const code = h("span", { class: `badge dot ${user.code ? "green" : "amber"}` }, user.code ? "Phone code on" : "Phone code not set up");
      return h("div", { class: "item" }, h("div", {}, h("b", {}, user.name)), code, h("div", { class: "spacer" }),
        user.role === "holder" ? h("span", { class: "badge blue" }, "Account holder") : [select,
          user.code ? h("button", { class: "btn ghost", onclick: async () => {
            if (await ask(`Reset ${user.name}'s phone code?`, "Use this for a lost phone. They set up a new code at the next login.", { confirm: "Reset code", danger: true }))
              run("/api/users/reset-code", { name: user.name }, "Code reset");
          } }, "Reset code") : null,
          h("button", { class: "btn ghost", onclick: async () => {
            if (await ask(`Remove ${user.name}?`, "They can no longer log in.", { confirm: "Remove", danger: true }))
              run("/api/users/remove", { name: user.name }, "User removed");
          } }, "Remove")]);
    }));
  }

  function drawSignIns(events) {
    signIns.replaceChildren(table(["When", "Login", "What happened", "Device"], events.map((e) => h("tr", {},
      h("td", { class: "num muted" }, new Date(e.ts * 1000).toLocaleString("en-IN", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })),
      h("td", {}, e.name),
      h("td", { class: e.ok ? "" : "down" }, e.text),
      h("td", { class: "muted" }, device(e.device))))));
  }

  let accountsKey = null, usersKey = null, eventsKey = null;
  return {
    update(state) {
      if (!state.accounts) return;
      notice.classList.toggle("hidden", !state.notice);
      setText(notice, state.notice ?? "");
      setText(status, state.connected ? `${state.source.label}: ${state.health.text}` : state.health.text);
      const a = JSON.stringify([state.accounts, state.source]), u = JSON.stringify(state.users);
      if (a !== accountsKey) { accountsKey = a; drawAccounts(state); }
      if (u !== usersKey) { usersKey = u; drawUsers(state); }
      const latest = state.events[0]?.id;
      if (latest !== eventsKey) { eventsKey = latest; drawSignIns(state.events); }
    },
  };
}
