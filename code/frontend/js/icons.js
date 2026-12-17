// Small line drawings: icons and mini price charts. No downloads needed.
const NS = "http://www.w3.org/2000/svg";

function svg(tag, attrs, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

const PATHS = {
  positions: "M4 6h16M4 12h16M4 18h10",
  combos: "M12 3l8 3v6c0 4.500-3.400 8-8 9-4.600-1-8-4.500-8-9V6l8-3zM8.500 12l2.500 2.500 4.500-5",
  activity: "M12 7v5l3 2M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z",
  settings: "M4 7h9M17 7h3M4 17h3M11 17h9M15 7a2 2 0 1 0 .01 0M9 17a2 2 0 1 0 .01 0",
  chevron: "M9 6l6 6-6 6",
  terminal: "M4 6l6 6-6 6M12 18h8",
  target: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM12 12h.01",
  ticks: "M5 20V10M12 20V4M19 20v-7",
  accounts: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21c1-4 4.500-6 8-6s7 2 8 6",
};

export const icon = (name, size = 17) => svg("svg",
  { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
    "stroke-width": "1.8", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true",
    class: name },
  svg("path", { d: PATHS[name] }));

// Draws the QR rows sent by the server, with the white border scanners need.
export function qrCode(rows, border = 4) {
  const size = rows.length + border * 2;
  const squares = rows.flatMap((row, y) =>
    [...row].map((cell, x) => (cell === "1" ? `M${x + border} ${y + border}h1v1h-1z` : ""))).join("");
  const box = svg("svg", { viewBox: `0 0 ${size} ${size}`, width: 208, height: 208, role: "img",
    "aria-label": "QR code for your authenticator app", "shape-rendering": "crispEdges" });
  box.append(svg("rect", { width: size, height: size, fill: "#ffffff" }), svg("path", { d: squares, fill: "#000000" }));
  return box;
}
