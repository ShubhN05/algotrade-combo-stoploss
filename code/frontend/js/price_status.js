// Says in plain words where the prices come from right now. No screen code here, so it can be tested.
const age = (seconds) => seconds == null ? "never" : `${seconds} s ago`;

export function priceWords(status) {
  const detail = `Latest price: ${age(status.price_age)}. The WebSocket last sent a price: ${age(status.feed_age)}.`;
  switch (status.status) {
    case "live":
      return { tone: "green", title: "Live prices: the WebSocket is working",
        text: "Prices reach the website at once. No price requests are needed.", detail };
    case "backup":
      return { tone: "amber", title: "Backup: asking Zerodha for prices",
        text: "The WebSocket is not sending prices, so the website asks Zerodha for all prices in one request about once a second. "
          + "Stoploss and target still work, with prices up to about a second old.", detail };
    case "lost":
      return { tone: "red", title: "No prices: stoploss and target may not be checked",
        text: `${status.note || "Prices are not arriving."} Watch Zerodha and exit there if you need to.`, detail };
    default:
      return { tone: "", title: "Market closed",
        text: "No prices are expected now. This changes by itself when the market opens.", detail };
  }
}
