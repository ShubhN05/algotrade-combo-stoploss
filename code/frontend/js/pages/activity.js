import { h, pageHead, table, device } from "../ui.js";
import { icon } from "../icons.js";

const time = (ts) => new Date(ts * 1000).toLocaleTimeString("en-IN",
  { hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: "Asia/Kolkata" });

export function activityPage(root) {
  const body = h("div", { class: "card" });
  root.append(pageHead("Today Activity",
    "Today's sign-ins, changes and exits, newest first. Earlier days are saved on the server."), body);
  let signature = null;
  return {
    update(state) {
      const next = JSON.stringify(state.activity);
      if (next === signature) return;
      signature = next;
      if (!state.activity.length) {
        body.replaceChildren(h("div", { class: "empty" }, icon("activity", 30), "Nothing has happened today."));
        return;
      }
      const list = table(["Time", "Who", "What happened", "Device"], state.activity.map((a) => h("tr", {},
        h("td", { class: "num muted" }, time(a.ts)),
        h("td", { class: a.who ? "" : "muted" }, a.who ?? "Automatic"),
        h("td", { class: "wrap" }, a.who
          ? a.text.replace(`  · by ${a.who}`, "").replace(`${a.who}: `, "") : a.text),
        h("td", { class: "muted" }, a.device ? device(a.device) : ""))));
      list.querySelectorAll("th").forEach((cell) => { cell.className = "left"; });
      list.querySelectorAll("td").forEach((cell) => { cell.style.textAlign = "left"; });
      body.replaceChildren(list);
    },
  };
}
