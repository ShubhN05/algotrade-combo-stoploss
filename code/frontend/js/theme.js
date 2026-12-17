export const THEMES = { light: "Light", midnight: "Midnight", graphite: "Graphite" };

export const savedTheme = () => {
  const name = localStorage.getItem("theme");
  return name in THEMES ? name : "light";
};

export function applyTheme(name) {
  const theme = name in THEMES ? name : "light";
  document.getElementById("theme").href = `/themes/${theme}.css`;
  localStorage.setItem("theme", theme);
}
